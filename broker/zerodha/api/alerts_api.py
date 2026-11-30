# Zerodha alerts (Kite Connect v3), incl. ATO (Alert Triggers Order).
# Kite Connect Alerts API reference: https://kite.trade/docs/connect/v3/alerts/
#
# An alert watches one instrument's LastTradedPrice against a constant (>=, <=, >, <, ==). A "simple" alert only
# notifies; an "ato" alert places its basket of regular orders when it fires (once: Kite then disables it). Nothing is
# sent to the exchange and no margin is blocked until it fires. At most 500 active alerts per user.
#
# Create / modify / delete go through the ORDER client (the Zero IP static IP when configured): an ATO alert is how
# orders get placed. The reads (get / list / history) use the shared client.

import json
import urllib.parse

from database.token_db import get_br_symbol
from utils.httpx_client import get_httpx_client, get_order_httpx_client
from utils.logging import get_logger

logger = get_logger(__name__)

_BASE = "https://api.kite.trade"
OPERATORS = (">=", "<=", ">", "<", "==")
PRICETYPES = ("MARKET", "LIMIT", "SL", "SL-M")


def _headers(auth, form=False):
    h = {"X-Kite-Version": "3", "Authorization": f"token {auth}"}
    if form:
        h["Content-Type"] = "application/x-www-form-urlencoded"
    return h


def _reply(resp):
    """(body, status): Kite's JSON as is (errors keep Kite's message), else a plain error."""
    try:
        body = resp.json()
    except Exception:
        body = {"status": "error", "message": (resp.text or "")[:300] or f"HTTP {resp.status_code}"}
    return body, resp.status_code


def _br(symbol, exchange):
    br = get_br_symbol(symbol, exchange)
    if not br:
        raise ValueError(f"unknown symbol {symbol} on {exchange} (master contract)")
    return br


def basket_item(order, tag=""):
    """One OpenAlgo-style order {symbol, exchange, action, quantity, pricetype, price, trigger_price, product} -> a Kite
    ATO basket item. MARKET orders carry Kite's automatic market protection (-1), as the regular order path does."""
    pt = str(order.get("pricetype", "MARKET")).upper()
    if pt not in PRICETYPES:
        raise ValueError(f"pricetype {pt}: use one of {PRICETYPES}")
    q = int(order["quantity"])
    if q <= 0:
        raise ValueError("quantity must be positive")
    return {
        "type": "insert",
        "tradingsymbol": _br(order["symbol"], order["exchange"]),
        "exchange": order["exchange"],
        "weight": 10000,
        "params": {
            "transaction_type": str(order["action"]).upper(),
            "product": str(order.get("product", "MIS")).upper(),
            "order_type": pt,
            "validity": "DAY",
            "validity_ttl": 1,
            "quantity": q,
            "price": float(order.get("price", 0) or 0),
            "trigger_price": float(order.get("trigger_price", 0) or 0),
            "disclosed_quantity": 0,
            "last_price": 0,
            "variety": "regular",
            "tags": [tag] if tag else [],
            "squareoff": 0,
            "stoploss": 0,
            "trailing_stoploss": 0,
            "iceberg_legs": 0,
            "market_protection": -1,
        },
    }


def alert_form(data):
    """The form body Kite expects for create / modify (the basket as a JSON string)."""
    op = str(data["operator"])
    if op not in OPERATORS:
        raise ValueError(f"operator {op}: use one of {OPERATORS}")
    kind = str(data.get("type", "simple")).lower()
    if kind not in ("simple", "ato"):
        raise ValueError("type must be 'simple' or 'ato'")
    form = {
        "name": str(data.get("name") or f"{data['symbol']} {op} {data['value']}")[:50],
        "type": kind,
        "lhs_exchange": data["exchange"],
        "lhs_tradingsymbol": _br(data["symbol"], data["exchange"]),
        "lhs_attribute": "LastTradedPrice",
        "operator": op,
        "rhs_type": "constant",
        "rhs_constant": float(data["value"]),
    }
    if kind == "ato":
        orders = data.get("orders") or []
        if not orders:
            raise ValueError("an 'ato' alert needs at least one order")
        form["basket"] = json.dumps({"name": form["name"], "type": "alert", "tags": [],
                                     "items": [basket_item(o, data.get("tag", "")) for o in orders]})
    return form


def create_alert(data, auth):
    body = urllib.parse.urlencode(alert_form(data))
    resp = get_order_httpx_client().post(f"{_BASE}/alerts", headers=_headers(auth, True), content=body)
    return _reply(resp)


def modify_alert(uuid, data, auth):
    body = urllib.parse.urlencode(alert_form(data))
    resp = get_order_httpx_client().put(f"{_BASE}/alerts/{uuid}", headers=_headers(auth, True), content=body)
    return _reply(resp)


def delete_alerts(uuids, auth):
    if not uuids:
        raise ValueError("no uuid to delete")
    q = urllib.parse.urlencode([("uuid", u) for u in uuids])
    resp = get_order_httpx_client().delete(f"{_BASE}/alerts?{q}", headers=_headers(auth))
    return _reply(resp)


def get_alert(uuid, auth):
    return _reply(get_httpx_client().get(f"{_BASE}/alerts/{uuid}", headers=_headers(auth)))


def list_alerts(auth, status=None):
    q = f"?status={urllib.parse.quote(status)}" if status else ""
    return _reply(get_httpx_client().get(f"{_BASE}/alerts{q}", headers=_headers(auth)))


def alert_history(uuid, auth):
    return _reply(get_httpx_client().get(f"{_BASE}/alerts/{uuid}/history", headers=_headers(auth)))
