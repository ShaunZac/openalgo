"""Zerodha alerts (broker/zerodha/api/alerts_api.py) and the /api/v1/alerts/<action> endpoint.

What reaches the transport is asserted: the Kite endpoint, the method, the form body (the basket as a JSON string)
and which client sent it (writes on the order client, i.e. the static IP; reads on the shared one).
"""

import json
import urllib.parse

import pytest

from broker.zerodha.api import alerts_api as A


class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code, self.text = body, status, json.dumps(body)

    def json(self):
        return self._b


class _Client:
    def __init__(self, name, log):
        self.name, self.log = name, log

    def _rec(self, method, url, **kw):
        self.log.append((self.name, method, url, kw.get("content"), kw.get("headers")))
        if "bad" in url:
            return _Resp({"status": "error", "message": "Invalid alert", "error_type": "InputException"}, 400)
        return _Resp({"status": "success", "data": {"uuid": "u-1", "status": "enabled"}})

    def post(self, url, **kw):
        return self._rec("POST", url, **kw)

    def put(self, url, **kw):
        return self._rec("PUT", url, **kw)

    def delete(self, url, **kw):
        return self._rec("DELETE", url, **kw)

    def get(self, url, **kw):
        return self._rec("GET", url, **kw)


@pytest.fixture
def wire(monkeypatch):
    log = []
    monkeypatch.setattr(A, "get_order_httpx_client", lambda: _Client("order", log))
    monkeypatch.setattr(A, "get_httpx_client", lambda: _Client("shared", log))
    monkeypatch.setattr(A, "get_br_symbol", lambda s, e: {"INFY": "INFY", "M&M": "M&M"}.get(s))
    return log


ATO = {"symbol": "INFY", "exchange": "NSE", "operator": ">=", "value": 1510.05, "type": "ato", "tag": "orbC",
       "orders": [{"symbol": "INFY", "exchange": "NSE", "action": "BUY", "quantity": 1, "pricetype": "MARKET",
                   "product": "MIS"}]}


def test_create_ato_goes_out_on_the_order_client_with_the_basket(wire):
    body, code = A.create_alert(ATO, "key:tok")
    assert code == 200 and body["data"]["uuid"] == "u-1"
    client, method, url, content, headers = wire[-1]
    assert (client, method, url) == ("order", "POST", "https://api.kite.trade/alerts")
    assert headers["Authorization"] == "token key:tok" and headers["X-Kite-Version"] == "3"
    f = dict(urllib.parse.parse_qsl(content))
    assert f["type"] == "ato" and f["lhs_tradingsymbol"] == "INFY" and f["lhs_attribute"] == "LastTradedPrice"
    assert f["operator"] == ">=" and float(f["rhs_constant"]) == 1510.05 and f["rhs_type"] == "constant"
    basket = json.loads(f["basket"])
    item = basket["items"][0]
    assert basket["type"] == "alert" and item["type"] == "insert" and item["tradingsymbol"] == "INFY"
    p = item["params"]
    assert (p["transaction_type"], p["product"], p["order_type"], p["quantity"]) == ("BUY", "MIS", "MARKET", 1)
    assert p["market_protection"] == -1 and p["variety"] == "regular" and p["tags"] == ["orbC"]


def test_simple_alert_has_no_basket(wire):
    A.create_alert({"symbol": "M&M", "exchange": "NSE", "operator": "<=", "value": 2900, "type": "simple"}, "k:t")
    f = dict(urllib.parse.parse_qsl(wire[-1][3]))
    assert "basket" not in f and f["lhs_tradingsymbol"] == "M&M"          # '&' survives the form encoding


def test_modify_is_a_put_on_the_uuid_and_delete_takes_several(wire):
    A.modify_alert("abc", {**ATO, "value": 1520}, "k:t")
    assert wire[-1][:3] == ("order", "PUT", "https://api.kite.trade/alerts/abc")
    A.delete_alerts(["a", "b"], "k:t")
    assert wire[-1][:3] == ("order", "DELETE", "https://api.kite.trade/alerts?uuid=a&uuid=b")


def test_reads_use_the_shared_client(wire):
    A.get_alert("abc", "k:t")
    A.list_alerts("k:t", "enabled")
    A.alert_history("abc", "k:t")
    assert [w[:3] for w in wire] == [("shared", "GET", "https://api.kite.trade/alerts/abc"),
                                     ("shared", "GET", "https://api.kite.trade/alerts?status=enabled"),
                                     ("shared", "GET", "https://api.kite.trade/alerts/abc/history")]


def test_kite_errors_come_back_with_their_message(wire):
    body, code = A.get_alert("bad", "k:t")
    assert code == 400 and body["message"] == "Invalid alert"


@pytest.mark.parametrize("bad", [{"operator": "=>"}, {"type": "gtt"}, {"orders": []}, {"symbol": "NOPE"}])
def test_refused_before_anything_is_sent(wire, bad):
    with pytest.raises((ValueError, KeyError)):
        A.create_alert({**ATO, **bad}, "k:t")
    assert wire == []


def test_basket_item_refuses_a_bad_order(wire):
    with pytest.raises(ValueError):
        A.basket_item({**ATO["orders"][0], "pricetype": "STOP"})
    with pytest.raises(ValueError):
        A.basket_item({**ATO["orders"][0], "quantity": 0})
