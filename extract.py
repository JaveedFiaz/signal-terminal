"""Reads trade levels from a signal chart screenshot using Claude's vision."""
import base64
import json
import os
import re

PROMPT = """You are reading a trading signal chart screenshot (TradingView style).
Extract the trade levels as numbers read from the chart text and the right-hand price axis.

Conventions used in these charts:
- "LONG ABOVE X / Y WITH RETEST": trigger = the higher number Y (breakout close level), retest = X.
- "SHORT ENTRY BELOW X WITH RETEST": trigger = X, retest = X.
- Long/short position boxes: the GREEN box is the profit area, the PINK/RED box is the risk area.
  sl  = far edge of the pink box (bottom for a long, top for a short).
  tp1 = the thin red line inside the green box (if none, use the green box middle).
  tp2 = far edge of the green box (top for a long, bottom for a short).
  Use labelled axis values when an edge lines up with one.
- Ignore scalping notes that have no stop/target.

Reply with ONLY this JSON (use null for a side that is not in the chart):
{"base": "BTC", "timeframe": "15m",
 "long":  {"trigger": 0, "retest": 0, "sl": 0, "tp1": 0, "tp2": 0},
 "short": {"trigger": 0, "retest": 0, "sl": 0, "tp1": 0, "tp2": 0},
 "notes": "one short line about anything uncertain"}"""

TF_MAP = {"1": "1m", "3": "3m", "5": "5m", "15": "15m", "30": "30m", "60": "1h",
          "1H": "1h", "4H": "4h", "1D": "1d"}


def parse_reply(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("Could not read levels from the chart. Enter them manually.")
    d = json.loads(m.group(0))
    base = str(d.get("base") or "BTC").upper().replace("USDT", "").replace("USD", "") or "BTC"
    tf = str(d.get("timeframe") or "15m").replace(" ", "").replace("MIN", "m").replace("min", "m")
    tf = TF_MAP.get(tf.upper().rstrip("M"), tf) if tf[-1:].lower() != "h" else tf.lower()
    out = {"symbol": f"{base}/USDT:USDT", "timeframe": tf, "notes": d.get("notes", "")}
    for side in ("long", "short"):
        lv = d.get(side)
        if lv and all(isinstance(lv.get(k), (int, float)) and lv.get(k) for k in
                      ("trigger", "retest", "sl", "tp1", "tp2")):
            out[side] = {k: float(lv[k]) for k in ("trigger", "retest", "sl", "tp1", "tp2")}
        else:
            out[side] = None
    return out


def extract_levels(image_bytes, media_type):
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY is not set - enter the levels manually.")
    import anthropic
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"),
        max_tokens=800,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.b64encode(image_bytes).decode()}},
            {"type": "text", "text": PROMPT},
        ]}],
    )
    return parse_reply("".join(b.text for b in msg.content if b.type == "text"))
