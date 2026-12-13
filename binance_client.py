"""
Minimal Binance USD-M Futures client using only the Python standard library.
Exposes the few ccxt-style methods the engine uses, so no compiled packages are needed.
"""
import hashlib
import hmac
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://fapi.binance.com"


def to_id(symbol):
    """'BTC/USDT:USDT' -> 'BTCUSDT'"""
    return symbol.split(":")[0].replace("/", "").upper()


class BinanceError(Exception):
    pass


class BinanceFutures:
    def __init__(self, api_key=None, secret=None):
        self.key, self.secret = api_key, secret
        self._filters = {}

    # ---------- HTTP ----------
    def _request(self, method, path, params=None, signed=False):
        params = dict(params or {})
        headers = {"User-Agent": "signal-terminal/1.0"}
        if signed:
            if not (self.key and self.secret):
                raise BinanceError("API key/secret not set")
            params["timestamp"] = int(time.time() * 1000)
            params["recvWindow"] = 5000
            q = urllib.parse.urlencode(params)
            sig = hmac.new(self.secret.encode(), q.encode(), hashlib.sha256).hexdigest()
            q += "&signature=" + sig
            headers["X-MBX-APIKEY"] = self.key
        else:
            q = urllib.parse.urlencode(params)
        url = BASE + path
        data = None
        if method == "GET":
            url += ("?" + q) if q else ""
        else:
            data = q.encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:400]
            raise BinanceError(f"binance {e.code} {body}")

    # ---------- market data ----------
    def fetch_ohlcv(self, symbol, timeframe, limit=3):
        rows = self._request("GET", "/fapi/v1/klines",
                             {"symbol": to_id(symbol), "interval": timeframe, "limit": limit})
        return [[int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])] for r in rows]

    def _symbol_filters(self, symbol):
        sid = to_id(symbol)
        if sid not in self._filters:
            info = self._request("GET", "/fapi/v1/exchangeInfo")
            for s in info["symbols"]:
                f = {x["filterType"]: x for x in s["filters"]}
                self._filters[s["symbol"]] = {
                    "step": float(f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])["stepSize"]),
                    "tick": float(f["PRICE_FILTER"]["tickSize"]),
                }
        return self._filters[sid]

    @staticmethod
    def _floor(x, step):
        n = math.floor(x / step + 1e-9) * step
        decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
        return round(n, decimals)

    def amount_to_precision(self, symbol, qty):
        return self._floor(qty, self._symbol_filters(symbol)["step"])

    def price_to_precision(self, symbol, price):
        tick = self._symbol_filters(symbol)["tick"]
        decimals = max(0, -int(math.floor(math.log10(tick)))) if tick < 1 else 0
        return round(round(price / tick) * tick, decimals)

    # ---------- account / trading ----------
    def fetch_positions(self, symbols):
        out = []
        for s in symbols:
            for p in self._request("GET", "/fapi/v2/positionRisk", {"symbol": to_id(s)}, signed=True):
                out.append({"symbol": s, "contracts": abs(float(p.get("positionAmt", 0)))})
        return out

    def set_leverage(self, leverage, symbol):
        return self._request("POST", "/fapi/v1/leverage",
                             {"symbol": to_id(symbol), "leverage": int(leverage)}, signed=True)

    def create_order(self, symbol, type_, side, amount, price=None, params=None):
        params = dict(params or {})
        p = {"symbol": to_id(symbol), "side": side.upper(), "type": type_.upper(), "quantity": amount}
        if params.get("reduceOnly"):
            p["reduceOnly"] = "true"
        if p["type"] == "MARKET":
            return self._request("POST", "/fapi/v1/order", p, signed=True)
        # Conditional (stop / take-profit) order
        trigger = params["stopPrice"]
        try:
            return self._request("POST", "/fapi/v1/order", {**p, "stopPrice": trigger,
                                                            "workingType": "MARK_PRICE"}, signed=True)
        except BinanceError as e:
            # Newer Binance accounts take conditional orders on the Algo endpoint
            if "algo" not in str(e).lower() and "-4120" not in str(e):
                raise
            return self._request("POST", "/fapi/v1/algoOrder", {**p, "algoType": "CONDITIONAL",
                                                                "triggerPrice": trigger,
                                                                "workingType": "MARK_PRICE"}, signed=True)
