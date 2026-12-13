"""Signal Terminal - upload a signal chart, review levels, activate, auto-trade on Binance."""
import os
import sys

from flask import Flask, Response, jsonify, redirect, render_template_string, request

import engine
from extract import extract_levels

APP_PASSWORD = os.getenv("APP_PASSWORD")
if not APP_PASSWORD:
    sys.exit("Set APP_PASSWORD in Railway Variables before starting (it protects your terminal).")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
ENG = engine.Engine()

DEFAULTS = {"symbol": "BTC/USDT:USDT", "timeframe": "15m", "risk_usd": 10, "leverage": 10,
            "max_notional_usd": 2000, "max_bars": 16, "long": None, "short": None}


@app.before_request
def auth():
    if request.path == "/health":
        return None
    a = request.authorization
    if not a or a.password != APP_PASSWORD:
        return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Signal Terminal"'})
    return None


@app.get("/health")
def health():
    return "ok"


def form_values(draft=None):
    cur = ENG.status()["signal"]
    v = {**DEFAULTS, **(cur or {}), **(draft or {})}
    return v


@app.get("/")
def home():
    return render_template_string(PAGE, s=ENG.status(), v=form_values(), msg=None, err=None, notes=None)


@app.post("/upload")
def upload():
    f = request.files.get("chart")
    if not f or not f.filename:
        return redirect("/")
    mt = f.mimetype if f.mimetype in ("image/png", "image/jpeg", "image/webp", "image/gif") else "image/jpeg"
    try:
        draft = extract_levels(f.read(), mt)
        notes = draft.pop("notes", "")
        return render_template_string(PAGE, s=ENG.status(), v=form_values(draft), err=None, notes=notes,
                                      msg="Levels read from the chart. CHECK every number, then press Activate.")
    except Exception as e:
        return render_template_string(PAGE, s=ENG.status(), v=form_values(), msg=None, notes=None,
                                      err=f"Chart reading failed: {e}")


@app.post("/activate")
def activate():
    fm = request.form
    sig = {k: fm.get(k, "").strip() for k in ("symbol", "timeframe")}
    try:
        for k in ("risk_usd", "leverage", "max_notional_usd", "max_bars"):
            sig[k] = float(fm[k]) if k in ("risk_usd", "max_notional_usd") else int(float(fm[k]))
        for side in ("long", "short"):
            if fm.get(f"{side}_on"):
                sig[side] = {k: float(fm[f"{side}_{k}"]) for k in ("trigger", "retest", "sl", "tp1", "tp2")}
            else:
                sig[side] = None
        ENG.activate(sig)
        return redirect("/")
    except Exception as e:
        return render_template_string(PAGE, s=ENG.status(), v=form_values(sig), msg=None, notes=None,
                                      err=f"Not activated: {e}")


@app.post("/stop")
def stop():
    ENG.stop()
    return redirect("/")


@app.get("/api/status")
def api_status():
    return jsonify(ENG.status())


PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Signal Terminal</title>
<style>
:root{--bg:#0e1116;--card:#161b22;--line:#262c36;--tx:#e6e8eb;--mut:#8b949e;--up:#3fb950;--dn:#f85149;--ac:#4c8dff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:760px;margin:auto;padding:16px}
h1{font-size:18px;margin:4px 0 14px;display:flex;justify-content:space-between;align-items:center}
.badge{font-size:11px;padding:3px 8px;border-radius:4px;border:1px solid var(--line);color:var(--mut)}
.live{color:var(--dn);border-color:var(--dn)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px;margin-bottom:12px}
.card h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut);margin:0 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px}
label{display:block;font-size:11px;color:var(--mut);margin-bottom:3px}
input[type=number],input[type=text]{width:100%;background:var(--bg);border:1px solid var(--line);color:var(--tx);padding:8px;border-radius:6px;font-size:14px}
button{background:var(--ac);color:#fff;border:0;padding:10px 16px;border-radius:6px;font-weight:600;font-size:14px}
button.sec{background:transparent;border:1px solid var(--line);color:var(--tx)}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.side{border-top:1px solid var(--line);padding-top:10px;margin-top:10px}
.long{color:var(--up)}.short{color:var(--dn)}
.msg{padding:10px;border-radius:6px;margin-bottom:12px;border:1px solid var(--ac)}
.err{border-color:var(--dn);color:var(--dn)}
table{width:100%;border-collapse:collapse;font-size:13px}td{padding:5px 4px;border-bottom:1px solid var(--line)}
.log{font:12px/1.5 ui-monospace,Menlo,monospace;color:var(--mut);max-height:260px;overflow:auto;white-space:pre-wrap}
.mut{color:var(--mut)}
</style></head><body><div class="wrap">
<h1>Signal Terminal <span id="mode" class="badge {{ 'live' if s.mode=='LIVE' }}">{{ s.mode }} MODE</span></h1>
{% if msg %}<div class="msg">{{ msg }}{% if notes %}<br><span class="mut">Note: {{ notes }}</span>{% endif %}</div>{% endif %}
{% if err %}<div class="msg err">{{ err }}</div>{% endif %}

<div class="card"><h2>Status</h2><div id="status">
{% if s.signal %}
<div class="row"><b>{{ s.signal.symbol }}</b><span class="mut">{{ s.signal.timeframe }}</span>
<span class="mut">Price: <span id="px">{{ s.price or '—' }}</span></span>
{% if s.finished %}<span class="badge">FINISHED</span>{% endif %}</div>
<table>{% for st in s.setups %}<tr><td class="{{ st.side }}"><b>{{ st.side|upper }}</b></td>
<td>{{ st.state }}</td><td class="mut">SL {{ st.sl }} · TP1 {{ st.tp1 }} · TP2 {{ st.tp2 }}</td></tr>{% endfor %}</table>
{% else %}<span class="mut">No active signal. Upload a chart below.</span>{% endif %}
</div>
{% if s.signal %}<form method="post" action="/stop" style="margin-top:10px" onsubmit="return confirm('Stop watching this signal? Open trades on Binance keep their SL/TP.')"><button class="sec">Stop signal</button></form>{% endif %}
</div>

<div class="card"><h2>1 · Upload signal chart</h2>
<form method="post" action="/upload" enctype="multipart/form-data" class="row"
 onsubmit="const b=this.querySelector('button');b.disabled=true;b.textContent='Reading chart… up to 1 min';">
<input type="file" name="chart" accept="image/*" required><button>Read levels</button></form>
<p class="mut" style="margin:8px 0 0">The AI reads the numbers. Always check them before activating.</p></div>

<div class="card"><h2>2 · Review &amp; activate</h2>
<form method="post" action="/activate">
<div class="grid">
<div><label>Symbol</label><input type="text" name="symbol" value="{{ v.symbol }}"></div>
<div><label>Timeframe</label><input type="text" name="timeframe" value="{{ v.timeframe }}"></div>
<div><label>Risk per trade ($)</label><input type="number" step="any" name="risk_usd" value="{{ v.risk_usd }}"></div>
<div><label>Leverage</label><input type="number" name="leverage" value="{{ v.leverage }}"></div>
<div><label>Max position ($)</label><input type="number" step="any" name="max_notional_usd" value="{{ v.max_notional_usd }}"></div>
<div><label>Retest window (candles)</label><input type="number" name="max_bars" value="{{ v.max_bars }}"></div>
</div>
{% for side in ['long','short'] %}{% set lv = v[side] %}
<div class="side"><div class="row"><input type="checkbox" name="{{side}}_on" id="{{side}}_on" {{ 'checked' if lv }}>
<label for="{{side}}_on" class="{{side}}" style="font-size:13px;margin:0"><b>{{ side|upper }}</b> setup</label></div>
<div class="grid" style="margin-top:8px">
{% for k,lab in [('trigger','Breakout close ' ~ ('above' if side=='long' else 'below')),('retest','Retest level'),('sl','Stop loss'),('tp1','TP1 (50%)'),('tp2','TP2 (rest)')] %}
<div><label>{{ lab }}</label><input type="number" step="any" name="{{side}}_{{k}}" value="{{ lv[k] if lv else '' }}"></div>{% endfor %}
</div></div>{% endfor %}
<div style="margin-top:12px"><button>Activate signal</button></div>
<p class="mut" style="margin:8px 0 0">Rules: breakout close → retest → confirmation candle close → enter. No retest, no trade. One trade per signal.</p>
</form></div>

<div class="card"><h2>Activity</h2><div class="log" id="log">{% for l in s.logs %}{{ l }}
{% endfor %}</div></div>
</div>
<script>
setInterval(async()=>{try{const r=await fetch('/api/status');const s=await r.json();
document.getElementById('log').textContent=s.logs.join('\n');
const px=document.getElementById('px');if(px&&s.price)px.textContent=s.price;}catch(e){}},10000);
</script></body></html>"""


def _keep_awake():
    """Render free plan sleeps after 15 idle minutes; ping ourselves so the bot keeps watching."""
    import threading
    import time
    import urllib.request
    url = os.getenv("RENDER_EXTERNAL_URL")
    if not url:
        return

    def loop():
        while True:
            time.sleep(600)
            try:
                urllib.request.urlopen(url.rstrip("/") + "/health", timeout=20).read()
            except Exception as e:
                engine.log.warning(f"Keep-awake ping failed: {e}")
    threading.Thread(target=loop, daemon=True).start()


ENG.start()
_keep_awake()

if __name__ == "__main__":
    from waitress import serve
    port = int(os.getenv("PORT", "8080"))
    print(f"Signal Terminal on port {port}")
    serve(app, host=os.getenv("HOST", "0.0.0.0"), port=port, threads=4)
