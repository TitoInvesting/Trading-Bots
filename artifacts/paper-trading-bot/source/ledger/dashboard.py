
def _in_bet_window(when_str, target_date):
    try:
        import datetime as _dt, re as _re
        from zoneinfo import ZoneInfo as _ZI
        m = _re.search(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})", str(when_str or ""))
        if not m or not target_date:
            return False
        sh, sm, eh, em = map(int, m.groups())
        bet_day = _dt.date.fromisoformat(str(target_date)[:10]) - _dt.timedelta(days=1)
        tz = _ZI("America/Los_Angeles")
        start = _dt.datetime(bet_day.year, bet_day.month, bet_day.day, sh, sm, tzinfo=tz)
        end = _dt.datetime(bet_day.year, bet_day.month, bet_day.day, eh, em, tzinfo=tz)
        now = _dt.datetime.now(tz)
        return start <= now <= end
    except Exception:
        return False


def _bet_window_state(when_str, target_date):
    try:
        import datetime as _dt, re as _re
        from zoneinfo import ZoneInfo as _ZI
        m = _re.search(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})", str(when_str or ""))
        if not m or not target_date:
            return "before"
        sh, sm, eh, em = map(int, m.groups())
        bet_day = _dt.date.fromisoformat(str(target_date)[:10]) - _dt.timedelta(days=1)
        tz = _ZI("America/Los_Angeles")
        start = _dt.datetime(bet_day.year, bet_day.month, bet_day.day, sh, sm, tzinfo=tz)
        end = _dt.datetime(bet_day.year, bet_day.month, bet_day.day, eh, em, tzinfo=tz)
        if end < start:
            end += _dt.timedelta(days=1)
        now = _dt.datetime.now(tz)
        if now < start:
            return "before"
        if now <= end:
            return "open"
        return "after"
    except Exception:
        return "before"

"""Dashboard (2026-11-16): a small Flask app. It READS the ledger and writes only Tito's instructions:
pause / resume (system or account) and research-note verdicts. There is no button for live go-ahead on purpose.

Security (minimum, not final): one login token from the DASH_TOKEN environment variable, signed session cookie
(DASH_SECRET), CSRF token on every POST. Two-step login is still to do (open_items). Keep it on a private network
(Tailscale) or behind HTTPS; never expose the plain port.
"""
import hmac
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json
import os
import secrets

from markupsafe import escape
from flask import Flask, abort, current_app, jsonify, redirect, render_template_string, request, session, url_for

import backup_ledger as bk
import expansion
import money_made
import totp
import time
import your_share
import spend
import circuit_breaker as cb
import improvement_notes as imp
import knowledge as kn
import ledger_chain as lc
import runner as rn
import scorecards as sc
import predictions
import pred_venues
import weather_research
import ninjatrader_bridge
import to_add
from to_add_view import TEMPLATE as TO_ADD
from predictions_view import TEMPLATE as PREDICTIONS

EXPORT = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Copy for AI</title><body style="font:15px system-ui;max-width:900px;margin:0 auto;padding:20px 12px;background:#0E1116;color:#E8ECF1">
<h2>{{ 'To-Add item' if item_export else 'Note' }} #{{ nid }} ready to copy</h2><p>Paste this into an AI chat. {{ 'Copying does not change checklist status.' if item_export else 'It marks the note as sent.' }}</p>
<textarea id="t" rows="24" style="width:100%;background:#171C24;color:#E8ECF1;border:1px solid #3A4553;border-radius:10px" readonly>{{ text }}</textarea>
<p><button id="copy" style="min-height:44px;padding:0 14px;border-radius:10px;border:1px solid #3A4553;background:#1E2530;color:#E8ECF1;font-weight:600">Copy</button> <a href="{{ back if back in ('/', '/to-add', '/improvements') else '/' }}" style="display:inline-flex;align-items:center;min-height:44px;color:#6CB4FF">Back</a></p>
<p id="copy-status" role="status"></p><script>
document.getElementById('copy').addEventListener('click',async()=>{const t=document.getElementById('t');
try{await navigator.clipboard.writeText(t.value);document.getElementById('copy-status').textContent='Copied';}
catch(e){t.focus();t.select();document.getElementById('copy-status').textContent='Select and copy the text above manually.';}});
</script></body></html>"""

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Trading bots</title>
<style>
:root{--bg:#0E1116;--card:#171C24;--line:#2A323E;--field:#3A4553;--btn:#1E2530;--text:#E8ECF1;--mut:#A9B4C3;--blue:#6CB4FF;--amber:#FFB454;--red:#FF7A6B;--green:#5ED3A0}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 Inter,system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}
.banner{background:var(--blue);color:#06223F;padding:10px 16px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:13px}
.banner b{letter-spacing:.05em;font-size:14px}
h1{margin:12px 0 4px;font-size:22px}
h2{margin:28px 0 10px;padding-top:16px;border-top:1px solid var(--line);font-size:13px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--mut)}
h3{margin:22px 0 8px;font-size:15px}
small{color:var(--mut);font-weight:400;text-transform:none;letter-spacing:0}
a{color:var(--blue)}
.tbl{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}
table{border-collapse:collapse;width:100%;min-width:560px}
td,th{border-bottom:1px solid var(--line);padding:10px 12px;text-align:left;vertical-align:top}
th{color:var(--mut);font-size:13px;font-weight:600}
tr:last-child td{border-bottom:none}
.fit table{min-width:0;font-size:12.5px}.fit td,.fit th{padding:8px 4px}.fit td:first-child,.fit th:first-child{padding-left:10px}.fit td:last-child,.fit th:last-child{padding-right:10px}
.bad{color:var(--red);font-weight:600}.ok{color:var(--green);font-weight:600}
button{min-height:44px;padding:0 14px;margin:2px 6px 2px 0;border-radius:10px;border:1px solid var(--field);background:var(--btn);color:var(--text);font:inherit;font-weight:600;cursor:pointer}
button:hover{border-color:var(--blue)}
button.stop{background:var(--red);border-color:var(--red);color:#2A0A06}
input,select,textarea{min-height:44px;border-radius:10px;border:1px solid var(--field);background:var(--bg);color:var(--text);font:inherit;padding:8px 12px;max-width:100%}
textarea{width:100%}
details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:10px 0}
summary{min-height:32px;cursor:pointer;font-weight:600}
p{margin:8px 0}
li{margin:4px 0}
:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.nav{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}.nav a{padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);text-decoration:none;font-size:14px}.nav a.here{background:var(--blue);color:#06223F;border-color:var(--blue);font-weight:600}.nav form{display:flex;gap:6px;width:100%}.nav select{flex:1}
</style>
<main>
{% if live_names %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money can move on: {{ live_names|join(", ") }}</span></div>{% else %}<div class="banner"><b>PAPER MODE</b><span>No real money is moving</span></div>{% endif %}
{% if spend_st.state in ('over','past stop date','warning') %}<div class="banner" style="background:{{ 'var(--red)' if spend_st.state != 'warning' else 'var(--amber)' }};color:#1A0A06;margin-top:8px"><b>SPENDING: {{ spend_st.state|upper }}</b><span>{{ spend_st.message }}</span></div>{% endif %}
{% if no_2fa %}<div class="banner" style="background:var(--red);color:#1A0A06;margin-top:8px"><b>NO TWO-STEP LOGIN</b><span>A live account exists. Set DASH_TOTP_SECRET (python3 service.py totp-new).</span></div>{% endif %}
{{ nav|safe }}
<h1>Trading bots</h1>
<p>System: <span class="{{ 'bad' if paused else 'ok' }}">{{ 'PAUSED' if paused else 'RUNNING' }}</span>
 | Heartbeat: <span class="{{ 'ok' if hb_ok else 'bad' }}">{{ 'ok' if hb_ok else 'STALE or missing' }}</span>
 {% if hb_age is not none %}({{ hb_age|int }}s ago){% endif %}</p>
<form method="post" action="/control"><input type="hidden" name="csrf" value="{{ csrf }}">
 <input type="hidden" name="scope" value="system">
 <button class="stop" name="action" value="pause">Pause everything</button><button name="action" value="resume">Resume</button></form>
<details style="margin:16px 0;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--card);overflow-wrap:anywhere">
<summary style="cursor:pointer;font-weight:600">Operating rules (how we do not lose)</summary>
<ol style="padding-left:22px;line-height:1.6">
<li><b>Prove it on paper first.</b> Require 30+ trades, the t-stat bar, placebo, holdout, and all-rules prop simulation. Kill failing ideas for $0.</li>
<li><b>After-cost math only.</b> Results must survive pessimistic fees, spreads, and slippage. Trade slower.</li>
<li><b>Survive first.</b> Hard limits stay in code. Keep size small, never widen stops or average down, and log overrides.</li>
<li><b>Never guess market rules.</b> Use an owner-checked rule sheet, re-checked every 30 days, or stay flat.</li>
<li><b>Respect the spending cap &amp; stop date.</b> Judge by payouts minus ALL costs. Keep long-term savings separate.</li>
</ol></details>
<h2>Money made <small>(trading results after fees; paper and live are never added together)</small></h2>
<div class="tbl fit"><table><tr><th></th><th>Today</th><th>Last 7 days</th><th>This month</th><th>All time</th></tr>
{% for kind, mm in money %}<tr><td>{{ kind }}</td>{% for p in periods %}<td class="{{ 'ok' if mm.totals[p] > 0 else ('bad' if mm.totals[p] < 0 else '') }}">{{ mm.totals[p]|usd }}</td>{% endfor %}</tr>{% endfor %}</table></div>
<p><small>Tap an account name for its page: money made by instrument, best and worst.</small></p>
<h2>Accounts</h2><div class="tbl"><table><tr><th>Name</th><th>Mode</th><th>Balance</th><th>Open P&amp;L</th><th>Positions</th><th>State</th><th></th></tr>
{% for a in accounts %}<tr><td><a href="/account/{{ a.id }}">{{ a.name }}</a></td><td>{{ a.mode }}</td><td>${{ '%.2f'|format(a.balance/100) }}</td>
<td>{{ '%.2f'|format(a.open_pnl/100) if a.open_pnl is not none else '-' }}</td><td>{{ a.positions }}</td>
<td class="{{ 'bad' if a.paused else 'ok' }}">{{ 'paused' if a.paused else 'active' }}</td>
<td><form method="post" action="/control"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="scope" value="{{ a.id }}">
<button name="action" value="pause">Pause</button><button name="action" value="resume">Resume</button></form></td></tr>{% endfor %}</table></div>
<h2>Controls</h2>
{% if msg %}<p><b>{{ msg }}</b></p>{% endif %}
<h3>Backups</h3>
<p>{% if last_backup %}Last copy: {{ last_backup.made }} ({{ last_backup.files }} files, chain head {{ last_backup.chain_head[:12] }}).
{% else %}No copy saved yet.{% endif %}
<br><small>Copies stay on this machine in <code>{{ backup_dir }}</code>. Copy that folder somewhere else too. Secrets are never saved.
Restoring is deliberately not a button: it unpacks into a new folder (see RESTORE.txt inside the copy).</small></p>
<form method="post" action="/backup"><input type="hidden" name="csrf" value="{{ csrf }}"><button>Save a copy now</button></form>
<h3>Spending</h3>
{% if spend_st.plan %}<p><b class="{{ 'ok' if spend_st.state == 'ok' else 'bad' }}">{{ spend_st.state|upper }}</b>: spent ${{ '%.2f'|format(spend_st.spent_cents/100) }} of ${{ '%.2f'|format(spend_st.plan.total_budget_cents/100) }}
(left ${{ '%.2f'|format(spend_st.left_cents/100) }}). Hard stop date {{ spend_st.plan.hard_stop_date }} ({{ spend_st.days_to_stop }} days).<br>
Payouts ${{ '%.2f'|format(spend_st.payouts_cents/100) }}. Payouts minus all costs: ${{ '%.2f'|format(spend_st.net_cents/100) }}.</p>
{% if spend_st.by_category %}<ul>{% for c, v in spend_st.by_category.items() %}<li>{{ c }}: ${{ '%.2f'|format(v/100) }}</li>{% endfor %}</ul>{% endif %}
{% else %}<p class="bad">No spending plan set yet.</p>{% endif %}
<details><summary>Set budget and stop date</summary>
<form method="post" action="/spend/plan"><input type="hidden" name="csrf" value="{{ csrf }}">
<p>Total budget (dollars) <input name="budget" inputmode="decimal" required size="10"></p>
<p>Hard stop date <input name="stop" type="date" required></p>
<button>Save plan</button><br><small>Evaluation fees recorded in the ledger count automatically. Log everything else below.</small></form></details>
<details><summary>Log a cost</summary>
<form method="post" action="/spend/cost"><input type="hidden" name="csrf" value="{{ csrf }}">
<p>Amount (dollars) <input name="amount" inputmode="decimal" required size="10"></p>
<p>What for <input name="what" required placeholder="For example: Replit, November"></p>
<p>Type <select name="category">{% for c in spend_cats %}<option>{{ c }}</option>{% endfor %}</select></p>
<button>Save cost</button></form></details>
<h3>Add another prop account?</h3>
<p><small>Checks the safety gates only. It never adds an account, and a pass is not proof of an edge: the firm's rules and your judgment still decide.</small></p>
<form method="post" action="/expansion"><input type="hidden" name="csrf" value="{{ csrf }}">
Firm: <input name="firm" value="{{ firm_default }}" size="14"> <button>Check if ready</button></form>
{% if expansion %}<p class="{{ 'ok' if expansion.ready else 'bad' }}"><b>{{ expansion.firm }}: {{ 'READY to add one more account' if expansion.ready else 'NOT YET' }}</b></p>
<ul>{% for t in expansion.blockers %}<li class="bad">Blocked: {{ t }}</li>{% endfor %}{% for t in expansion.passed %}<li class="ok">OK: {{ t }}</li>{% endfor %}</ul>{% endif %}
<h3>Improvement notes <small>({{ open_notes|length }} open) <a href="/improvements">see all</a></small></h3>
<p><small>Copy for AI gives text to paste into an AI chat. Nothing here changes trading.</small></p>
{% if open_notes %}<div class="tbl"><table><tr><th>#</th><th>When</th><th>From</th><th>Area</th><th>Severity</th><th>Title</th><th></th></tr>
{% for n in open_notes %}<tr><td>{{ n.id }}</td><td>{{ n.ts }}</td><td>{{ n.source }}</td><td>{{ n.area }}</td>
<td class="{{ 'bad' if n.severity=='urgent' else '' }}">{{ n.severity }}</td><td>{{ n.title }}</td>
<td><form method="post" action="/improve/{{ n.id }}/export" style="display:inline"><input type="hidden" name="csrf" value="{{ csrf }}"><button>Copy for AI</button></form>
<form method="post" action="/improve/{{ n.id }}/status" style="display:inline"><input type="hidden" name="csrf" value="{{ csrf }}">
<button name="status" value="done">Done</button><button name="status" value="dismissed">Dismiss</button></form></td></tr>{% endfor %}</table></div>
{% else %}<p>None open.</p>{% endif %}
<details><summary>Write a note</summary>
<form method="post" action="/improve/new"><input type="hidden" name="csrf" value="{{ csrf }}">
<p>Area <select name="area">{% for a in areas %}<option>{{ a }}</option>{% endfor %}</select>
Severity <select name="severity">{% for s in severities %}<option>{{ s }}</option>{% endfor %}</select></p>
<p><input name="title" placeholder="Title" style="width:100%" required></p>
<p><textarea name="what_happened" placeholder="What happened or what you noticed" rows="3" style="width:100%" required></textarea></p>
<p><textarea name="suggested_change" placeholder="What you think should change (optional)" rows="2" style="width:100%"></textarea></p>
<button>Save note</button></form></details>
<h2>Scorecards <small>(per strategy, per market; paper results)</small></h2>
<p><a href="/scorecards">Open the full scorecards</a></p>
{% for line in scores %}<p>{{ line }}</p>{% endfor %}
<h2>Alerts</h2>{% if alerts %}<div class="tbl"><table>{% for x in alerts %}<tr><td>{{ x.ts|la12 }}</td><td class="{{ 'bad' if x.severity=='urgent' else '' }}">{{ x.severity }}</td><td>{{ x.title }}</td><td>{{ x.detail or '' }}</td></tr>{% endfor %}</table></div>{% else %}<p>None.</p>{% endif %}
<h2>Recent orders <small><a href="/decisions">see all decisions</a></small></h2><div class="tbl"><table><tr><th>Time</th><th>Bot</th><th>Order</th><th>Decision</th><th>Why</th></tr>
{% for o in orders %}<tr><td>{{ o.ts }}</td><td>{{ o.proposed_by }}</td><td>{{ o.side }} {{ o.quantity|int }} {{ o.instrument }}</td>
<td class="{{ 'ok' if o.decision=='approved' else 'bad' }}">{{ o.decision }}</td><td>{{ o.why }}</td></tr>{% endfor %}</table></div>
<h2>Research notes <small>(your verdict decides whether the bots may see a note; "rejected" hides it)</small></h2>
<div class="tbl"><table><tr><th>Note</th><th>Status</th><th>Seen by bots</th><th></th></tr>
{% for n in notes %}<tr><td>{{ n.title }}<br><small>{{ n.id }}</small></td><td>{{ n.status }}</td><td>{{ n.uses }}x</td>
<td><form method="post" action="/notes/{{ n.id }}"><input type="hidden" name="csrf" value="{{ csrf }}">
{% for s in ['untested','supported','rejected'] %}<button name="status" value="{{ s }}">{{ s }}</button>{% endfor %}</form></td></tr>{% endfor %}</table></div>
</main>
"""
LOGIN = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Login</title><body style="margin:0;background:#0E1116;color:#E8ECF1"><form method="post" style="max-width:320px;margin:80px auto;padding:0 16px;font:16px system-ui">
<h2>Trading bots</h2><input type="password" name="token" placeholder="access token" style="width:100%;min-height:44px;padding:8px 12px;border-radius:10px;border:1px solid #3A4553;background:#0E1116;color:#E8ECF1" autofocus>
{% if need_code %}<input name="code" placeholder="6-digit code from your app" inputmode="numeric" autocomplete="one-time-code" style="margin-top:8px;width:100%;min-height:44px;padding:8px 12px;border-radius:10px;border:1px solid #3A4553;background:#0E1116;color:#E8ECF1">{% endif %}
<button style="margin-top:8px;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid #3A4553;background:#1E2530;color:#E8ECF1;font-weight:600">Log in</button>{% if locked %}<p style="color:#FF7A6B">Too many wrong tries. Wait a minute.</p>{% elif bad %}<p style="color:#FF7A6B">{{ "Wrong token or code." if need_code else "Wrong token." }}</p>{% endif %}</form>"""


_STYLE = re.search(r"<style>.*?</style>", PAGE, re.S).group(0)
ACCOUNT = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{ acct.name }}</title>""" + _STYLE + """
<body><main>
{% if acct.mode == 'live' %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money: {{ acct.name }}</span></div>{% else %}<div class="banner"><b>{{ 'PRACTICE' if acct.mode == 'prop_sim' else 'PAPER' }}</b><span>No real money is moving on this account</span></div>{% endif %}
{{ nav|safe }}
<h1>{{ acct.name }} <small>({{ acct.mode }})</small></h1>
<p>Balance ${{ '%.2f'|format(acct.balance/100) }}{% if acct.open_pnl is not none %} | Open P&amp;L {{ acct.open_pnl|usd }}{% endif %} | {{ acct.positions }}</p>
<h2>Money made <small>(trading results after fees; not deposits, payouts or evaluation fees)</small></h2>
<div class="tbl fit"><table><tr><th>Today</th><th>Last 7 days</th><th>This month</th><th>All time</th></tr>
<tr>{% for p in periods %}<td class="{{ 'ok' if mm.totals[p] > 0 else ('bad' if mm.totals[p] < 0 else '') }}">{{ mm.totals[p]|usd }}</td>{% endfor %}</tr></table></div>
<h2>By instrument</h2>
{% if mm.by_instrument %}<div class="tbl fit"><table><tr><th>Instrument</th><th>Today</th><th>7 days</th><th>Month</th><th>All time</th></tr>
{% for r in mm.by_instrument %}<tr><td>{{ r.instrument }}{% if r.instrument == mm.best %} <small class="ok">best</small>{% elif r.instrument == mm.worst %} <small class="bad">worst</small>{% endif %}{% if r.trades %}<br><small>{{ r.trades }} trades, {{ (100*r.wins/r.trades)|round|int }}% won</small>{% endif %}</td>
{% for p in periods %}<td class="{{ 'ok' if r[p] > 0 else ('bad' if r[p] < 0 else '') }}">{{ r[p]|usd }}</td>{% endfor %}
</tr>{% endfor %}</table></div>
<p><small>Best and worst are by all-time result and only shown when two or more instruments traded. A short history proves nothing: the scorecards say when a result counts.</small></p>
{% else %}<p>No closed trades yet.</p>{% endif %}
</main></body></html>"""


DECISIONS = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Decisions</title>""" + _STYLE + """
<body><main>
{% if live_names %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money can move on: {{ live_names|join(", ") }}</span></div>{% else %}<div class="banner"><b>PAPER MODE</b><span>No real money is moving</span></div>{% endif %}
{{ nav|safe }}
<h1>Decisions</h1>
<p>Why each order was approved or refused, and why the bots chose not to trade. Times are Los Angeles time. Read only.</p>
<form method="get" action="/decisions"><select name="account"><option value="">All accounts</option>
{% for a in accounts %}<option value="{{ a.id }}" {{ 'selected' if a.id == sel_account }}>{{ a.name }} ({{ a.mode }})</option>{% endfor %}</select>
<select name="decision">{% for v, label in (('', 'Approved and refused'), ('approved', 'Approved only'), ('refused', 'Refused only')) %}<option value="{{ v }}" {{ 'selected' if v == sel_decision }}>{{ label }}</option>{% endfor %}</select>
<button>Show</button></form>
<h2>Orders <small>(newest first, up to {{ limit }})</small></h2>
{% if orders %}<div class="tbl fit"><table><tr><th>Time</th><th>Order</th><th>Decision and why</th></tr>
{% for o in orders %}<tr><td>{{ o.ts|la }}</td><td>{{ o.side }} {{ '%g'|format(o.quantity) }} {{ o.instrument }}<br><small>{{ o.account }} / {{ o.bot }}{% if o.risk_cents is not none %}<br>risk ${{ '%.2f'|format(o.risk_cents/100) }}{% endif %}</small></td>
<td><b class="{{ 'ok' if o.decision == 'approved' else 'bad' }}">{{ o.decision }}</b>{% if o.refused_for %}<br><b>Refused: {{ o.refused_for }}</b>{% if o.why %}<br><small>Bot said: {{ o.why }}</small>{% endif %}{% elif o.why %}<br><small>{{ o.why }}</small>{% endif %}</td></tr>{% endfor %}</table></div>{% else %}<p>No orders match.</p>{% endif %}
<h2>Chose not to trade <small>(latest {{ skips|length }})</small></h2>
{% if skips %}<div class="tbl fit"><table><tr><th>Time</th><th>Why</th></tr>
{% for e in skips %}<tr><td>{{ e.ts|la }}</td><td>{{ e.why }}<br><small>{{ e.account }} / {{ e.actor }}</small></td></tr>{% endfor %}</table></div>{% else %}<p>None recorded.</p>{% endif %}
</main></body></html>"""


SCORECARDS = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Scorecards</title>""" + _STYLE + """
<body><main>
{% if live_names %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money can move on: {{ live_names|join(", ") }}</span></div>{% else %}<div class="banner"><b>PAPER MODE</b><span>No real money is moving</span></div>{% endif %}
{{ nav|safe }}
<h1>Scorecards</h1>
<p>One card per bot and market. A result only counts when there are at least {{ min_trades }} closed trades and the t-statistic beats the bar, which rises with every variant tested. Passing is not a go-live decision. Read only.</p>
{% for r in rows %}<div class="card"><h2>{{ r.strategy }} <small>({{ r.market }})</small></h2>
<p><b class="{{ 'ok' if r.counts_as_proven else 'bad' }}">{{ 'Counts as proven' if r.counts_as_proven else 'Not proven' }}</b><br><small>{{ r.verdict }}</small></p>
<div class="tbl fit"><table>
<tr><td>Closed trades</td><td>{{ r.n_trades }} of {{ min_trades }} needed</td></tr>
{% if r.n_trades %}
<tr><td>Total result</td><td>{{ r.total_cents|usd }}</td></tr>
<tr><td>Win rate</td><td>{{ '%.0f'|format(r.win_rate*100) }}%</td></tr>
<tr><td>Average win / loss</td><td>{{ r.avg_win_cents|usd }} / {{ r.avg_loss_cents|usd }}</td></tr>
<tr><td>Expectancy per trade</td><td>{{ r.expectancy_cents|usd }}</td></tr>
<tr><td>Biggest drawdown</td><td>${{ '%.2f'|format(r.max_drawdown_cents/100) }}</td></tr>
<tr><td>t-statistic</td><td>{{ 'n/a' if r.t_stat is none else '%.2f'|format(r.t_stat) }} (needs {{ '%.2f'|format(r.required_t) }})</td></tr>
<tr><td>Variants tested</td><td>{{ r.variants_tested }}</td></tr>
{% if r.risk_of_ruin is not none %}<tr><td>Chance of hitting the drawdown limit in 100 trades</td><td>{{ '%.0f'|format(r.risk_of_ruin*100) }}% (resampled)</td></tr>{% endif %}
{% endif %}</table></div></div>{% else %}<p>No closed trades yet, so there is nothing to score.</p>{% endfor %}
</main></body></html>"""


IMPROVEMENTS = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Improvements</title>""" + _STYLE + """
<body><main>
{% if live_names %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money can move on: {{ live_names|join(", ") }}</span></div>{% else %}<div class="banner"><b>PAPER MODE</b><span>No real money is moving</span></div>{% endif %}
{{ nav|safe }}
<h1>Improvements</h1>
{% if msg %}<p><b>{{ msg }}</b></p>{% endif %}
<p>Notes from you and the system about what to fix or change. "Copy for AI" gives text to paste into an AI chat. Nothing here changes trading.</p>
<form method="get" action="/improvements"><select name="status">{% for v, label in statuses %}<option value="{{ v }}" {{ 'selected' if v == sel_status }}>{{ label }}</option>{% endfor %}</select>
<select name="area"><option value="">All areas</option>{% for a in areas %}<option {{ 'selected' if a == sel_area }}>{{ a }}</option>{% endfor %}</select>
<button>Show</button></form>
{% for sev, items in groups %}{% if items %}<h2>{{ sev }} <small>({{ items|length }})</small></h2>
{% for n in items %}<div class="card"><p><b>#{{ n.id }} {{ n.title }}</b><br><small>{{ n.ts|la }} / from {{ n.source }} / {{ n.area }} / {{ 'Sent to AI' if n.status == 'sent_to_claude' else n.status }}</small></p>
<form method="post" action="/improve/{{ n.id }}/export" style="display:inline"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="next" value="/improvements"><button>Copy for AI</button></form>
{% if n.status in ('open', 'sent_to_claude') %}<form method="post" action="/improve/{{ n.id }}/status" style="display:inline"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="next" value="/improvements">
<button name="status" value="done">Done</button><button name="status" value="dismissed">Dismiss</button></form>{% endif %}</div>{% endfor %}{% endif %}{% endfor %}
{% if total == 0 %}<p>No notes match.</p>{% endif %}
<details><summary>Write a note</summary>
<form method="post" action="/improve/new"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="next" value="/improvements">
<p>Area <select name="area">{% for a in areas %}<option>{{ a }}</option>{% endfor %}</select>
Severity <select name="severity">{% for s in severities %}<option>{{ s }}</option>{% endfor %}</select></p>
<p><input name="title" placeholder="Title" style="width:100%" required></p>
<p><textarea name="what_happened" placeholder="What happened or what you noticed" rows="3" style="width:100%" required></textarea></p>
<p><textarea name="suggested_change" placeholder="What you think should change (optional)" rows="2" style="width:100%"></textarea></p>
<button>Save note</button></form></details>
</main></body></html>"""


SHARE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Your share</title>""" + _STYLE + """
<body><main>
{% if live_names %}<div class="banner" style="background:var(--amber);color:#2B1A00"><b>LIVE</b><span>Real money can move on: {{ live_names|join(", ") }}</span></div>{% else %}<div class="banner"><b>PAPER MODE</b><span>No real money is moving</span></div>{% endif %}
{{ nav|safe }}
<h1>Your share</h1>
<p>Prop-firm accounts only. "Paid to you" and "Evaluation fees" are what the ledger recorded. "Estimated share" is trading results times the split below. The split is an assumption, not a verified firm number, and practice accounts pay nothing real.</p>
<form method="get" action="/share"><p>Profit split to you <input name="split" value="{{ '%g'|format(sh.split_pct) }}" size="4" inputmode="decimal">% <button>Update</button></p></form>
{% if sh.rows %}<div class="tbl fit"><table><tr><th>Account</th><th>Paid to you</th><th>Eval fees</th><th>Net</th></tr>
{% for r in sh.rows %}<tr><td><a href="/account/{{ r.id }}">{{ r.name }}</a><br><small>{{ r.mode }}</small></td><td>{{ r.paid|usd }}</td><td>${{ '%.2f'|format(r.fees/100) }}</td><td class="{{ 'ok' if r.net > 0 else ('bad' if r.net < 0 else '') }}">{{ r.net|usd }}</td></tr>{% endfor %}
<tr><td><b>Total</b></td><td>{{ sh.total.paid|usd }}</td><td>${{ '%.2f'|format(sh.total.fees/100) }}</td><td class="{{ 'ok' if sh.total.net > 0 else ('bad' if sh.total.net < 0 else '') }}"><b>{{ sh.total.net|usd }}</b></td></tr></table></div>
<h2>Estimated share <small>(not money yet)</small></h2>
<div class="tbl fit"><table><tr><th>Account</th><th>Trading result</th><th>Your share at {{ '%g'|format(sh.split_pct) }}%</th></tr>
{% for r in sh.rows %}<tr><td>{{ r.name }}</td><td>{{ r.trading|usd }}</td><td>{{ r.estimate|usd }}</td></tr>{% endfor %}</table></div>
<p><small>Losses give an estimate of $0, not a negative. A short history proves nothing: see Scorecards.</small></p>
{% else %}<p>No prop-firm accounts yet.</p>{% endif %}
</main></body></html>"""


def _to_la(ts):
    """'2026-11-20T18:00:00Z' -> 'Nov 20 10:00' in Los Angeles time; anything unparseable is shown as is."""
    try:
        d = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
        return d.strftime("%b %d %H:%M")
    except (TypeError, ValueError):
        return str(ts)

def _to_la_12h(ts):
    """'2026-12-09T07:59:00Z' -> 'Dec 08, 11:59 PM PST' in 12-hr PST/PDT format."""
    if not ts:
        return "n/a"
    try:
        s = str(ts).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        d = datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        la = d.astimezone(ZoneInfo("America/Los_Angeles"))
        t = la.strftime("%I:%M %p").lstrip("0")
        return f"{la.strftime('%b %d')}, {t} {la.strftime('%Z')}"
    except (TypeError, ValueError):
        return str(ts)


def _when_to_bet_pst(window_pt, target_date=None):
    raw = (window_pt or "").strip()
    if not raw:
        return "n/a"
    tz = ZoneInfo("America/Los_Angeles")
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", raw)
    if not m:
        return f"{target_date} · {raw} PST" if target_date else f"{raw} PST"
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    try:
        base = datetime.strptime(str(target_date), "%Y-%m-%d").date() if target_date else datetime.now(tz).date()
        bet_date = base - timedelta(days=1) if (target_date and h1 >= 12) else base
        dt1 = datetime(bet_date.year, bet_date.month, bet_date.day, h1, m1, tzinfo=tz)
        dt2 = datetime(bet_date.year, bet_date.month, bet_date.day, h2, m2, tzinfo=tz)
        t1 = dt1.strftime("%I:%M %p").lstrip("0")
        t2 = dt2.strftime("%I:%M %p").lstrip("0")
        return f"{dt1.strftime('%b %d')}, {t1} – {t2} {dt1.strftime('%Z')}"
    except ValueError:
        return f"{target_date} · {raw} PST" if target_date else f"{raw} PST"


def _previous_day_weather_summaries(conn, all_rows):
    """Return latest weather_research card per (station_id, metric) from the previous day (PT)."""
    tz = ZoneInfo("America/Los_Angeles")
    yesterday_str = (datetime.now(tz).date() - timedelta(days=1)).isoformat()
    status_by_event = {(r.get("event_id"), r.get("platform")): r.get("status", "Pending") for r in all_rows}
    rows = conn.execute(
        "SELECT id, ts, detail FROM log_events WHERE actor = 'weather_research' AND kind = 'signal' ORDER BY id DESC"
    ).fetchall()
    by_target = {}
    by_scanned = {}
    for row_id, ts, detail in rows:
        if not detail:
            continue
        try:
            rec = json.loads(detail)
        except json.JSONDecodeError:
            continue
        if rec.get("record_type") != "weather_research":
            continue
        key = (rec.get("station_id"), rec.get("metric"))
        enriched = dict(
            rec,
            id=row_id,
            scanned_ts=ts,
            status=status_by_event.get((rec.get("event_id"), rec.get("platform")), "Pending"),
        )
        if rec.get("target_date") == yesterday_str and key not in by_target:
            by_target[key] = enriched
        try:
            s = str(ts).strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            scanned_pt = datetime.fromisoformat(s).astimezone(tz).date().isoformat()
            if scanned_pt == yesterday_str and key not in by_scanned:
                by_scanned[key] = enriched
        except (TypeError, ValueError):
            pass
    return list(by_target.values()) if by_target else list(by_scanned.values())


def _last_backup(folder):
    path = os.path.join(folder, "manifest.jsonl")
    try:
        with open(path) as f:
            lines = [x for x in f.read().splitlines() if x.strip()]
        rec = json.loads(lines[-1])
        return dict(made=rec.get("made", "?"), files=rec.get("files", "?"), chain_head=rec.get("chain_head", ""))
    except Exception:
        return None


_PAGES = (("/", "Home"), ("/decisions", "Decisions"), ("/scorecards", "Scorecards"), ("/predictions", "Predictions"), ("/improvements", "Improvements"), ("/to-add", "To-Add"), ("/share", "Your share"))


def _nav_html(path, accounts):
    """Menu row for every page: the four pages, then an account switcher. Built here with escaping, shown with |safe."""
    links = "".join(f'<a href="{u}"{" class=\"here\"" if path == u else ""}>{label}</a>' for u, label in _PAGES)
    opts = "".join(f'<option value="{int(i)}"{" selected" if path == f"/account/{int(i)}" else ""}>{escape(n)} ({escape(m)})</option>'
                   for i, n, m in accounts)
    form = (f'<form method="get" action="/switch"><select name="account" aria-label="Account">{opts}</select>'
            f'<button>Open account</button></form>') if accounts else ""
    return f'<nav class="nav">{links}{form}</nav>'


def _back():
    """Only explicitly allowed local pages, never an arbitrary link supplied by a form."""
    return request.form.get("next") if request.form.get("next") in ("/", "/to-add", "/improvements") else "/"


def _after_write():
    """Optional commit notification; native SQL needs no snapshot synchronization."""
    sync_fn = current_app.config.get("WRITE_SYNC_FN")
    if sync_fn is not None:
        sync_fn()
    if request.path.startswith("/predictions/"):
        session["msg"] = "Shadow prediction record saved. No bet was placed."


def create_app(db_path, notes_dir, heartbeat_path, token=None, secret=None, backup_dir=None, code_dir=None, totp_secret=None,
               poly_fetcher=None, nt_bridge_token=None, sync_fn=None, weather_runner=None):
    token = token or os.environ.get("DASH_TOKEN")
    secret = secret or os.environ.get("DASH_SECRET")
    if not token or not secret:
        raise RuntimeError("set DASH_TOKEN and DASH_SECRET (keep them in the host's secrets, never in code)")
    backup_dir = backup_dir or os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    code_dir = code_dir or os.path.dirname(os.path.abspath(__file__))
    app = Flask(__name__)
    app.secret_key = secret
    app.config["WRITE_SYNC_FN"] = sync_fn
    nt_bridge_token = nt_bridge_token if nt_bridge_token is not None else os.environ.get("NT_BRIDGE_TOKEN")
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                      SESSION_COOKIE_SECURE=(os.environ.get("DASH_SECURE_COOKIE") == "1"))
    app.jinja_env.filters["la"] = _to_la
    app.jinja_env.filters["la12"] = _to_la_12h
    app.jinja_env.filters["when_pst"] = _when_to_bet_pst
    app.jinja_env.filters['in_bet_window'] = _in_bet_window
    app.jinja_env.filters['bet_window_state'] = _bet_window_state
    app.jinja_env.filters["usd"] = lambda c: ("-" if c < 0 else "+" if c > 0 else "") + "$" + format(abs(c) / 100, ",.2f")

    def db():
        return lc.open_db(db_path)

    def logged_in():
        return session.get("ok") is True

    def guard():
        if not logged_in():
            abort(401)

    def check_csrf():
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "x")):
            abort(400)

    @app.route("/api/ninjatrader/bar", methods=["POST"])
    def ninjatrader_bar():
        if not nt_bridge_token:
            return jsonify(error="NinjaTrader bridge disabled (set NT_BRIDGE_TOKEN)"), 503
        authorization = request.headers.get("Authorization", "")
        expected = "Bearer " + nt_bridge_token
        if not hmac.compare_digest(authorization.encode("utf-8"), expected.encode("utf-8")):
            return jsonify(error="Invalid NinjaTrader bridge token"), 401
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Expected a JSON object"), 400
        conn = db()
        try:
            result = ninjatrader_bridge.process_bar(conn, payload, notes_dir=notes_dir)
        except PermissionError as exc:
            return jsonify(error=str(exc)), 403
        except LookupError as exc:
            return jsonify(error=str(exc)), 404
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        finally:
            conn.close()
        _after_write()
        return jsonify(result)

    @app.errorhandler(401)
    def _401(_):
        return redirect(url_for("login"))

    totp_secret = totp_secret or os.environ.get("DASH_TOTP_SECRET")
    fails = {"n": 0, "until": 0.0, "last_step": -1}

    @app.route("/login", methods=["GET", "POST"])
    def login():
        need = bool(totp_secret)
        if request.method == "POST":
            if time.time() < fails["until"]:
                return render_template_string(LOGIN, bad=True, need_code=need, locked=True), 429
            ok = hmac.compare_digest(request.form.get("token", ""), token)
            step = None
            if need:
                step = totp.verify(totp_secret, request.form.get("code", ""), last_step=fails["last_step"])
                ok = ok and step is not None
            if ok:
                if step is not None:
                    fails["last_step"] = step
                fails["n"] = 0
                session.clear()
                session.update(ok=True, csrf=secrets.token_hex(16))
                return redirect("/")
            fails["n"] += 1
            if fails["n"] >= 5:
                fails.update(n=0, until=time.time() + 60)
            return render_template_string(LOGIN, bad=True, need_code=need, locked=False), 403
        return render_template_string(LOGIN, bad=False, need_code=need, locked=False)

    @app.route("/")
    def home():
        guard()
        conn = db()
        try:
            hb_ok, hb_age = rn.check_heartbeat(conn, heartbeat_path)
            accounts = []
            for (aid, name, mode) in conn.execute("SELECT id, name, mode FROM accounts ORDER BY id").fetchall():
                bal = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?", (aid,)).fetchone()[0]
                mark = conn.execute("SELECT open_pnl_cents FROM equity_marks WHERE account_id = ? ORDER BY id DESC LIMIT 1", (aid,)).fetchone()
                pos = ", ".join(f"{i} {q:+g}" for i, q in conn.execute(
                    "SELECT instrument, net_quantity FROM open_positions WHERE account_id = ?", (aid,))) or "flat"
                paused = (cb._latest_instruction(conn, aid, ("pause", "resume")) == "pause"
                          or cb._latest_instruction(conn, None, ("pause", "resume")) == "pause")
                accounts.append(dict(id=aid, name=name, mode=mode, balance=bal, open_pnl=mark[0] if mark else None,
                                     positions=pos, paused=paused))
            orders = [dict(ts=r[0], proposed_by=r[1], side=r[2], quantity=r[3], instrument=r[4], decision=r[5],
                           why=", ".join(json.loads(r[6])) if r[6] else (r[7] or ""))
                      for r in conn.execute("SELECT ts, proposed_by, side, quantity, instrument, decision, refusal_reasons, reasoning "
                                            "FROM orders ORDER BY id DESC LIMIT 15")]
            alerts = [dict(ts=r[0], severity=r[1], title=r[2], detail=r[3]) for r in conn.execute(
                "SELECT ts, severity, title, detail FROM alerts ORDER BY id DESC LIMIT 8")]
            notes = []
            for n in kn.load_notes(notes_dir) if os.path.isdir(notes_dir) else []:
                uses = conn.execute("SELECT COUNT(*) FROM note_uses WHERE note_id = ?", (n["id"],)).fetchone()[0]
                notes.append(dict(id=n["id"], title=n["title"], status=kn.current_status(conn, n), uses=uses))
            scores = sc.report_lines(sc.compute(conn))
            open_notes = imp.list_notes(conn, "open")
            last_backup = _last_backup(backup_dir)
            msg = session.pop("msg", None)
            expansion_res = session.pop("expansion", None)
            row = conn.execute("SELECT firm FROM prop_firm_caps_current ORDER BY id DESC LIMIT 1").fetchone()
            firm_default = row[0] if row else "Lucid"
            system_paused = cb._latest_instruction(conn, None, ("pause", "resume")) == "pause"
            spend_st = spend.status(conn)
            money = []
            live_ids = [a["id"] for a in accounts if a["mode"] == "live"]
            practice_ids = [a["id"] for a in accounts if a["mode"] != "live"]
            if live_ids:
                money.append(("Live", money_made.summary(conn, live_ids)))
            if practice_ids or not live_ids:
                money.append(("Practice (paper)", money_made.summary(conn, practice_ids)))
        finally:
            conn.close()
        return render_template_string(PAGE, paused=system_paused, hb_ok=hb_ok, hb_age=hb_age, accounts=accounts,
                                      alerts=alerts, orders=orders, notes=notes, scores=scores, open_notes=open_notes, last_backup=last_backup, backup_dir=backup_dir, msg=msg, live_names=[a['name'] for a in accounts if a['mode'] == 'live'], no_2fa=(any(a['mode'] == 'live' for a in accounts) and not totp_secret), expansion=expansion_res, firm_default=firm_default, spend_st=spend_st, money=money, periods=money_made.PERIODS, spend_cats=spend.CATEGORIES,
                                      areas=imp.AREAS, severities=imp.SEVERITIES, csrf=session["csrf"])

    @app.route("/account/<int:account_id>")
    def account_page(account_id):
        guard()
        conn = db()
        try:
            row = conn.execute("SELECT id, name, mode FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                abort(404)
            bal = conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM entries WHERE account_id = ?", (account_id,)).fetchone()[0]
            mark = conn.execute("SELECT open_pnl_cents FROM equity_marks WHERE account_id = ? ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()
            pos = ", ".join(f"{i} {q:+g}" for i, q in conn.execute(
                "SELECT instrument, net_quantity FROM open_positions WHERE account_id = ?", (account_id,))) or "flat"
            acct = dict(id=row[0], name=row[1], mode=row[2], balance=bal, open_pnl=mark[0] if mark else None, positions=pos)
            mm = money_made.summary(conn, [account_id])
        finally:
            conn.close()
        return render_template_string(ACCOUNT, acct=acct, mm=mm, periods=money_made.PERIODS)

    @app.route("/decisions")
    def decisions():
        guard()
        limit = 100
        sel_account = request.args.get("account", type=int)
        sel_decision = request.args.get("decision", "")
        if sel_decision not in ("", "approved", "refused"):
            abort(400)
        conn = db()
        try:
            accounts = [dict(id=r[0], name=r[1], mode=r[2]) for r in conn.execute("SELECT id, name, mode FROM accounts ORDER BY id")]
            names = {a["id"]: a["name"] for a in accounts}
            where, args = [], []
            if sel_account is not None:
                where.append("account_id = ?"); args.append(sel_account)
            if sel_decision:
                where.append("decision = ?"); args.append(sel_decision)
            sql = ("SELECT ts, account_id, proposed_by, side, quantity, instrument, risk_cents, decision, refusal_reasons, reasoning "
                   "FROM orders" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?")
            orders = []
            for ts, aid, bot, side, qty, inst, risk, dec, refusal, why in conn.execute(sql, args + [limit]):
                try:
                    reasons = ", ".join(json.loads(refusal)) if refusal else ""
                except ValueError:
                    reasons = str(refusal)
                orders.append(dict(ts=ts, account=names.get(aid, aid), bot=bot, side=side, quantity=qty, instrument=inst,
                                   risk_cents=risk, decision=dec, refused_for=reasons, why=why or ""))
            skips = []
            ssql = ("SELECT ts, account_id, actor, reasoning FROM log_events WHERE kind = 'no_trade'"
                    + (" AND account_id = ?" if sel_account is not None else "") + " ORDER BY id DESC LIMIT 50")
            if sel_decision != "approved":
                for ts, aid, actor, why in conn.execute(ssql, [sel_account] if sel_account is not None else []):
                    skips.append(dict(ts=ts, account=names.get(aid, "system" if aid is None else aid), actor=actor, why=why or ""))
            live_names = [a["name"] for a in accounts if a["mode"] == "live"]
        finally:
            conn.close()
        return render_template_string(DECISIONS, orders=orders, skips=skips, accounts=accounts, sel_account=sel_account,
                                      sel_decision=sel_decision, limit=limit, live_names=live_names)

    @app.context_processor
    def _inject_nav():
        if not logged_in():
            return {"nav": ""}
        conn = db()
        try:
            accts = conn.execute("SELECT id, name, mode FROM accounts ORDER BY id").fetchall()
        finally:
            conn.close()
        return {"nav": _nav_html(request.path, accts)}

    @app.route("/switch")
    def switch_account():
        guard()
        aid = request.args.get("account", type=int)
        conn = db()
        try:
            ok = aid is not None and conn.execute("SELECT 1 FROM accounts WHERE id = ?", (aid,)).fetchone()
        finally:
            conn.close()
        if not ok:
            abort(404)
        return redirect(f"/account/{aid}")

    @app.route("/share")
    def share_page():
        guard()
        try:
            split = float(request.args.get("split", "90"))
        except ValueError:
            abort(400)
        if not 0 <= split <= 100:
            abort(400)
        conn = db()
        try:
            sh = your_share.summary(conn, split)
            live_names = [r[0] for r in conn.execute("SELECT name FROM accounts WHERE mode = 'live'")]
        finally:
            conn.close()
        return render_template_string(SHARE, sh=dict(rows=sh["rows"], total=dict(sh["total"]), split_pct=split), live_names=live_names)

    @app.route("/scorecards")
    def scorecards_page():
        guard()
        conn = db()
        try:
            rows = [r for r in sc.compute(conn) if r["n_trades"] > 0]
            live_names = [r[0] for r in conn.execute("SELECT name FROM accounts WHERE mode = 'live'")]
        finally:
            conn.close()
        return render_template_string(SCORECARDS, rows=rows, live_names=live_names, min_trades=sc.MIN_TRADES)

    @app.route("/improvements")
    def improvements_page():
        guard()
        sel_status = request.args.get("status", "open")
        sel_area = request.args.get("area", "")
        if sel_status not in ("", "open", "sent_to_claude", "done", "dismissed") or (sel_area and sel_area not in imp.AREAS):
            abort(400)
        conn = db()
        try:
            notes = [n for n in imp.list_notes(conn, sel_status) if not sel_area or n["area"] == sel_area]
            live_names = [r[0] for r in conn.execute("SELECT name FROM accounts WHERE mode = 'live'")]
        finally:
            conn.close()
        groups = [(sev, [n for n in notes if n["severity"] == sev]) for sev in ("urgent", "attention", "info")]
        statuses = (("open", "Open"), ("sent_to_claude", "Sent to AI"), ("done", "Done"), ("dismissed", "Dismissed"), ("", "All"))
        return render_template_string(IMPROVEMENTS, groups=groups, total=len(notes), statuses=statuses, sel_status=sel_status,
                                      sel_area=sel_area, areas=imp.AREAS, severities=imp.SEVERITIES, live_names=live_names,
                                      msg=session.pop("msg", None), csrf=session.get("csrf"))

    @app.route("/predictions")
    def predictions_page():
        guard()
        student = request.args.get("student", "")
        action = request.args.get("action", "")
        if action not in ("", "bet", "pass"):
            abort(400)
        conn = db()
        try:
            all_rows = predictions.list_predictions(conn)
            students = sorted({r["student"] for r in all_rows})
            rows = [r for r in all_rows if (not student or r["student"] == student)
                    and (not action or r["action"] == action)]
            overall = predictions.calibration_stats(conn)
            calibration = [dict(student=name, **predictions.calibration_stats(conn, student=name))
                           for name in students if not student or name == student]
            weather_cities = weather_research.list_weather_cities(conn, active_only=False)
            weather_summaries = weather_research.latest_weather_summaries(conn)
            prev_weather_summaries = _previous_day_weather_summaries(conn, all_rows)
        finally:
            conn.close()
        return render_template_string(
            PREDICTIONS, style=_STYLE, rows=rows, students=students, calibration=calibration, overall=overall,
            selected_student=student, selected_action=action, csrf=session.get("csrf"),
            msg=session.pop("msg", None), poly_scan=session.get("poly_scan"),
            poly_scan_at=session.get("poly_scan_at"),
            weather_cities=weather_cities, weather_summaries=weather_summaries,
            prev_weather_summaries=prev_weather_summaries)

    @app.route("/predictions/weather-scan", methods=["POST"])
    def predictions_weather_scan():
        guard(); check_csrf()
        conn = db()
        try:
            run_fn = weather_runner or (lambda c: weather_research.run_weather_cycle(c, force=True))
            results = run_fn(conn) or []
            _after_write()
            bets = sum(1 for r in results if r.get("action") == "bet")
            passes = sum(1 for r in results if r.get("action") == "pass")
            skipped = sum(1 for r in results if r.get("action") == "skipped")
            if not results:
                session["msg"] = "Weather research scan complete: no active cities configured yet. No bet was placed."
            else:
                session["msg"] = (f"Weather research scan complete: {bets} bet(s), {passes} pass(es), "
                                  f"{skipped} skipped. No bet was placed.")
        except Exception as exc:
            session["msg"] = "Weather research scan failed: " + imp.scrub(str(exc))[:240]
        finally:
            conn.close()
        return redirect("/predictions")

    @app.route("/predictions/cities", methods=["POST"])
    def predictions_cities():
        guard(); check_csrf()
        conn = db()
        try:
            city_name = request.form.get("city_name", "").strip()
            station_id = request.form.get("station_id", "").strip()
            lat = float(request.form.get("lat", ""))
            lon = float(request.form.get("lon", ""))
            metrics = request.form.getlist("metrics")
            window_pt = request.form.get("window_pt", "19:00-20:00").strip() or "19:00-20:00"
            polymarket_query = request.form.get("polymarket_query", "").strip()
            active = request.form.get("active", "1").strip() != "0"
            weather_research.save_weather_city(
                conn,
                city_name=city_name,
                station_id=station_id,
                lat=lat,
                lon=lon,
                metrics=metrics,
                window_pt=window_pt,
                polymarket_query=polymarket_query,
                active=active,
            )
            _after_write()
            verb = "saved" if active else "disabled"
            session["msg"] = f"Weather city {imp.scrub(city_name)} ({imp.scrub(station_id.upper())}) {verb}. No bet was placed."
        except ValueError as exc:
            session["msg"] = "Weather city not saved: " + imp.scrub(str(exc))[:240]
        finally:
            conn.close()
        return redirect("/predictions")

    @app.route("/predictions/log", methods=["POST"])
    def predictions_log():
        guard(); check_csrf()
        conn = db()
        try:
            fields = {key: imp.scrub(request.form.get(key, "").strip())
                      for key in ("event_id", "student", "platform", "market_type", "outcome_label", "reasoning")}
            probability = request.form.get("prob", "").strip()
            cap = request.form.get("max_event_stake_cents", "").strip()
            predictions.log_prediction(
                conn, **fields, prob=float(probability) if probability else None,
                market_ask=float(request.form.get("market_ask", "")),
                fee_est=float(request.form.get("fee_est", "0")),
                action=request.form.get("action", "bet"), stake_cents=int(request.form.get("stake_cents", "0")),
                max_event_stake_cents=int(cap) if cap else None)
            _after_write()
        except ValueError as exc:
            session["msg"] = "Prediction not saved: " + imp.scrub(str(exc))[:300]
        finally:
            conn.close()
        return redirect("/predictions")

    @app.route("/predictions/resolve", methods=["POST"])
    def predictions_resolve():
        guard(); check_csrf()
        conn = db()
        try:
            fields = {key: imp.scrub(request.form.get(key, "").strip())
                      for key in ("event_id", "platform", "winning_outcome")}
            official = imp.scrub(request.form.get("official_value", "").strip()) or None
            predictions.resolve_event(conn, **fields, official_value=official)
            _after_write()
        except ValueError as exc:
            session["msg"] = "Resolution not saved: " + imp.scrub(str(exc))[:300]
        finally:
            conn.close()
        return redirect("/predictions")

    @app.route("/predictions/scan-polymarket", methods=["POST"])
    def predictions_scan_polymarket():
        guard(); check_csrf()
        try:
            markets = (poly_fetcher or pred_venues.fetch_polymarket_markets)(us=True)
            if not isinstance(markets, list):
                raise ValueError("invalid market list")
            scanned_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            scan = []
            serializer = app.session_interface.get_signing_serializer(app)
            for market in markets[:15]:
                if not isinstance(market, dict):
                    raise ValueError("invalid market")
                close = market.get("close_time")
                try:
                    instant = datetime.fromisoformat(close.replace("Z", "+00:00"))
                    close = instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if instant.tzinfo else None
                except (AttributeError, TypeError, ValueError, OverflowError):
                    close = None
                row = dict(ticker=str(market.get("ticker") or "")[:80],
                           title=str(market.get("title") or "Untitled market")[:180], close_time=close,
                           yes_ask=pred_venues.parse_price(market.get("yes_ask")),
                           no_ask=pred_venues.parse_price(market.get("no_ask")))
                # Signed-cookie sessions are bounded: keep at most 15, fewer if needed.
                trial = dict(session, poly_scan=scan + [row], poly_scan_at=scanned_at,
                             msg="Read-only Polymarket US scan saved. No bet was placed.")
                if len(serializer.dumps(trial).encode("utf-8")) > 3500:
                    break
                scan.append(row)
            session.update(poly_scan=scan, poly_scan_at=scanned_at,
                           msg="Read-only Polymarket US scan saved. No bet was placed.")
        except Exception:
            session["msg"] = "Polymarket US scan unavailable. Please try again later. No bet was placed."
        return redirect("/predictions")

    @app.route("/to-add")
    def to_add_page():
        guard()
        market = request.args.get("market", "")
        tag = request.args.get("tag", "")
        status = request.args.get("status", "todo")
        market = "" if market == "all" else market
        tag = "" if tag == "all" else tag
        if (market and market not in {m[0] for m in to_add.MARKETS}) or (tag and tag not in to_add.TAGS):
            abort(400)
        if status not in (*to_add.STATUSES, "all"):
            abort(400)
        conn = db()
        try:
            to_add.seed_defaults(conn)
            all_items = to_add.list_items(conn)
            items = to_add.list_items(conn, market=market or None, tag=tag or None,
                                      status=None if status == "all" else status)
            rules = to_add.venue_rule_statuses(conn)
        finally:
            conn.close()
        groups = [dict(slug=slug, label=label, student_role=role,
                       open_count=sum(i["market"] == slug and i["status"] != "done" for i in all_items),
                       items=[i for i in items if i["market"] == slug])
                  for slug, label, role in to_add.MARKETS if not market or slug == market]
        return render_template_string(
            TO_ADD, style=_STYLE, rules=rules, groups=groups, markets=to_add.MARKETS,
            tags=to_add.TAGS, statuses=to_add.STATUSES, selected_market=market, selected_tag=tag,
            selected_status=status, csrf=session.get("csrf"), msg=session.pop("msg", None),
            overall_open=sum(i["status"] != "done" for i in all_items))

    @app.route("/to-add/new", methods=["POST"])
    def to_add_new():
        guard(); check_csrf()
        conn = db()
        try:
            to_add.add_item(conn, market=request.form.get("market", ""), title=request.form.get("title", ""),
                            detail=request.form.get("detail", ""), tag=request.form.get("tag", "ops"),
                            platform=request.form.get("platform", "All"))
        except ValueError:
            abort(400)
        finally:
            conn.close()
        session["msg"] = "To-Add item saved."
        return redirect("/to-add")

    @app.route("/to-add/<int:item_id>/status", methods=["POST"])
    def to_add_status(item_id):
        guard(); check_csrf()
        conn = db()
        try:
            to_add.set_status(conn, item_id, request.form.get("status", ""))
        except ValueError:
            abort(400)
        finally:
            conn.close()
        session["msg"] = "Checklist status updated. This does not change venue rules or trading permissions."
        return redirect("/to-add")

    @app.route("/to-add/<int:item_id>/export", methods=["POST"])
    def to_add_export(item_id):
        guard(); check_csrf()
        conn = db()
        try:
            text = to_add.export_for_ai(conn, item_id)
        except ValueError:
            abort(404)
        finally:
            conn.close()
        return render_template_string(EXPORT, nid=item_id, text=text, item_export=True,
                                      back="/to-add" if "next" not in request.form else _back())

    @app.route("/to-add/rules", methods=["POST"])
    def to_add_rules():
        guard(); check_csrf()
        conn = db()
        try:
            fields = {key: imp.scrub(request.form.get(key, "").strip()) for key in (
                "platform", "market_type", "settlement_source", "cutoff_rule", "tie_rule",
                "fee_formula", "eligibility_note", "rules_checked_on")}
            predictions.set_venue_rules(conn, **fields)
        except ValueError:
            abort(400)
        finally:
            conn.close()
        session["msg"] = "Owner-entered venue Rule Sheet saved. Review its status below."
        return redirect("/to-add")

    @app.route("/control", methods=["POST"])
    def control():
        guard(); check_csrf()
        action, scope = request.form.get("action"), request.form.get("scope")
        if action not in ("pause", "resume"):
            abort(400)
        conn = db()
        try:
            try:
                acct = None if scope == "system" else int(scope)
            except (TypeError, ValueError):
                abort(400)
            if acct is not None and not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (acct,)).fetchone():
                abort(400)
            conn.execute("INSERT INTO instructions (ts, account_id, kind, payload, issued_by) VALUES (?,?,?,?,?)",
                         (lc.utc_now(), acct, action, json.dumps({"via": "dashboard"}), "user"))
            conn.commit()
        finally:
            conn.close()
        return redirect("/")

    @app.route("/notes/<note_id>", methods=["POST"])
    def note_status(note_id):
        guard(); check_csrf()
        conn = db()
        try:
            known = {n["id"] for n in kn.load_notes(notes_dir)}
            if note_id not in known:
                abort(404)
            kn.set_status(conn, note_id, request.form.get("status", ""), set_by="tito", reason="dashboard")
        finally:
            conn.close()
        return redirect("/")


    @app.route("/backup", methods=["POST"])
    def backup():
        guard(); check_csrf()
        import postgres_storage
        if postgres_storage.enabled():
            session["msg"] = ("Production data is stored directly in managed PostgreSQL. "
                              "Use Database → Production → Settings → Advanced for point-in-time recovery "
                              "or scheduled backups. No local database copy was created.")
            return redirect("/")
        try:
            res = bk.backup_everything(db_path, backup_dir, code_paths=[code_dir],
                                       extra_paths=[notes_dir] if os.path.isdir(notes_dir) else [])
            conn = db()
            try:
                conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning) VALUES (?,?,?,?)",
                             (lc.utc_now(), "user", "config_change", "backup saved from the dashboard: " + os.path.basename(res["path"])))
                conn.commit()
            finally:
                conn.close()
            session["msg"] = f"Copy saved ({res['files']} files)."
        except Exception as exc:
            session["msg"] = "Backup FAILED: " + imp.scrub(str(exc))
        return redirect("/")

    def _dollars_to_cents(text):
        from decimal import Decimal, InvalidOperation
        try:
            d = Decimal((text or "").replace(",", "").replace("$", "").strip())
        except InvalidOperation:
            raise ValueError("amount is not a number")
        if not d.is_finite() or d < 0:
            raise ValueError("amount must be 0 or more")
        return int((d * 100).quantize(Decimal(1)))

    @app.route("/spend/plan", methods=["POST"])
    def spend_plan():
        guard(); check_csrf()
        conn = db()
        try:
            spend.set_plan(conn, _dollars_to_cents(request.form.get("budget")), (request.form.get("stop") or "").strip())
            session["msg"] = "Spending plan saved."
        except ValueError as exc:
            session["msg"] = "Not saved: " + str(exc)
        finally:
            conn.close()
        return redirect("/")

    @app.route("/spend/cost", methods=["POST"])
    def spend_cost():
        guard(); check_csrf()
        conn = db()
        try:
            spend.record_cost(conn, _dollars_to_cents(request.form.get("amount")), request.form.get("what") or "",
                              request.form.get("category") or "other")
            session["msg"] = "Cost saved."
        except ValueError as exc:
            session["msg"] = "Not saved: " + str(exc)
        finally:
            conn.close()
        return redirect("/")

    @app.route("/expansion", methods=["POST"])
    def expansion_check():
        guard(); check_csrf()
        firm = (request.form.get("firm") or "").strip()[:60]
        if not firm:
            abort(400)
        conn = db()
        try:
            last = _last_backup(backup_dir)
            res = expansion.run(conn, firm, last_backup_ts=last["made"] if last else None)
            session["expansion"] = dict(firm=firm, ready=res["ready"], blockers=res["blockers"], passed=res["passed"])
        except Exception as exc:
            session["msg"] = "Check FAILED: " + imp.scrub(str(exc))
        finally:
            conn.close()
        return redirect("/")

    @app.route("/improve/new", methods=["POST"])
    def improve_new():
        guard(); check_csrf()
        conn = db()
        try:
            imp.add_note(conn, source="user", area=request.form.get("area", ""), severity=request.form.get("severity", ""),
                         title=request.form.get("title", "").strip(), what_happened=request.form.get("what_happened", "").strip(),
                         suggested_change=request.form.get("suggested_change", "").strip() or None)
            session["msg"] = "Note saved."
        except ValueError as exc:
            session["msg"] = "Note not saved: " + str(exc)
        finally:
            conn.close()
        return redirect(_back())

    @app.route("/improve/<int:note_id>/status", methods=["POST"])
    def improve_status(note_id):
        guard(); check_csrf()
        conn = db()
        try:
            imp.set_status(conn, note_id, request.form.get("status", ""), "user", "dashboard")
        except ValueError:
            abort(400)
        finally:
            conn.close()
        return redirect(_back())

    @app.route("/improve/<int:note_id>/export", methods=["POST"])
    def improve_export(note_id):
        guard(); check_csrf()
        conn = db()
        try:
            text = imp.export_for_claude(conn, note_id)
        except ValueError:
            abort(404)
        finally:
            conn.close()
        return render_template_string(EXPORT, nid=note_id, text=text, back=_back())

    @app.route("/api/status")
    def api_status():
        guard()
        conn = db()
        try:
            ok, age = rn.check_heartbeat(conn, heartbeat_path)
            paused = cb._latest_instruction(conn, None, ("pause", "resume")) == "pause"
        finally:
            conn.close()
        return jsonify(heartbeat_ok=ok, heartbeat_age_seconds=age, paused=paused)

    return app
