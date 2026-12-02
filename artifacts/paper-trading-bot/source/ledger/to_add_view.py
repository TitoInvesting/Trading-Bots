"""Jinja template for the /to-add page. Rendered by dashboard.py with autoescaping."""

TEMPLATE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>To-Add checklist</title>
{{ style|safe }}
<style>
.ta-note{border-left:3px solid var(--amber);background:var(--card);padding:10px 14px;border-radius:8px;margin:10px 0;color:var(--text)}
.ta-note small{display:block;margin-top:4px}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.04em;white-space:nowrap}
.b-ok{background:rgba(94,211,160,.14);color:var(--green);border:1px solid rgba(94,211,160,.45)}
.b-stale{background:rgba(255,180,84,.14);color:var(--amber);border:1px solid rgba(255,180,84,.45)}
.b-open{background:rgba(108,180,255,.14);color:var(--blue);border:1px solid rgba(108,180,255,.45)}
.b-zero{background:var(--btn);color:var(--mut);border:1px solid var(--line)}
.b-tag{background:var(--btn);color:var(--mut);border:1px solid var(--field);font-weight:600;text-transform:uppercase}
.st-todo{color:var(--blue)}.st-blocked{color:var(--amber)}.st-done{color:var(--green)}
.grid-form{display:grid;grid-template-columns:1fr;gap:10px;margin-top:10px}
.grid-form label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--mut);font-weight:600}
.grid-form input,.grid-form select,.grid-form textarea{width:100%}
.grid-form .wide{grid-column:1/-1}
.filters{display:grid;grid-template-columns:1fr;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;align-items:end}
.filters label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--mut);font-weight:600}
.filters select{width:100%}
.group{margin-top:22px}
.group-h{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.group-h h3{margin:0;font-size:16px}
.role{color:var(--mut);font-size:13px}
.cards{display:grid;grid-template-columns:1fr;gap:10px;margin-top:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;transition:border-color .15s}
.card:hover,.card:focus-within{border-color:var(--field)}
.card.is-blocked{border-left:3px solid var(--amber)}.card.is-done{opacity:.78;border-left:3px solid var(--green)}
.meta{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;font-size:12.5px;color:var(--mut)}
.card h4{margin:8px 0 4px;font-size:15px;line-height:1.35}
.detail{color:var(--mut);font-size:14px;white-space:pre-wrap;margin:4px 0 8px}
.actions{display:flex;flex-wrap:wrap;gap:6px}.actions form{margin:0}.actions button{margin:0}
button.primary{background:var(--blue);border-color:var(--blue);color:#06223F}
button.good:hover{border-color:var(--green)}button.warn:hover{border-color:var(--amber)}
.empty{color:var(--mut);font-size:14px;padding:12px 14px;border:1px dashed var(--line);border-radius:12px;margin-top:10px}
.msg{background:var(--card);border:1px solid var(--blue);border-radius:10px;padding:10px 14px;margin:10px 0}
summary,.nav a{min-height:44px}
.card,.filters label,.grid-form label{min-width:0;overflow-wrap:anywhere}
.nav a{display:inline-flex;align-items:center}
@media(min-width:700px){.cards{grid-template-columns:1fr 1fr}.grid-form{grid-template-columns:1fr 1fr}.filters{grid-template-columns:1fr 1fr 1fr auto}}
</style>
<main>
{{ nav|safe }}
<h1>To-Add checklist</h1>
<p><span class="badge {{ 'b-open' if overall_open else 'b-zero' }}">{{ overall_open }} open</span> <small>Owner checklist for paper research and future readiness. Checklist completion never enables live trading.</small></p>
{% if msg %}<div class="msg" role="status">{{ msg }}</div>{% endif %}

<h2>Owner-Entered Venue Rule Sheets</h2>
<div class="ta-note">Bots never guess venue rules — add or refresh rules here before shadow-betting.
<small>OK means checked within 30 days. STALE means older than 30 days; a check date in the future also counts as stale.</small></div>
{% if rules %}
<div class="tbl"><table><thead><tr><th>Platform</th><th>Market type</th><th>Checked on</th><th>Status</th></tr></thead><tbody>
{% for r in rules %}<tr><td>{{ r.platform }}</td><td>{{ r.market_type }}</td><td>{{ r.rules_checked_on }}</td>
<td>{% if r.status == 'ok' %}<span class="badge b-ok">OK</span>{% else %}<span class="badge b-stale">STALE &gt;30d</span>{% endif %}</td></tr>{% endfor %}
</tbody></table></div>
{% else %}<div class="empty">No venue rule sheets recorded yet. Every market stays unverified until you add one.</div>{% endif %}
<details><summary>Add / Update a Venue Rule Sheet</summary>
<form method="post" action="/to-add/rules" class="grid-form">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Platform<input name="platform" placeholder="kalshi, polymarket_us, polymarket, robinhood" required><small>Use the exact platform ID from your quotes. US and global Polymarket are separate venues.</small></label>
<label>Market type<input name="market_type" placeholder="weather_high, weather_low, cpi_yoy, btc_5m…" required><small>Use the exact student market type, not its display title.</small></label>
<label class="wide">Settlement source<textarea name="settlement_source" rows="2" required></textarea></label>
<label>Cutoff rule<textarea name="cutoff_rule" rows="2" required></textarea></label>
<label>Tie rule<textarea name="tie_rule" rows="2" required></textarea></label>
<label>Fee formula<textarea name="fee_formula" rows="2" required></textarea></label>
<label>Eligibility note<textarea name="eligibility_note" rows="2" required></textarea></label>
<label>Rules checked on<input type="date" name="rules_checked_on" required></label>
<div class="wide"><button class="primary">Save rule sheet</button></div>
</form></details>

<h2>Checklist</h2>
<form method="get" action="/to-add" class="filters">
<label>Market / Bot<select name="market"><option value=""{% if not selected_market %} selected{% endif %}>All markets</option>
{% for slug, label, role in markets %}<option value="{{ slug }}"{% if selected_market == slug %} selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
<label>Tag<select name="tag"><option value=""{% if not selected_tag %} selected{% endif %}>All tags</option>
{% for t in tags %}<option value="{{ t }}"{% if selected_tag == t %} selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
<label>Status<select name="status">{% for s in statuses + ('all',) %}<option value="{{ s }}"{% if selected_status == s %} selected{% endif %}>{{ s }}</option>{% endfor %}</select></label>
<button>Filter</button>
</form>

{% for g in groups %}
<section class="group" aria-labelledby="g-{{ g.slug }}">
<div class="group-h"><h3 id="g-{{ g.slug }}">{{ g.label }}</h3><span class="role">{{ g.student_role }}</span>
<span class="badge {{ 'b-open' if g.open_count else 'b-zero' }}">{{ g.open_count }} open</span></div>
{% if g['items'] %}<div class="cards">
{% for it in g['items'] %}
<article class="card is-{{ it.status }}">
<div class="meta"><span>{{ it.platform }}</span><span class="badge b-tag">{{ it.tag }}</span><span class="st-{{ it.status }}">{{ it.status }}</span><span>#{{ it.id }}</span></div>
<h4>{{ it.title }}</h4>
{% if it.detail %}<p class="detail">{{ it.detail }}</p>{% endif %}
<div class="actions">
<form method="post" action="/to-add/{{ it.id }}/export"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="next" value="/to-add"><button class="primary">Copy for AI</button></form>
{% if it.status != 'done' %}<form method="post" action="/to-add/{{ it.id }}/status"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="good" name="status" value="done">Done</button></form>{% endif %}
{% if it.status != 'blocked' %}<form method="post" action="/to-add/{{ it.id }}/status"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="warn" name="status" value="blocked">Blocked</button></form>{% endif %}
{% if it.status != 'todo' %}<form method="post" action="/to-add/{{ it.id }}/status"><input type="hidden" name="csrf" value="{{ csrf }}"><button name="status" value="todo">Reopen</button></form>{% endif %}
</div></article>
{% endfor %}</div>
{% else %}<div class="empty">Nothing here for this filter.</div>{% endif %}
</section>
{% endfor %}

<details style="margin-top:28px"><summary>Add a To-Add item</summary>
<form method="post" action="/to-add/new" class="grid-form">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Market / Bot<select name="market" required>{% for slug, label, role in markets %}<option value="{{ slug }}">{{ label }}</option>{% endfor %}</select></label>
<label>Tag<select name="tag">{% for t in tags %}<option value="{{ t }}"{% if t == 'ops' %} selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
<label class="wide">Title<input name="title" required></label>
<label class="wide">Detail<textarea name="detail" rows="3"></textarea></label>
<label>Platform<input name="platform" value="All"></label>
<div class="wide"><button class="primary">Add item</button></div>
</form></details>
</main></html>"""
