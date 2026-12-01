-- Trading bot ledger: SQLite schema (patched 2026-11-08 from the 2026-10-28 design draft)
-- Money is stored as integer cents. Prices and quantities are REAL.
-- Core rules: append-only, balances computed from entries, tamper-evident hash chain.
--
-- Patches in this version (marked PATCH):
--   * entries.prev_hash is UNIQUE, so the chain cannot fork.
--   * instructions can record a live go-ahead (and its revocation).
--   * limits carries budget_cap_cents; orders carry margin_per_unit_cents, so the
--     remaining-budget check can run (views committed_capital, remaining_budget).
--   * log_events records decisions that are not orders, errors, config notes.
--   * entries can record transfers between accounts (transfer_in, transfer_out).
--   * sizing_baseline view: balance right after the latest withdrawal.
--   * more append-only triggers (scorecards, prediction_resolutions, reconciliations, log_events).
-- Every connection must run PRAGMA foreign_keys = ON (ledger_chain.open_db does this).

PRAGMA foreign_keys = ON;

-- Paper and live never share an account. Several accounts per market are allowed
-- (a prop firm may allow several funded accounts), so name is the only unique key.
CREATE TABLE accounts (
  id               INTEGER PRIMARY KEY,
  name             TEXT NOT NULL UNIQUE,            -- e.g. 'futures-paper'
  market           TEXT NOT NULL,                   -- futures, crypto_futures, stocks, polymarket_weather, ...
  mode             TEXT NOT NULL CHECK (mode IN ('paper','live','prop_sim')),
  -- 'prop_firm' = the starting capital belongs to the firm, not to you. Informational for the UI;
  -- the earnings views below already ignore every deposit, so firm capital can never count as earned.
  funding_source   TEXT NOT NULL DEFAULT 'own' CHECK (funding_source IN ('own','prop_firm')),
  platform        TEXT NOT NULL,                   -- ninjatrader, webull, polymarket, ...
  currency         TEXT NOT NULL DEFAULT 'USD',
  created_ts       TEXT NOT NULL
);

-- Risk limits. Never edited: a change is a new row. The latest row per account is current.
-- Percent defaults chosen 2026-10-28 (paper-only; revisit before live money).
-- For prop accounts the firm's own dollar rules (prop_rule_sets) matter more than these percents.
CREATE TABLE limits (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id           INTEGER NOT NULL REFERENCES accounts(id),
  effective_ts         TEXT NOT NULL,
  budget_cap_cents     INTEGER NOT NULL CHECK (budget_cap_cents > 0),   -- PATCH: hard budget cap
  risk_per_trade_pct   REAL NOT NULL DEFAULT 3.0,
  daily_loss_pct       REAL NOT NULL DEFAULT 8.0,
  max_drawdown_pct     REAL NOT NULL DEFAULT 25.0,
  max_leverage         REAL NOT NULL,
  require_stop         INTEGER NOT NULL DEFAULT 1 CHECK (require_stop IN (0,1)),
  set_by               TEXT NOT NULL DEFAULT 'user', -- only the user changes limits
  reason               TEXT NOT NULL
);

-- Hard per-instrument contract caps (e.g. MNQ vs NQ). Never edited: a change is a new row.
-- Stops mix-ups like 15 NQ instead of 15 MNQ. An instrument with no cap row is refused.
CREATE TABLE instrument_limits (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id     INTEGER NOT NULL REFERENCES accounts(id),
  instrument     TEXT NOT NULL,                    -- e.g. 'MNQ', 'NQ', 'ZN'
  effective_ts   TEXT NOT NULL,
  max_contracts  REAL NOT NULL CHECK (max_contracts >= 0),
  set_by         TEXT NOT NULL DEFAULT 'user',
  reason         TEXT NOT NULL
);

-- Strategies and every variant tested (feeds the multiple-testing counter).
CREATE TABLE strategies (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL,
  parent_id      INTEGER REFERENCES strategies(id), -- variant of another strategy
  variant_label  TEXT,
  created_ts     TEXT NOT NULL
);

-- Everything you tell the system through the dashboard (pause, go-ahead, budget change, ...).
-- Latest pause/resume row wins; latest go_ahead/revoke_go_ahead row wins. account_id NULL = whole system.
CREATE TABLE instructions (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL,
  account_id   INTEGER REFERENCES accounts(id),
  kind         TEXT NOT NULL CHECK (kind IN
                 ('pause','resume','go_ahead','revoke_go_ahead','limit_change','budget_change','note','other')),
  payload      TEXT NOT NULL,                       -- JSON
  issued_by    TEXT NOT NULL DEFAULT 'user'
);

-- What a bot proposed and what the ledger decided. Idempotent via order_uid.
CREATE TABLE orders (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  order_uid             TEXT NOT NULL UNIQUE,       -- stops duplicates after a restart
  ts                    TEXT NOT NULL,
  account_id            INTEGER NOT NULL REFERENCES accounts(id),
  strategy_id           INTEGER REFERENCES strategies(id),
  market_condition      TEXT,                       -- trending, choppy, ...
  proposed_by           TEXT NOT NULL,              -- agent name
  instrument            TEXT NOT NULL,
  side                  TEXT NOT NULL CHECK (side IN ('buy','sell')),
  quantity              REAL NOT NULL,
  entry_price           REAL,
  stop_price            REAL,
  leverage              REAL,
  margin_per_unit_cents INTEGER,                    -- PATCH: margin or notional per contract/unit
  risk_cents            INTEGER,                    -- worst-case loss at the stop
  reasoning             TEXT,
  decision              TEXT NOT NULL CHECK (decision IN ('approved','refused')),
  refusal_reasons       TEXT,                       -- JSON list, set when refused
  checks                TEXT NOT NULL               -- JSON: every check run and its result
);

CREATE TABLE fills (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id         INTEGER NOT NULL REFERENCES orders(id),
  ts               TEXT NOT NULL,
  quantity         REAL NOT NULL,
  price            REAL NOT NULL,
  fee_cents        INTEGER NOT NULL DEFAULT 0,
  funding_cents    INTEGER NOT NULL DEFAULT 0,
  section_1256     INTEGER NOT NULL DEFAULT 0 CHECK (section_1256 IN (0,1)), -- may qualify; CPA confirms
  lot_open_ts      TEXT,                            -- tax-lot date for stocks
  lot_cost_cents   INTEGER
);

-- The money ledger. Hash-chained: each row stores the hash of the row before it.
-- Balance = SUM(amount_cents) per account. Corrections are reversal rows, never edits.
CREATE TABLE entries (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  ts                 TEXT NOT NULL,
  account_id         INTEGER NOT NULL REFERENCES accounts(id),
  entry_type         TEXT NOT NULL CHECK (entry_type IN
                       ('deposit','withdrawal','realized_pnl','fee','funding','adjustment','reversal',
                        'budget_set','eval_fee','payout','transfer_in','transfer_out')),
  amount_cents       INTEGER NOT NULL,              -- signed
  asset              TEXT,
  strategy_id        INTEGER REFERENCES strategies(id),
  order_id           INTEGER REFERENCES orders(id),
  reverses_entry_id  INTEGER REFERENCES entries(id),
  reasoning          TEXT,
  host               TEXT,                          -- machine/location that produced it
  prev_hash          TEXT NOT NULL UNIQUE,          -- PATCH: UNIQUE so the chain cannot fork
  hash               TEXT NOT NULL UNIQUE           -- SHA-256 over this row's fields + prev_hash
);

-- PATCH: everything else that must be logged: decisions that never became an order,
-- signals, errors, config notes. Append-only.
CREATE TABLE log_events (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL,
  account_id   INTEGER REFERENCES accounts(id),     -- NULL = whole system
  actor        TEXT NOT NULL,                       -- agent name, 'system' or 'user'
  kind         TEXT NOT NULL CHECK (kind IN
                 ('decision','no_trade','signal','error','config_change','note')),
  strategy_id  INTEGER REFERENCES strategies(id),
  reasoning    TEXT,
  detail       TEXT,                                -- JSON
  host         TEXT
);

-- Predictions for the Polymarket students; resolution is a separate row.
CREATE TABLE predictions (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ts             TEXT NOT NULL,
  student        TEXT NOT NULL,                     -- weather_ksfo, weather_klax, btc_5m, sports, ...
  market_ref     TEXT NOT NULL,
  bucket_label   TEXT,                              -- e.g. '68-69F'
  probability    REAL NOT NULL CHECK (probability BETWEEN 0 AND 1),
  market_odds    REAL,
  reasoning      TEXT
);
CREATE TABLE prediction_resolutions (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  prediction_id  INTEGER NOT NULL REFERENCES predictions(id),
  resolved_ts    TEXT NOT NULL,
  outcome        INTEGER NOT NULL CHECK (outcome IN (0,1)),
  source         TEXT NOT NULL                      -- polymarket, nws_report, ...
);

-- Scorecard snapshots (computed, appended each time; never overwritten).
CREATE TABLE scorecards (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  computed_ts      TEXT NOT NULL,
  strategy_id      INTEGER NOT NULL REFERENCES strategies(id),
  market           TEXT NOT NULL,
  market_condition TEXT,
  n_trades         INTEGER NOT NULL,
  win_rate         REAL,
  avg_risk_reward  REAL,
  sharpe           REAL,
  t_stat           REAL,
  variants_tested  INTEGER NOT NULL DEFAULT 1,      -- multiple-testing counter at the time
  counts_as_proven INTEGER NOT NULL DEFAULT 0 CHECK (counts_as_proven IN (0,1))
);

-- Daily reconciliation against the platform's reported balance.
CREATE TABLE reconciliations (
  id                      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts                      TEXT NOT NULL,
  account_id              INTEGER NOT NULL REFERENCES accounts(id),
  ledger_balance_cents    INTEGER NOT NULL,
  platform_balance_cents  INTEGER,                  -- NULL if the platform can't report it (paper)
  diff_cents              INTEGER,
  alerted                 INTEGER NOT NULL DEFAULT 0
);

-- Prop-firm rule simulation (paper accounts run under a chosen rule set).
-- Copy the values from the firm's own help center when you set up an account; never assume them.
CREATE TABLE prop_rule_sets (
  id                  INTEGER PRIMARY KEY AUTOINCREMENT,
  name                TEXT NOT NULL UNIQUE,         -- e.g. 'generic-eod-50k'
  drawdown_type       TEXT NOT NULL CHECK (drawdown_type IN ('trailing','end_of_day')),
  max_drawdown_cents  INTEGER NOT NULL,
  daily_loss_cents    INTEGER,
  consistency_pct     REAL,                         -- best day must be under this % of total profit
  profit_target_cents INTEGER
);
CREATE TABLE prop_sim_days (
  id                  INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id          INTEGER NOT NULL REFERENCES accounts(id),
  rule_set_id         INTEGER NOT NULL REFERENCES prop_rule_sets(id),
  day                 TEXT NOT NULL,
  high_water_cents    INTEGER NOT NULL,
  floor_cents         INTEGER NOT NULL,             -- the balance that would end the "account"
  end_balance_cents   INTEGER NOT NULL,
  breached            INTEGER NOT NULL DEFAULT 0 CHECK (breached IN (0,1)),
  breach_reason       TEXT,                         -- starts with 'daily_loss' or 'max_drawdown'
  UNIQUE (account_id, rule_set_id, day)
);

-- Positions are derived from fills, never stored.
CREATE VIEW open_positions AS
SELECT o.account_id, o.instrument,
       SUM(CASE o.side WHEN 'buy' THEN f.quantity ELSE -f.quantity END) AS net_quantity
FROM fills f JOIN orders o ON o.id = f.order_id
GROUP BY o.account_id, o.instrument
HAVING ABS(net_quantity) > 1e-12;

CREATE VIEW account_balance AS
SELECT account_id, SUM(amount_cents) AS balance_cents FROM entries GROUP BY account_id;

-- PATCH: margin tied up by open positions, using the latest approved order's margin per unit.
CREATE VIEW committed_capital AS
SELECT p.account_id,
       CAST(ROUND(SUM(ABS(p.net_quantity) * COALESCE(
         (SELECT o.margin_per_unit_cents FROM orders o
           WHERE o.account_id = p.account_id AND o.instrument = p.instrument
             AND o.decision = 'approved' AND o.margin_per_unit_cents IS NOT NULL
           ORDER BY o.id DESC LIMIT 1), 0))) AS INTEGER) AS committed_cents
FROM open_positions p GROUP BY p.account_id;

-- PATCH: the number the circuit breaker checks. NULL (no limits row) means refuse (fail closed).
CREATE VIEW remaining_budget AS
SELECT a.id AS account_id,
       MIN(l.budget_cap_cents, COALESCE(b.balance_cents, 0)) - COALESCE(c.committed_cents, 0) AS remaining_cents
FROM accounts a
LEFT JOIN limits l ON l.id = (SELECT MAX(id) FROM limits WHERE account_id = a.id)
LEFT JOIN account_balance b ON b.account_id = a.id
LEFT JOIN committed_capital c ON c.account_id = a.id;

-- PATCH: compounding baseline = balance right after the latest withdrawal or outgoing transfer.
-- NULL means no reset yet (use the initial budget). Withdrawals are not losses.
CREATE VIEW sizing_baseline AS
SELECT a.id AS account_id,
       (SELECT SUM(e.amount_cents) FROM entries e
         WHERE e.account_id = a.id
           AND e.id <= (SELECT MAX(w.id) FROM entries w
                         WHERE w.account_id = a.id
                           AND w.entry_type IN ('withdrawal','transfer_out','payout'))) AS baseline_cents
FROM accounts a;

-- Real project results: negative payout outflows received by the owner minus evaluation fees.
-- Simulated per-trade commissions affect trading results, not real project spending.
CREATE VIEW prop_net_result AS
SELECT account_id,
       SUM(CASE WHEN entry_type='payout' THEN -amount_cents ELSE 0 END) AS payouts_cents,
       SUM(CASE WHEN entry_type='eval_fee' THEN amount_cents ELSE 0 END) AS fees_cents,
       SUM(CASE WHEN entry_type='payout' THEN -amount_cents
                WHEN entry_type='eval_fee' THEN amount_cents ELSE 0 END) AS net_cents
FROM entries GROUP BY account_id;

-- PATCH (2026-11-12): what the bots actually EARNED. Only trading results and trading costs count
-- (realized_pnl, fee, funding, eval_fee). Deposits (including capital a prop firm gives us), withdrawals,
-- payouts, transfers, budget markers and adjustments never count, so firm-provided capital can never
-- inflate an earnings number. A reversal counts only when it reverses an entry that counts.
-- Balance and earned are different numbers: a $10,000 firm account that made $1,000 has balance
-- $11,000 and earned $1,000.
CREATE VIEW earned_entries AS
SELECT e.id, e.ts, e.account_id, a.market, a.mode, a.funding_source,
       e.amount_cents, e.asset, e.strategy_id
FROM entries e
JOIN accounts a ON a.id = e.account_id
LEFT JOIN entries r ON r.id = e.reverses_entry_id
WHERE e.entry_type IN ('realized_pnl','fee','funding','eval_fee')
   OR (e.entry_type = 'reversal' AND r.entry_type IN ('realized_pnl','fee','funding','eval_fee'));

-- For a day, month or all-time number, sum earned_entries WHERE ts is inside the window.
CREATE VIEW earned_by_account AS
SELECT a.id AS account_id, a.name, a.market, a.mode, a.funding_source,
       COALESCE(SUM(x.amount_cents), 0) AS earned_cents
FROM accounts a
LEFT JOIN earned_entries x ON x.account_id = a.id
GROUP BY a.id;

-- The Home page total for live mode. Paper and prop_sim results are practice money and never mix in.
CREATE VIEW earned_total_live AS
SELECT COALESCE(SUM(earned_cents), 0) AS earned_cents
FROM earned_by_account WHERE mode = 'live';

-- Append-only enforcement: updates and deletes are refused.
-- prop_rule_sets, prop_sim_days and strategies stay editable on purpose (daily simulation rows, renames).
-- Improvement notes (added 2026-11-13). A bot, the system or the user writes a note when
-- something may need a change (code, a strategy, data, cost, risk, the screen). Notes never
-- change anything by themselves: Tito reads them and brings them to Claude. Append-only; a
-- note's progress is a later row in improvement_note_status.
CREATE TABLE improvement_notes (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  ts               TEXT NOT NULL,
  source           TEXT NOT NULL,                   -- agent name, 'system' or 'user'
  account_id       INTEGER REFERENCES accounts(id), -- NULL = whole system
  area             TEXT NOT NULL CHECK (area IN
                     ('code','strategy','data','cost','risk','screen','other')),
  severity         TEXT NOT NULL CHECK (severity IN ('info','attention','urgent')),
  title            TEXT NOT NULL,
  what_happened    TEXT NOT NULL,
  suggested_change TEXT,
  evidence         TEXT                             -- JSON: {"log_event_ids":[..],"order_ids":[..]}
);

CREATE TABLE improvement_note_status (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id    INTEGER NOT NULL REFERENCES improvement_notes(id),
  ts         TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('open','sent_to_claude','done','dismissed')),
  changed_by TEXT NOT NULL DEFAULT 'user',
  comment    TEXT
);

CREATE VIEW improvement_notes_current AS
SELECT n.*, COALESCE((SELECT s.status FROM improvement_note_status s WHERE s.note_id = n.id
                      ORDER BY s.id DESC LIMIT 1), 'open') AS status
FROM improvement_notes n;

-- Prop firm accounts (added 2026-11-14). A prop account is a normal account plus a row here.
-- The firm's rules are copied in by hand from the firm's own help center (set_firm_rules) and
-- must be re-checked at least every 30 days before a new account can be added.
-- Never edited: a change is a new row, and the latest row per firm / account is current.
CREATE TABLE prop_firm_caps (
  id                     INTEGER PRIMARY KEY AUTOINCREMENT,
  ts                     TEXT NOT NULL,
  firm                   TEXT NOT NULL,
  max_accounts           INTEGER,                    -- evaluation + funded combined, NULL = no cap
  max_funded_accounts    INTEGER,
  max_total_margin_cents INTEGER,                    -- cap on margin in use across all this firm's accounts
  hedging_allowed        INTEGER NOT NULL DEFAULT 0 CHECK (hedging_allowed IN (0,1)),
  rules_source           TEXT NOT NULL,              -- where the rules were copied from (a link)
  rules_checked_on       TEXT NOT NULL               -- date Tito last read them there
);
CREATE VIEW prop_firm_caps_current AS
SELECT * FROM prop_firm_caps WHERE id IN (SELECT MAX(id) FROM prop_firm_caps GROUP BY firm);

CREATE TABLE prop_accounts (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT NOT NULL,
  account_id    INTEGER NOT NULL REFERENCES accounts(id),
  firm          TEXT NOT NULL,
  rule_set_id   INTEGER NOT NULL REFERENCES prop_rule_sets(id),
  size_cents    INTEGER NOT NULL CHECK (size_cents > 0),   -- the firm's capital
  stage         TEXT NOT NULL CHECK (stage IN ('evaluation','funded')),
  buffer_pct    REAL NOT NULL CHECK (buffer_pct > 0 AND buffer_pct <= 100),
  note          TEXT
);
CREATE VIEW prop_accounts_current AS
SELECT * FROM prop_accounts WHERE id IN (SELECT MAX(id) FROM prop_accounts GROUP BY account_id);

-- Which instruments are the same thing for hedging checks (MNQ and NQ both follow the Nasdaq).
-- An instrument not listed here is its own group.
CREATE TABLE instrument_groups (
  instrument TEXT PRIMARY KEY,
  underlying TEXT NOT NULL
);

-- What a previous owner's bots learned (added 2026-11-14). Loaded from a shareable copy.
-- It is advice only: it never counts toward the go-live review (the CHECK makes that impossible),
-- it is kept apart from this app's own scorecards, and it holds no money amounts or accounts.
CREATE TABLE inherited_learning (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  loaded_ts          TEXT NOT NULL,
  source_label       TEXT NOT NULL,
  strategy           TEXT NOT NULL,
  variant_label      TEXT,
  market             TEXT NOT NULL,
  market_condition   TEXT,
  n_trades           INTEGER NOT NULL,
  win_rate           REAL,
  avg_risk_reward    REAL,
  sharpe             REAL,
  t_stat             REAL,
  variants_tested    INTEGER NOT NULL DEFAULT 1,
  counts_toward_golive INTEGER NOT NULL DEFAULT 0 CHECK (counts_toward_golive = 0)
);
CREATE TABLE inherited_lessons (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  loaded_ts         TEXT NOT NULL,
  source_label      TEXT NOT NULL,
  area              TEXT NOT NULL,
  title             TEXT NOT NULL,
  what_happened     TEXT NOT NULL,
  suggested_change  TEXT
);

CREATE TRIGGER entries_no_update BEFORE UPDATE ON entries BEGIN SELECT RAISE(ABORT,'entries are append-only'); END;
CREATE TRIGGER entries_no_delete BEFORE DELETE ON entries BEGIN SELECT RAISE(ABORT,'entries are append-only'); END;
CREATE TRIGGER orders_no_update  BEFORE UPDATE ON orders  BEGIN SELECT RAISE(ABORT,'orders are append-only'); END;
CREATE TRIGGER orders_no_delete  BEFORE DELETE ON orders  BEGIN SELECT RAISE(ABORT,'orders are append-only'); END;
CREATE TRIGGER fills_no_update   BEFORE UPDATE ON fills   BEGIN SELECT RAISE(ABORT,'fills are append-only'); END;
CREATE TRIGGER fills_no_delete   BEFORE DELETE ON fills   BEGIN SELECT RAISE(ABORT,'fills are append-only'); END;
CREATE TRIGGER limits_no_update  BEFORE UPDATE ON limits  BEGIN SELECT RAISE(ABORT,'limits are append-only'); END;
CREATE TRIGGER limits_no_delete  BEFORE DELETE ON limits  BEGIN SELECT RAISE(ABORT,'limits are append-only'); END;
CREATE TRIGGER instr_no_update   BEFORE UPDATE ON instructions BEGIN SELECT RAISE(ABORT,'instructions are append-only'); END;
CREATE TRIGGER instr_no_delete   BEFORE DELETE ON instructions BEGIN SELECT RAISE(ABORT,'instructions are append-only'); END;
CREATE TRIGGER pred_no_update    BEFORE UPDATE ON predictions BEGIN SELECT RAISE(ABORT,'predictions are append-only'); END;
CREATE TRIGGER pred_no_delete    BEFORE DELETE ON predictions BEGIN SELECT RAISE(ABORT,'predictions are append-only'); END;
CREATE TRIGGER instlim_no_update BEFORE UPDATE ON instrument_limits BEGIN SELECT RAISE(ABORT,'instrument_limits are append-only'); END;
CREATE TRIGGER instlim_no_delete BEFORE DELETE ON instrument_limits BEGIN SELECT RAISE(ABORT,'instrument_limits are append-only'); END;
CREATE TRIGGER predres_no_update BEFORE UPDATE ON prediction_resolutions BEGIN SELECT RAISE(ABORT,'prediction_resolutions are append-only'); END;
CREATE TRIGGER predres_no_delete BEFORE DELETE ON prediction_resolutions BEGIN SELECT RAISE(ABORT,'prediction_resolutions are append-only'); END;
CREATE TRIGGER score_no_update   BEFORE UPDATE ON scorecards BEGIN SELECT RAISE(ABORT,'scorecards are append-only'); END;
CREATE TRIGGER score_no_delete   BEFORE DELETE ON scorecards BEGIN SELECT RAISE(ABORT,'scorecards are append-only'); END;
CREATE TRIGGER recon_no_update   BEFORE UPDATE ON reconciliations BEGIN SELECT RAISE(ABORT,'reconciliations are append-only'); END;
CREATE TRIGGER recon_no_delete   BEFORE DELETE ON reconciliations BEGIN SELECT RAISE(ABORT,'reconciliations are append-only'); END;
CREATE TRIGGER logev_no_update   BEFORE UPDATE ON log_events BEGIN SELECT RAISE(ABORT,'log_events are append-only'); END;
CREATE TRIGGER logev_no_delete   BEFORE DELETE ON log_events BEGIN SELECT RAISE(ABORT,'log_events are append-only'); END;
CREATE TRIGGER impn_no_update    BEFORE UPDATE ON improvement_notes BEGIN SELECT RAISE(ABORT,'improvement_notes are append-only'); END;
CREATE TRIGGER impn_no_delete    BEFORE DELETE ON improvement_notes BEGIN SELECT RAISE(ABORT,'improvement_notes are append-only'); END;
CREATE TRIGGER impns_no_update   BEFORE UPDATE ON improvement_note_status BEGIN SELECT RAISE(ABORT,'improvement_note_status is append-only'); END;
CREATE TRIGGER impns_no_delete   BEFORE DELETE ON improvement_note_status BEGIN SELECT RAISE(ABORT,'improvement_note_status is append-only'); END;
CREATE TRIGGER pfc_no_update     BEFORE UPDATE ON prop_firm_caps BEGIN SELECT RAISE(ABORT,'prop_firm_caps are append-only'); END;
CREATE TRIGGER pfc_no_delete     BEFORE DELETE ON prop_firm_caps BEGIN SELECT RAISE(ABORT,'prop_firm_caps are append-only'); END;
CREATE TRIGGER pa_no_update      BEFORE UPDATE ON prop_accounts BEGIN SELECT RAISE(ABORT,'prop_accounts are append-only'); END;
CREATE TRIGGER pa_no_delete      BEFORE DELETE ON prop_accounts BEGIN SELECT RAISE(ABORT,'prop_accounts are append-only'); END;
CREATE TRIGGER il_no_update      BEFORE UPDATE ON inherited_learning BEGIN SELECT RAISE(ABORT,'inherited_learning is append-only'); END;
CREATE TRIGGER il_no_delete      BEFORE DELETE ON inherited_learning BEGIN SELECT RAISE(ABORT,'inherited_learning is append-only'); END;
CREATE TRIGGER ilx_no_update     BEFORE UPDATE ON inherited_lessons BEGIN SELECT RAISE(ABORT,'inherited_lessons is append-only'); END;
CREATE TRIGGER ilx_no_delete     BEFORE DELETE ON inherited_lessons BEGIN SELECT RAISE(ABORT,'inherited_lessons is append-only'); END;

-- ===== Lucid Trading rules, futures only (added 2026-11-14) =====
-- Per account: the dollar rules copied from Lucid's help center. A change is a new row.
CREATE TABLE lucid_rules (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  ts                   TEXT NOT NULL,
  account_id           INTEGER NOT NULL REFERENCES accounts(id),
  plan                 TEXT NOT NULL CHECK (plan IN ('daily','flex','pro','direct')),
  start_balance_cents  INTEGER NOT NULL CHECK (start_balance_cents > 0),
  mll_cents            INTEGER NOT NULL CHECK (mll_cents > 0),      -- max loss limit amount
  dll_cents            INTEGER CHECK (dll_cents IS NULL OR dll_cents > 0),   -- NULL = daily loss limit off
  lock_offset_cents    INTEGER NOT NULL DEFAULT 10000,              -- once locked, the line stays at start + this
  buffer_pct           REAL NOT NULL DEFAULT 80 CHECK (buffer_pct > 0 AND buffer_pct <= 100),
  news_flat_required   INTEGER NOT NULL CHECK (news_flat_required IN (0,1)),   -- 1 on LucidDaily
  news_block_before_s  INTEGER NOT NULL DEFAULT 600,                -- no new risk this long before an event
  news_flat_before_s   INTEGER NOT NULL DEFAULT 180,                -- be flat this long before (Lucid: 60)
  news_after_s         INTEGER NOT NULL DEFAULT 180,                -- stay flat this long after (Lucid: 60)
  max_tenths           INTEGER CHECK (max_tenths IS NULL OR max_tenths > 0),  -- size cap in tenths of a mini (4 minis = 40; micro = 1)
  close_et             TEXT NOT NULL DEFAULT '16:45',               -- Lucid closes positions at this New York time
  close_margin_s       INTEGER NOT NULL DEFAULT 900,                -- bots are flat this long before the close
  block_close_s        INTEGER NOT NULL DEFAULT 1800,               -- no new risk this long before the close
  note                 TEXT
);
CREATE VIEW lucid_rules_current AS
SELECT * FROM lucid_rules WHERE id IN (SELECT MAX(id) FROM lucid_rules GROUP BY account_id);

-- Real-time equity samples (balance + open profit/loss), written by the watchdog. The intraday
-- trailing line follows the highest equity ever seen, so every sample is kept.
CREATE TABLE equity_marks (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              TEXT NOT NULL,
  account_id      INTEGER NOT NULL REFERENCES accounts(id),
  open_pnl_cents  INTEGER NOT NULL,
  balance_cents   INTEGER NOT NULL,
  equity_cents    INTEGER NOT NULL
);

-- High-impact USD news the bots must be flat around (loaded from a calendar by load_news_events).
CREATE TABLE news_events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_utc     TEXT NOT NULL,           -- when the event happens
  name       TEXT NOT NULL,
  currency   TEXT NOT NULL,
  impact     TEXT NOT NULL,
  source     TEXT NOT NULL,
  loaded_ts  TEXT NOT NULL
);
CREATE TABLE news_calendar_loads (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL,
  source       TEXT NOT NULL,
  range_from   TEXT NOT NULL,
  range_to     TEXT NOT NULL,
  event_count  INTEGER NOT NULL
);

-- Markets Lucid treats as correlated for hedging (all equity index futures are one group, etc.).
-- Per firm, so other firms are not affected. An instrument not listed falls back to instrument_groups.
CREATE TABLE correlation_groups (
  firm        TEXT NOT NULL,
  instrument  TEXT NOT NULL,
  group_name  TEXT NOT NULL,
  PRIMARY KEY (firm, instrument)
);

CREATE TRIGGER lr_no_update    BEFORE UPDATE ON lucid_rules BEGIN SELECT RAISE(ABORT,'lucid_rules are append-only'); END;
CREATE TRIGGER lr_no_delete    BEFORE DELETE ON lucid_rules BEGIN SELECT RAISE(ABORT,'lucid_rules are append-only'); END;
CREATE TRIGGER eqm_no_update   BEFORE UPDATE ON equity_marks BEGIN SELECT RAISE(ABORT,'equity_marks are append-only'); END;
CREATE TRIGGER eqm_no_delete   BEFORE DELETE ON equity_marks BEGIN SELECT RAISE(ABORT,'equity_marks are append-only'); END;
CREATE TRIGGER ne_no_update    BEFORE UPDATE ON news_events BEGIN SELECT RAISE(ABORT,'news_events are append-only'); END;
CREATE TRIGGER ne_no_delete    BEFORE DELETE ON news_events BEGIN SELECT RAISE(ABORT,'news_events are append-only'); END;
CREATE TRIGGER ncl_no_update   BEFORE UPDATE ON news_calendar_loads BEGIN SELECT RAISE(ABORT,'news_calendar_loads are append-only'); END;
CREATE TRIGGER ncl_no_delete   BEFORE DELETE ON news_calendar_loads BEGIN SELECT RAISE(ABORT,'news_calendar_loads are append-only'); END;

-- Market holidays and early closes, typed in by hand from the exchange calendar (New York dates).
CREATE TABLE market_closures (
  date_et   TEXT PRIMARY KEY,           -- 2026-11-27
  close_et  TEXT NOT NULL,              -- 'HH:MM' New York time positions must be closed by that day
  note      TEXT
);

-- Alerts: things Tito should know about now (a failed news feed, a missing heartbeat). Delivery to the
-- phone is a later piece; the table is the record, the dashboard shows the open ones.
CREATE TABLE alerts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  source      TEXT NOT NULL,
  severity    TEXT NOT NULL CHECK (severity IN ('info','attention','urgent')),
  title       TEXT NOT NULL,
  detail      TEXT,
  dedupe_key  TEXT NOT NULL
);
CREATE TRIGGER al_no_update BEFORE UPDATE ON alerts BEGIN SELECT RAISE(ABORT,'alerts are append-only'); END;
CREATE TRIGGER al_no_delete BEFORE DELETE ON alerts BEGIN SELECT RAISE(ABORT,'alerts are append-only'); END;

-- ===== Research notes: how the bots use them (added 2026-11-15) =====
-- Notes live as files in research_notes/. These tables record WHICH note informed WHICH decision, and
-- Tito's verdict on a note. A note can never promote itself: only Tito sets a status.
CREATE TABLE note_uses (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  note_id     TEXT NOT NULL,
  note_hash   TEXT NOT NULL,            -- which version of the note text was shown
  agent       TEXT NOT NULL,
  account_id  INTEGER REFERENCES accounts(id),
  decision_ref TEXT                     -- order or log event the note informed
);
CREATE TABLE note_status (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        TEXT NOT NULL,
  note_id   TEXT NOT NULL,
  status    TEXT NOT NULL CHECK (status IN ('untested','supported','rejected')),
  set_by    TEXT NOT NULL CHECK (set_by = 'tito'),
  reason    TEXT
);
CREATE TRIGGER nu_no_update BEFORE UPDATE ON note_uses BEGIN SELECT RAISE(ABORT,'note_uses are append-only'); END;
CREATE TRIGGER nu_no_delete BEFORE DELETE ON note_uses BEGIN SELECT RAISE(ABORT,'note_uses are append-only'); END;
CREATE TRIGGER ns_no_update BEFORE UPDATE ON note_status BEGIN SELECT RAISE(ABORT,'note_status is append-only'); END;
CREATE TRIGGER ns_no_delete BEFORE DELETE ON note_status BEGIN SELECT RAISE(ABORT,'note_status is append-only'); END;
