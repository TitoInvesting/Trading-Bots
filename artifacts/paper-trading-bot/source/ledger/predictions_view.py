"""Jinja template for the /predictions page. Rendered by dashboard.py with autoescaping."""

TEMPLATE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Predictions</title>
{{ style|safe }}
<style>
.adv{background:rgba(255,180,84,.12);border:1px solid rgba(255,180,84,.55);border-left:4px solid var(--amber);color:var(--text);padding:12px 14px;border-radius:10px;margin:10px 0;font-weight:600}
.adv b{color:var(--amber);letter-spacing:.05em}
.note{border-left:3px solid var(--blue);background:var(--card);padding:10px 14px;border-radius:8px;margin:10px 0;font-size:13.5px;color:var(--mut)}
.note b{color:var(--text)}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.04em;white-space:nowrap}
.b-ok{background:rgba(94,211,160,.14);color:var(--green);border:1px solid rgba(94,211,160,.45)}
.b-stale{background:rgba(255,180,84,.14);color:var(--amber);border:1px solid rgba(255,180,84,.45)}
.b-missing{background:rgba(255,122,107,.14);color:var(--red);border:1px solid rgba(255,122,107,.45)}
.b-bet{background:rgba(108,180,255,.14);color:var(--blue);border:1px solid rgba(108,180,255,.45)}
.b-pass,.b-pend{background:var(--btn);color:var(--mut);border:1px solid var(--field)}
.b-won{background:rgba(94,211,160,.14);color:var(--green);border:1px solid rgba(94,211,160,.45)}
.b-lost{background:rgba(255,122,107,.14);color:var(--red);border:1px solid rgba(255,122,107,.45)}
.pos{color:var(--green);font-weight:700}.neg{color:var(--red);font-weight:700}.na{color:var(--mut)}
.filters{display:grid;grid-template-columns:1fr;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;align-items:end}
.filters label,.grid-form label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--mut);font-weight:600;min-width:0}
.filters select,.grid-form input,.grid-form select,.grid-form textarea{width:100%}
.grid-form{display:grid;grid-template-columns:1fr;gap:10px;margin-top:10px}
.grid-form .wide{grid-column:1/-1}
.cards{display:grid;grid-template-columns:1fr;gap:10px;margin-top:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;transition:border-color .15s;min-width:0;overflow-wrap:anywhere}
.card:hover,.card:focus-within{border-color:var(--field)}
.card.r-bet{border-left:3px solid var(--blue)}.card.r-pass{border-left:3px solid var(--field)}
.meta{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;font-size:12.5px;color:var(--mut)}
.card h4{margin:8px 0 6px;font-size:15px;line-height:1.35}
.kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 12px;margin:8px 0;font-size:13.5px}
.kv div{display:flex;flex-direction:column}.kv div > span{font-size:11.5px;color:var(--mut);text-transform:uppercase;letter-spacing:.05em}
.kv strong{font-variant-numeric:tabular-nums}
.why{color:var(--mut);font-size:14px;white-space:pre-wrap;margin:6px 0 0;border-top:1px solid var(--line);padding-top:6px}
.empty{color:var(--mut);font-size:14px;padding:12px 14px;border:1px dashed var(--line);border-radius:12px;margin-top:10px}
.msg{background:var(--card);border:1px solid var(--blue);border-radius:10px;padding:10px 14px;margin:10px 0}
button.primary{background:var(--blue);border-color:var(--blue);color:#06223F}
button,summary,.nav a,.btnlink{min-height:44px}
.nav a,.btnlink{display:inline-flex;align-items:center}
.nav form{flex-wrap:wrap}.nav select{min-width:0}
summary{display:flex;align-items:center}
.plat{width:100%;min-width:0;font-size:13px;margin-top:6px}.plat td,.plat th{padding:6px 4px}
.mkt td{font-variant-numeric:tabular-nums}
.verdict{margin-top:8px;font-weight:700}
@media(min-width:700px){.cards{grid-template-columns:1fr 1fr}.grid-form{grid-template-columns:1fr 1fr}.filters{grid-template-columns:1fr 1fr auto}.kv{grid-template-columns:repeat(4,minmax(0,1fr))}}
</style>
<main>
{{ nav|safe }}
<h1>Predictions</h1>
<div class="adv" role="note"><b>ADVISORY ONLY</b> — You place any bet yourself. Never bet if a platform's Rule Sheet is missing or stale.</div>
<p><small>Paper research: student forecasts are compared against event outcomes. Nothing on this page places a real bet. Rule Sheets live on <a href="/to-add">To-Add</a>.</small></p>
{% if msg %}<div class="msg" role="status">{{ msg }}</div>{% endif %}

<h2>Weather: When &amp; What to Bet (Polymarket Only)</h2>
<div class="note"><b>Polymarket weather research only.</b> Cities start empty until you add and confirm them below. Recommendations stay advisory and fail closed to PASS whenever the Polymarket weather Rule Sheet is missing or stale.</div>
<form method="post" action="/predictions/weather-scan"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="primary">Run Weather Research Now</button></form>
{% if weather_summaries %}<div class="cards">
{% for w in weather_summaries %}
<article class="card r-{{ w.action }}">
<div class="meta">
<span>{{ w.city_name }} ({{ w.station_id }})</span>
<span class="badge b-pend">{{ 'Daily High' if w.metric == 'high' else 'Daily Low' }}</span>
<span class="badge b-{{ 'bet' if w.action == 'bet' else 'pass' }}">{{ w.action|upper }}</span>
{% if w.rule_status == 'ok' %}<span class="badge b-ok" title="Rule Sheet checked within 30 days">OK</span>{% elif w.rule_status == 'stale' %}<span class="badge b-stale" title="Rule Sheet older than 30 days">STALE</span>{% else %}<span class="badge b-missing" title="No Rule Sheet for this platform and market type">MISSING</span>{% endif %}
</div>
<h4>{% if w.action == 'bet' %}WHAT to bet: {{ w.outcome_label }}{% else %}PASS — {{ w.outcome_label }}{% endif %}</h4>
<div class="kv">
<div><span>WHEN to bet</span><strong>{{ w.when_to_bet }} PT</strong></div>
<div><span>Polymarket closes</span><strong>{% if w.close_time %}{{ w.close_time|la }} LA{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
<div><span>YES ask</span><strong>{% if w.market_ask %}{{ '%.1f'|format(w.market_ask * 100) }}¢{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
<div><span>After-fee net edge</span><strong>{% if w.net_edge is not none %}<span class="{{ 'pos' if w.net_edge > 0 else 'neg' if w.net_edge < 0 else 'na' }}">{{ '%+.1f'|format(w.net_edge * 100) }}%</span>{% else %}<span class="na">n/a</span>{% endif %}</strong></div>
<div><span>Shadow stake</span><strong>${{ '{:,.2f}'.format(w.stake_cents / 100) }}</strong></div>
<div><span>Target date</span><strong>{{ w.target_date }}</strong></div>
</div>
{% if w.reason %}<p class="why">{{ w.reason }}</p>{% endif %}
<details style="margin-top:8px"><summary>Research Details</summary>
<div class="kv">
<div><span>NWS</span><strong>{% if w.nws_f is not none %}{{ '%.1f'|format(w.nws_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
<div><span>GFS</span><strong>{% if w.gfs_f is not none %}{{ '%.1f'|format(w.gfs_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
<div><span>ECMWF</span><strong>{% if w.ecmwf_f is not none %}{{ '%.1f'|format(w.ecmwf_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
<div><span>Combined</span><strong>{% if w.mean_f is not none %}{{ '%.1f'|format(w.mean_f) }} ± {{ '%.1f'|format(w.std_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
</div>
{% if w.meteorology_note %}<p class="why">{{ w.meteorology_note }}</p>{% endif %}
</details>
</article>
{% endfor %}</div>
{% else %}<div class="empty">No weather research recommendations yet. Add a city below and click Run Weather Research Now.</div>{% endif %}

<details style="margin-top:10px"><summary>Manage Weather Cities (Unconfirmed until you add them)</summary>
<form method="post" action="/predictions/cities" class="grid-form">
<input type="hidden" name="csrf" value="{{ csrf }}">
<input type="hidden" name="active" value="1">
<label>City name<input name="city_name" placeholder="New York City" required></label>
<label>Station ID<input name="station_id" placeholder="KNYC" required></label>
<label>Latitude<input name="lat" inputmode="decimal" placeholder="40.7829" required></label>
<label>Longitude<input name="lon" inputmode="decimal" placeholder="-73.9654" required></label>
<label>WHEN window (PT)<input name="window_pt" value="19:00-20:00"></label>
<label>Polymarket query (optional)<input name="polymarket_query" placeholder="NYC temperature"></label>
<div class="wide"><span style="font-size:13px;color:var(--mut);font-weight:600;display:block;margin-bottom:4px">Metrics</span>
<label style="display:inline-flex;flex-direction:row;align-items:center;gap:6px;margin-right:16px"><input type="checkbox" name="metrics" value="high" checked style="width:auto"> Daily High</label>
<label style="display:inline-flex;flex-direction:row;align-items:center;gap:6px"><input type="checkbox" name="metrics" value="low" style="width:auto"> Daily Low</label>
</div>
<div class="wide"><button class="primary">Save Weather City</button></div>
</form>
{% if weather_cities %}<div class="tbl" style="margin-top:10px"><table><thead><tr><th>City</th><th>Station</th><th>Coords</th><th>Metrics</th><th>Window (PT)</th><th>Status</th><th>Action</th></tr></thead><tbody>
{% for c in weather_cities %}<tr>
<td>{{ c.city_name }}</td><td>{{ c.station_id }}</td><td>{{ c.lat }}, {{ c.lon }}</td>
<td>{{ c.metrics|join(', ') }}</td><td>{{ c.window_pt }}</td>
<td><span class="badge {{ 'b-ok' if c.active else 'b-pass' }}">{{ 'Active' if c.active else 'Disabled' }}</span></td>
<td>{% if c.active %}<form method="post" action="/predictions/cities" style="margin:0">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="city_name" value="{{ c.city_name }}">
<input type="hidden" name="station_id" value="{{ c.station_id }}"><input type="hidden" name="lat" value="{{ c.lat }}">
<input type="hidden" name="lon" value="{{ c.lon }}"><input type="hidden" name="window_pt" value="{{ c.window_pt }}">
<input type="hidden" name="polymarket_query" value="{{ c.polymarket_query }}">
{% for m in c.metrics %}<input type="hidden" name="metrics" value="{{ m }}">{% endfor %}
<input type="hidden" name="active" value="0"><button>Disable</button></form>{% else %}<span class="na">—</span>{% endif %}</td>
</tr>{% endfor %}</tbody></table></div>{% endif %}
</details>

<form method="get" action="/predictions" class="filters">
<label>Student<select name="student"><option value=""{% if not selected_student %} selected{% endif %}>All students</option>
{% for s in students %}<option value="{{ s }}"{% if selected_student == s %} selected{% endif %}>{{ s }}</option>{% endfor %}</select></label>
<label>Action<select name="action">{% for v, l in [('', 'All actions'), ('bet', 'bet'), ('pass', 'pass')] %}<option value="{{ v }}"{% if selected_action == v %} selected{% endif %}>{{ l }}</option>{% endfor %}</select></label>
<button>Filter</button>
</form>

<h2>Active Recommendations &amp; Shadow Predictions</h2>
<div class="note"><b>How to read these numbers.</b> Ask is shown in cents per $1 contract (100 cents = $1). The fee is the <b>total estimated fee in dollars for the whole record</b>, shown here in cents. Net edge = probability − (ask + fee estimate), as recorded at logging time. These are snapshot research figures, not a live executable quote.</div>
{% if rows %}<div class="cards">
{% for r in rows %}
<article class="card r-{{ r.action }}">
<div class="meta"><span>{{ r.ts|la }} LA</span>
<span class="badge b-{{ 'bet' if r.action == 'bet' else 'pass' }}">{{ r.action|upper }}</span>
<span class="badge {{ 'b-won' if r.status == 'Won' else 'b-lost' if r.status == 'Lost' else 'b-pend' }}">{{ r.status }}</span>
{% if r.rule_status == 'ok' %}<span class="badge b-ok" title="Rule Sheet checked within 30 days">OK</span>{% elif r.rule_status == 'stale' %}<span class="badge b-stale" title="Rule Sheet older than 30 days">STALE</span>{% else %}<span class="badge b-missing" title="No Rule Sheet for this platform and market type">MISSING</span>{% endif %}
</div>
<h4>{{ r.outcome_label }}</h4>
<div class="meta"><span>Event {{ r.event_id }}</span><span>{{ r.student }}</span><span>{{ r.platform }}</span><span>{{ r.market_type }}</span></div>
<div class="kv">
<div><span>Probability</span><strong>{% if r.prob is not none %}{{ '%.1f'|format(r.prob * 100) }}%{% else %}<em class="na">none</em>{% endif %}</strong></div>
<div><span>Ask</span><strong>{{ '%.1f'|format(r.market_ask * 100) }}¢</strong></div>
<div><span>Fee est. (total)</span><strong>{{ '%.1f'|format(r.fee_est * 100) }}¢</strong></div>
<div><span>Net edge</span><strong>{% if r.net_edge is not none %}<span class="{{ 'pos' if r.net_edge > 0 else 'neg' if r.net_edge < 0 else 'na' }}">{{ '%+.1f'|format(r.net_edge * 100) }}%</span>{% else %}<span class="na">n/a</span>{% endif %}</strong></div>
<div><span>Shadow stake</span><strong>${{ '{:,.2f}'.format(r.stake_cents / 100) }}</strong></div>
</div>
{% if r.reasoning %}<p class="why">{{ r.reasoning }}</p>{% endif %}
</article>
{% endfor %}</div>
{% else %}<div class="empty">No shadow predictions match this filter yet. Log one below to start the record.</div>{% endif %}

<h2>Live Polymarket US Odds (Read-Only)</h2>
<form method="post" action="/predictions/scan-polymarket"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="primary">Scan Polymarket US (read-only, advisory)</button></form>
{% if poly_scan_at %}<p><small>Last scan: {{ poly_scan_at|la }} LA. Prices are a snapshot and may already be out of date.</small></p>{% endif %}
{% if poly_scan is none %}<div class="empty">No scan yet. Scanning only reads public prices; it never places an order.</div>
{% elif poly_scan %}<div class="tbl mkt"><table><thead><tr><th>Ticker</th><th>Title</th><th>Yes ask</th><th>No ask</th><th>Closes (LA)</th></tr></thead><tbody>
{% for m in poly_scan %}<tr><td>{{ m.ticker }}</td><td>{{ m.title }}</td>
<td>{% if m.yes_ask is not none %}{{ '%.1f'|format(m.yes_ask * 100) }}¢{% else %}<span class="na">Unavailable</span>{% endif %}</td>
<td>{% if m.no_ask is not none %}{{ '%.1f'|format(m.no_ask * 100) }}¢{% else %}<span class="na">Unavailable</span>{% endif %}</td>
<td>{% if m.close_time %}{{ m.close_time|la }}{% else %}<span class="na">Unavailable</span>{% endif %}</td></tr>{% endfor %}
</tbody></table></div>
{% else %}<div class="empty">The scan returned no markets.</div>{% endif %}

<h2>Log a Shadow Prediction &amp; Resolve an Event</h2>
<details><summary>Log a shadow prediction (advisory)</summary>
<form method="post" action="/predictions/log" class="grid-form">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Event ID<input name="event_id" required></label>
<label>Student<input name="student" list="student-list" required><datalist id="student-list">{% for s in students %}<option value="{{ s }}">{% endfor %}</datalist></label>
<label>Platform<input name="platform" placeholder="kalshi, polymarket_us…" required></label>
<label>Market type<input name="market_type" placeholder="weather_high, cpi_yoy…" required></label>
<label class="wide">Outcome label<input name="outcome_label" required></label>
<label>Action<select name="action"><option value="bet">bet</option><option value="pass">pass</option></select></label>
<label>Probability (0–1)<input name="prob" inputmode="decimal" placeholder="0.62"><small>Leave blank only for a pass.</small></label>
<label>Market ask (0–1)<input name="market_ask" inputmode="decimal" placeholder="0.55" required><small>0.55 = 55¢ per $1 contract.</small></label>
<label>Fee estimate (total dollars)<input name="fee_est" inputmode="decimal" value="0"><small>Total for the whole record, e.g. 0.07 = 7¢.</small></label>
<label>Shadow stake (cents)<input name="stake_cents" inputmode="numeric" value="0"><small>Whole cents; 100 cents = $1.</small></label>
<label>Max event stake (cents, optional)<input name="max_event_stake_cents" inputmode="numeric"><small>Blank means no owner cap across platforms.</small></label>
<label class="wide">Reasoning<textarea name="reasoning" rows="3"></textarea></label>
<div class="wide"><button class="primary">Log shadow prediction (advisory)</button><br><small>Refused if the platform Rule Sheet is missing or stale — <a href="/to-add">update Rule Sheets</a>.</small></div>
</form></details>
<details><summary>Resolve an event (paper)</summary>
<form method="post" action="/predictions/resolve" class="grid-form">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Event ID<input name="event_id" required></label>
<label>Platform<input name="platform" required></label>
<label>Winning outcome<input name="winning_outcome" required></label>
<label>Official value (optional)<input name="official_value"></label>
<div class="wide"><button class="primary">Record shadow resolution</button></div>
</form></details>

<h2>Student Calibration &amp; Scorecards</h2>
{% macro cal(c, title) %}
<article class="card">
<h4>{{ title }}</h4>
<div class="kv">
<div><span>Independent events</span><strong>{{ c.n_independent_events }} of 30 needed</strong></div>
<div><span>Predictions</span><strong>{{ c.n_predictions }}</strong></div>
<div><span>Brier score</span><strong>{% if c.brier_score is not none %}{{ '%.4f'|format(c.brier_score) }}{% else %}<span class="na">unavailable</span>{% endif %}</strong></div>
</div>
{% if c.per_platform %}<table class="plat"><thead><tr><th>Platform</th><th>Predictions</th><th>Paper P&amp;L after fees</th></tr></thead><tbody>
{% for p, v in c.per_platform|dictsort %}<tr><td>{{ p }}</td><td>{{ v.n_predictions }}</td><td class="{{ 'pos' if v.paper_pnl_cents > 0 else 'neg' if v.paper_pnl_cents < 0 else '' }}">{{ v.paper_pnl_cents|usd }}</td></tr>{% endfor %}
</tbody></table>{% else %}<p class="na"><small>No resolved platform results yet.</small></p>{% endif %}
<p class="verdict">Verdict: {{ c.verdict }}</p>
</article>
{% endmacro %}
<p><small>Brier score: lower is better (0 is perfect, 0.25 is a coin flip). Verdicts need 30 independent resolved events.</small></p>
<div class="cards">
{% if overall %}{{ cal(overall, 'All students') }}{% endif %}
{% for c in calibration %}{{ cal(c, c.student) }}{% endfor %}
</div>
{% if not calibration %}<div class="empty">No student scorecards match this selection. Log a shadow prediction to start a student's record.</div>{% endif %}
</main></html>"""
