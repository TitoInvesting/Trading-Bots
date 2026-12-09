"""Jinja template for the /predictions page. Rendered by dashboard.py with autoescaping."""

TEMPLATE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Predictions</title>
{{ style|safe }}
<style>
.adv{background:rgba(255,180,84,.12);border:1px solid rgba(255,180,84,.55);border-left:4px solid var(--amber);color:var(--text);padding:12px 14px;border-radius:10px;margin:10px 0;font-weight:600}
.adv b{color:var(--amber);letter-spacing:.05em}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.04em;white-space:nowrap}
.b-ok,.b-won{background:rgba(94,211,160,.14);color:var(--green);border:1px solid rgba(94,211,160,.45)}
.b-stale{background:rgba(255,180,84,.14);color:var(--amber);border:1px solid rgba(255,180,84,.45)}
.b-missing,.b-lost{background:rgba(255,122,107,.14);color:var(--red);border:1px solid rgba(255,122,107,.45)}
.b-bet{background:rgba(108,180,255,.14);color:var(--blue);border:1px solid rgba(108,180,255,.45)}
.b-pass,.b-pend{background:var(--btn);color:var(--mut);border:1px solid var(--field)}
.na{color:var(--mut)}
.cards{display:grid;grid-template-columns:1fr;gap:12px;margin-top:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;min-width:0;overflow-wrap:anywhere}
.card.r-bet{border-left:3px solid var(--blue)}.card.r-pass{border-left:3px solid var(--field)}
.card-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.card-head h3{margin:0;font-size:17px}
.badges{display:flex;gap:6px;flex-wrap:wrap}
.kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px;font-size:14px}
.kv div{display:flex;flex-direction:column;gap:2px}
.kv div > span{font-size:11.5px;color:var(--mut);text-transform:uppercase;letter-spacing:.05em}
.kv strong{font-variant-numeric:tabular-nums}
.why{color:var(--mut);font-size:13.5px;white-space:pre-wrap;margin:8px 0 0;border-top:1px solid var(--line);padding-top:8px}
.empty{color:var(--mut);font-size:14px;padding:14px;border:1px dashed var(--line);border-radius:12px;margin-top:12px}
.msg{background:var(--card);border:1px solid var(--blue);border-radius:10px;padding:10px 14px;margin:10px 0}
.grid-form{display:grid;grid-template-columns:1fr;gap:10px;margin-top:10px}
.grid-form label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--mut);font-weight:600;min-width:0}
.grid-form input{width:100%}.grid-form .wide{grid-column:1/-1}
button.primary{background:var(--blue);border-color:var(--blue);color:#06223F}
button,summary,.nav a{min-height:44px}
.nav a{display:inline-flex;align-items:center}.nav form{flex-wrap:wrap}.nav select{min-width:0}
summary{display:flex;align-items:center}
@media(min-width:700px){.cards{grid-template-columns:1fr 1fr}.grid-form{grid-template-columns:1fr 1fr}}
</style>
<main>
{{ nav|safe }}
<h1>Polymarket Weather</h1>
<div class="adv" role="note"><b>ADVISORY ONLY</b> — You place any bet yourself. Rule Sheets live on <a href="/to-add">To-Add</a>.</div>
{% if msg %}<div class="msg" role="status">{{ msg }}</div>{% endif %}

<form method="post" action="/predictions/weather-scan">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <button class="primary">Run Weather Research Now</button>
</form>

{% if weather_summaries %}
<div class="cards">
{% for w in weather_summaries %}
<article class="card r-{{ w.action }}">
  <div class="card-head">
    <h3>{{ w.city_name }} <small>({{ w.station_id }})</small></h3>
    <div class="badges">
      <span class="badge b-{{ 'bet' if w.action == 'bet' else 'pass' }}">{{ w.action|upper }}</span>
      {% if w.rule_status == 'ok' %}<span class="badge b-ok">Rules OK</span>
      {% elif w.rule_status == 'stale' %}<span class="badge b-stale">Rules STALE</span>
      {% else %}<span class="badge b-missing">Rules MISSING</span>{% endif %}
    </div>
  </div>
  <div class="kv">
    <div><span>Target Date</span><strong>{{ w.target_date }}</strong></div>
    <div><span>{{ 'Daily High' if w.metric == 'high' else 'Daily Low' }}</span><strong>{% if w.mean_f is not none %}{{ '%.1f'|format(w.mean_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}{% if w.outcome_label and w.outcome_label != 'unscored' %} · {{ w.outcome_label }}{% endif %}</strong></div>
    <div><span>Closing Time</span><strong>{% if w.close_time %}{{ w.close_time|la12 }}{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
    <div><span>When to Bet</span><strong>{{ w.when_to_bet|when_pst(w.target_date) }}</strong></div>
  </div>
  <details style="margin-top:10px"><summary>Forecast &amp; Odds Details</summary>
    <div class="kv" style="margin-top:8px">
      <div><span>NWS</span><strong>{% if w.nws_f is not none %}{{ '%.1f'|format(w.nws_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>GFS</span><strong>{% if w.gfs_f is not none %}{{ '%.1f'|format(w.gfs_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>ECMWF</span><strong>{% if w.ecmwf_f is not none %}{{ '%.1f'|format(w.ecmwf_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>YES Ask / Edge</span><strong>{% if w.market_ask %}{{ '%.1f'|format(w.market_ask * 100) }}¢{% else %}n/a{% endif %}{% if w.net_edge is not none %} ({{ '%+.1f'|format(w.net_edge * 100) }}%){% endif %}</strong></div>
    </div>
    {% if w.reason %}<p class="why">{{ w.reason }}</p>{% endif %}
  </details>
</article>
{% endfor %}
</div>
{% else %}
<div class="empty">No weather forecasts yet. Add a city below and click <b>Run Weather Research Now</b>.</div>
{% endif %}

<h2>Previous Day Predictions</h2>
{% if prev_weather_summaries %}
<div class="cards">
{% for w in prev_weather_summaries %}
<article class="card r-{{ w.action }}">
  <div class="card-head">
    <h3>{{ w.city_name }} <small>({{ w.station_id }})</small></h3>
    <div class="badges">
      <span class="badge b-{{ 'bet' if w.action == 'bet' else 'pass' }}">{{ w.action|upper }}</span>
      <span class="badge {{ 'b-won' if w.status == 'Won' else 'b-lost' if w.status == 'Lost' else 'b-pend' }}">{{ w.status }}</span>
    </div>
  </div>
  <div class="kv">
    <div><span>Target Date</span><strong>{{ w.target_date }}</strong></div>
    <div><span>{{ 'Daily High' if w.metric == 'high' else 'Daily Low' }}</span><strong>{% if w.mean_f is not none %}{{ '%.1f'|format(w.mean_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}{% if w.outcome_label and w.outcome_label != 'unscored' %} · {{ w.outcome_label }}{% endif %}</strong></div>
    <div><span>Closing Time</span><strong>{% if w.close_time %}{{ w.close_time|la12 }}{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
    <div><span>When to Bet</span><strong>{{ w.when_to_bet|when_pst(w.target_date) }}</strong></div>
  </div>
  <details style="margin-top:10px"><summary>Forecast &amp; Odds Details</summary>
    <div class="kv" style="margin-top:8px">
      <div><span>NWS</span><strong>{% if w.nws_f is not none %}{{ '%.1f'|format(w.nws_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>GFS</span><strong>{% if w.gfs_f is not none %}{{ '%.1f'|format(w.gfs_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>ECMWF</span><strong>{% if w.ecmwf_f is not none %}{{ '%.1f'|format(w.ecmwf_f) }}°F{% else %}<em class="na">n/a</em>{% endif %}</strong></div>
      <div><span>YES Ask / Edge</span><strong>{% if w.market_ask %}{{ '%.1f'|format(w.market_ask * 100) }}¢{% else %}n/a{% endif %}{% if w.net_edge is not none %} ({{ '%+.1f'|format(w.net_edge * 100) }}%){% endif %}</strong></div>
    </div>
    {% if w.reason %}<p class="why">{{ w.reason }}</p>{% endif %}
  </details>
</article>
{% endfor %}
</div>
{% else %}
<div class="empty">No predictions recorded from the previous day yet.</div>
{% endif %}

<details style="margin-top:16px"><summary>Manage Weather Cities</summary>
{% set active_weather_cities = weather_cities|selectattr('active')|list %}
{% if active_weather_cities %}
<div class="tbl" style="margin-top:10px"><table><thead><tr><th>City</th><th>Station</th><th>Metrics</th><th>Window (PT)</th><th>Action</th></tr></thead><tbody>
{% for c in active_weather_cities %}<tr>
  <td>{{ c.city_name }}</td><td>{{ c.station_id }}</td>
  <td>{{ c.metrics|join(', ') }}</td><td>{{ c.window_pt }}</td>
  <td><form method="post" action="/predictions/cities" style="margin:0">
    <input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="city_name" value="{{ c.city_name }}">
    <input type="hidden" name="station_id" value="{{ c.station_id }}"><input type="hidden" name="lat" value="{{ c.lat }}">
    <input type="hidden" name="lon" value="{{ c.lon }}"><input type="hidden" name="window_pt" value="{{ c.window_pt }}">
    <input type="hidden" name="polymarket_query" value="{{ c.polymarket_query }}">
    {% for m in c.metrics %}<input type="hidden" name="metrics" value="{{ m }}">{% endfor %}
    <input type="hidden" name="active" value="0"><button>Remove</button></form></td>
</tr>{% endfor %}</tbody></table></div>
{% else %}<div class="empty">No active weather cities saved yet.</div>{% endif %}
<form method="post" action="/predictions/cities" class="grid-form">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <input type="hidden" name="active" value="1">
  <label>City name<input name="city_name" placeholder="New York City" required></label>
  <label>Station ID<input name="station_id" placeholder="KNYC" required></label>
  <label>Latitude<input name="lat" inputmode="decimal" placeholder="40.7829" required></label>
  <label>Longitude<input name="lon" inputmode="decimal" placeholder="-73.9654" required></label>
  <label>WHEN window (PT, 24h)<input name="window_pt" value="19:00-20:00"></label>
  <label>Polymarket query (optional)<input name="polymarket_query" placeholder="NYC temperature"></label>
  <div class="wide"><span style="font-size:13px;color:var(--mut);font-weight:600;display:block;margin-bottom:4px">Metrics</span>
    <label style="display:inline-flex;flex-direction:row;align-items:center;gap:6px;margin-right:16px"><input type="checkbox" name="metrics" value="high" checked style="width:auto"> Daily High</label>
    <label style="display:inline-flex;flex-direction:row;align-items:center;gap:6px"><input type="checkbox" name="metrics" value="low" style="width:auto"> Daily Low</label>
  </div>
  <div class="wide"><button class="primary">Save Weather City</button></div>
</form>
</details>
</main></html>"""