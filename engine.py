"""
Trading engine: retest rules + Binance USD-M futures execution.

Rules (from the signal screenshots), checked on every CLOSED candle:
  LONG : close above `trigger` -> wait; a later GREEN candle dips to `retest`
         and closes back above it (confirmation candle) -> enter.
  SHORT: close below `trigger` -> wait; a later RED candle pokes up to `retest`
         and closes back below it -> enter.
  NO RETEST, NO TRADE: cancelled if price reaches TP1 first, closes past SL,
  or no retest within `max_bars` candles.
  One trade per signal. SL + TP1 (50%) + TP2 (rest) placed on Binance.
"""
import collections
import json
import logging
import os
import threading
import time

DRY_RUN = os.getenv("DRY_RUN", "true").lower() != "false"
DEMO = os.getenv("BINANCE_DEMO", "false").lower() == "true"
SIGNAL_FILE = os.getenv("SIGNAL_FILE", "signal.json")
POLL_SECONDS = 15

LOGS = collections.deque(maxlen=300)


class _MemHandler(logging.Handler):
    def emit(self, record):
        LOGS.appendleft(self.format(record))


log = logging.getLogger("engine")
log.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s  %(message)s", "%d %b %H:%M:%S")
for h in (logging.StreamHandler(), _MemHandler()):
    h.setFormatter(_fmt)
    log.addHandler(h)


class Setup:
    """Retest state machine for one side. Pure logic, no exchange calls."""

    def __init__(self, side, lv, max_bars):
        self.side = side
        self.long = side == "long"
        self.trigger, self.retest = float(lv["trigger"]), float(lv["retest"])
        self.sl, self.tp1, self.tp2 = float(lv["sl"]), float(lv["tp1"]), float(lv["tp2"])
        self.max_bars = int(max_bars)
        self.state = "waiting for breakout"
        self.bars = 0
        if self.long and not (self.sl < self.retest < self.tp1 < self.tp2):
            raise ValueError("Long levels must be: SL < retest < TP1 < TP2")
        if not self.long and not (self.sl > self.retest > self.tp1 > self.tp2):
            raise ValueError("Short levels must be: SL > retest > TP1 > TP2")

    def on_candle(self, o, h, l, c):
        """Feed one closed candle. Returns True when entry conditions are met."""
        name = self.side.upper()
        if self.state == "waiting for breakout":
            if (c > self.trigger) if self.long else (c < self.trigger):
                self.state, self.bars = "waiting for retest", 0
                log.info(f"{name}: breakout close {c} - waiting for retest")
            return False
        if self.state != "waiting for retest":
            return False

        self.bars += 1
        ran = (h >= self.tp1) if self.long else (l <= self.tp1)
        failed = (c < self.sl) if self.long else (c > self.sl)
        if ran or failed or self.bars > self.max_bars:
            why = "hit TP1 without retest" if ran else "closed past SL" if failed else "retest timeout"
            self.state = f"cancelled ({why})"
            log.info(f"{name}: {self.state} - no retest, no trade")
            return False

        if self.long:
            ok = l <= self.retest and c > self.retest and c > o
        else:
            ok = h >= self.retest and c < self.retest and c < o
        if ok:
            self.state = "retest confirmed"
            log.info(f"{name}: retest + confirmation candle, close {c}")
        return ok


def validate_signal(sig):
    """Raises ValueError if the signal is unusable; returns list of Setups."""
    for k in ("symbol", "timeframe", "risk_usd", "leverage", "max_notional_usd", "max_bars"):
        if sig.get(k) in (None, ""):
            raise ValueError(f"Missing {k}")
    if float(sig["risk_usd"]) <= 0:
        raise ValueError("Risk must be above 0")
    setups = [Setup(s, sig[s], sig["max_bars"]) for s in ("long", "short") if sig.get(s)]
    if not setups:
        raise ValueError("Enable at least one side (long or short)")
    return setups


def place_trade(ex, sig, st, close):
    sym = sig["symbol"]
    dist = abs(close - st.sl)
    qty = float(sig["risk_usd"]) / dist
    cap = float(sig["max_notional_usd"])
    if qty * close > cap:
        qty = cap / close
        log.warning(f"Size capped by max position size; real risk ~${qty * dist:.2f}")
    rnd = (lambda q: float(ex.amount_to_precision(sym, q))) if ex else (lambda q: round(q, 3))
    px = (lambda p: float(ex.price_to_precision(sym, p))) if ex else (lambda p: p)
    qty = rnd(qty)
    if qty <= 0:
        log.error("Quantity rounds to 0 - raise risk or max position size. Skipped.")
        return
    half = rnd(qty / 2)
    rest = rnd(qty - half)
    side, exit_side = ("buy", "sell") if st.long else ("sell", "buy")
    plan = (f"{st.side.upper()} {qty} {sym} @ market ~{close} | SL {st.sl} | "
            f"TP1 {st.tp1} x{half} | TP2 {st.tp2} x{rest} | risk ~${qty * dist:.2f}")

    if DRY_RUN or ex is None:
        log.info("[TEST MODE] would place: " + plan)
        return

    # Safety: never stack on an existing position
    for p in ex.fetch_positions([sym]):
        if abs(float(p.get("contracts") or 0)) > 0:
            log.error("Position already open on this symbol - trade skipped.")
            return

    log.info("PLACING: " + plan)
    ex.set_leverage(int(sig["leverage"]), sym)
    ex.create_order(sym, "market", side, qty)
    try:
        ro = {"reduceOnly": True}
        ex.create_order(sym, "STOP_MARKET", exit_side, qty, None, {**ro, "stopPrice": px(st.sl)})
        ex.create_order(sym, "TAKE_PROFIT_MARKET", exit_side, half, None, {**ro, "stopPrice": px(st.tp1)})
        if rest > 0:
            ex.create_order(sym, "TAKE_PROFIT_MARKET", exit_side, rest, None, {**ro, "stopPrice": px(st.tp2)})
        log.info("Entry, SL, TP1 and TP2 placed on Binance.")
    except Exception as e:
        log.error(f"Protective orders failed ({e}) - closing position at market.")
        ex.create_order(sym, "market", exit_side, qty, None, {"reduceOnly": True})


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.sig, self.setups = None, []
        self.last_ts, self.finished = None, False
        self.price, self.ex, self.data = None, None, None

    # ---------- exchange ----------
    def _connect(self):
        if self.data:
            return
        import ccxt
        if os.getenv("BINANCE_API_KEY"):
            self.ex = ccxt.binanceusdm({
                "apiKey": os.getenv("BINANCE_API_KEY"),
                "secret": os.getenv("BINANCE_API_SECRET", ""),
                "enableRateLimit": True,
            })
            if DEMO:
                self.ex.enable_demo_trading(True)
            self.ex.load_markets()
            self.data = self.ex
        else:
            self.data = ccxt.binanceusdm({"enableRateLimit": True})
            self.data.load_markets()

    # ---------- control ----------
    def start(self):
        if os.path.exists(SIGNAL_FILE):
            try:
                with open(SIGNAL_FILE) as f:
                    sig = json.load(f)
                if not sig.get("finished"):
                    self.activate(sig, save=False)
            except Exception as e:
                log.error(f"Could not reload saved signal: {e}")
        threading.Thread(target=self._loop, daemon=True).start()
        log.info(f"Engine started. Mode: {'TEST (no real orders)' if DRY_RUN else 'LIVE'}")

    def activate(self, sig, save=True):
        setups = validate_signal(sig)
        with self.lock:
            self.sig, self.setups = sig, setups
            self.last_ts, self.finished = None, False
            if save:
                self._save()
        log.info(f"Signal active: {sig['symbol']} {sig['timeframe']} - "
                 + ", ".join(s.side for s in setups))

    def stop(self):
        with self.lock:
            self.sig, self.setups, self.finished = None, [], False
            if os.path.exists(SIGNAL_FILE):
                os.remove(SIGNAL_FILE)
        log.info("Signal stopped by user.")

    def _save(self):
        with open(SIGNAL_FILE, "w") as f:
            json.dump({**self.sig, "finished": self.finished}, f, indent=2)

    def status(self):
        with self.lock:
            return {
                "mode": "TEST" if DRY_RUN else "LIVE",
                "price": self.price,
                "signal": self.sig,
                "finished": self.finished,
                "setups": [{"side": s.side, "state": s.state, "trigger": s.trigger,
                            "retest": s.retest, "sl": s.sl, "tp1": s.tp1, "tp2": s.tp2}
                           for s in self.setups],
                "logs": list(LOGS)[:60],
            }

    # ---------- loop ----------
    def _loop(self):
        import re
        while True:
            wait = POLL_SECONDS
            try:
                self._tick()
            except Exception as e:
                msg = str(e)
                m = re.search(r"banned until (\d{13})", msg)
                if m or " 418 " in msg or " 429 " in msg:
                    # Keep hitting Binance during a ban and it gets longer: back off fully.
                    until = int(m.group(1)) / 1000 if m else time.time() + 300
                    wait = max(60, until - time.time() + 5)
                    pk = time.strftime("%H:%M", time.gmtime(until + 5 * 3600))
                    log.error(f"Binance is blocking this server's IP (shared hosting IP) until "
                              f"{pk} PKT. Pausing until then - no requests sent.")
                else:
                    log.error(f"Loop error: {msg[:300]}")
            time.sleep(wait)

    def _tick(self):
        with self.lock:
            if not self.sig or self.finished:
                return
            sig = self.sig
        self._connect()
        candles = self.data.fetch_ohlcv(sig["symbol"], sig["timeframe"], limit=3)
        with self.lock:
            if self.sig is not sig:          # signal changed meanwhile
                return
            self.price = candles[-1][4]
            closed = candles[:-1]            # drop the candle still forming
            if self.last_ts is None:
                self.last_ts = closed[-1][0]  # start from now, don't replay history
                return
            for ts, o, h, l, c, _v in closed:
                if ts <= self.last_ts or self.finished:
                    continue
                self.last_ts = ts
                for st in self.setups:
                    if st.on_candle(o, h, l, c):
                        place_trade(self.ex, sig, st, c)
                        self.finished = True
                        self._save()
                        log.info("Signal finished (one trade per signal). Upload the next one.")
                        break
            if not self.finished and all(s.state.startswith("cancelled") for s in self.setups):
                self.finished = True
                self._save()
                log.info("Both sides cancelled. Upload the next signal.")
