"""
Zerodha quotes carry the day's price band (lower / upper circuit).

Kite's `/quote` returns `lower_circuit_limit` and `upper_circuit_limit` for
every instrument. The mappings dropped them, so a strategy that has to act at
the band (an ORB short bought back at a non-F&O stock's lower circuit) had to
recompute it from the previous close. Both mappings now pass them through as
`lower_circuit` / `upper_circuit`.

An absent or zero limit is reported as None, never 0: a caller comparing a
price with the band would read a 0 as a real circuit.
"""

import pytest

from broker.zerodha.api.data import BrokerData, _circuit
from test.test_zerodha_quote_depth_qty import KITE_QUOTE, _FakeSession

EQ_QUOTE = {**KITE_QUOTE, "lower_circuit_limit": 1080.0, "upper_circuit_limit": 1620.0}


class TestCircuitHelper:
    def test_reads_the_limits_as_floats(self):
        assert _circuit(EQ_QUOTE, "lower_circuit_limit") == 1080.0
        assert _circuit(EQ_QUOTE, "upper_circuit_limit") == 1620.0

    @pytest.mark.parametrize(
        "quote",
        [
            {},
            {"lower_circuit_limit": 0},
            {"lower_circuit_limit": None},
            {"lower_circuit_limit": "n/a"},
        ],
        ids=["absent", "zero", "null", "garbage"],
    )
    def test_absent_or_zero_is_none_not_zero(self, quote):
        assert _circuit(quote, "lower_circuit_limit") is None


class TestQuoteMappingCarriesCircuits:
    @pytest.fixture
    def broker(self, monkeypatch):
        data = BrokerData(auth_token="test-token")
        monkeypatch.setattr(
            "broker.zerodha.api.data.get_api_response",
            lambda *a, **kw: {"data": {"NFO:NIFTY22SEP2623200PE": EQ_QUOTE}},
        )
        monkeypatch.setattr(
            "broker.zerodha.api.data.get_br_symbol", lambda s, e: "NIFTY22SEP2623200PE"
        )
        monkeypatch.setattr("broker.zerodha.api.data.db_session", _FakeSession)
        return data

    def test_get_quotes_reports_the_band(self, broker):
        q = broker.get_quotes("NIFTY22SEP2623200PE", "NFO")
        assert q["lower_circuit"] == 1080.0
        assert q["upper_circuit"] == 1620.0
        assert q["ltp"] == 154.8  # the rest of the mapping is unchanged

    def test_multiquotes_agrees_with_single_quotes(self, broker):
        rows = broker._process_quotes_batch([{"symbol": "NIFTY22SEP2623200PE", "exchange": "NFO"}])
        assert rows[0]["data"]["lower_circuit"] == 1080.0
        assert rows[0]["data"]["upper_circuit"] == 1620.0

    def test_a_quote_without_the_band_reports_none(self, broker, monkeypatch):
        monkeypatch.setattr(
            "broker.zerodha.api.data.get_api_response",
            lambda *a, **kw: {"data": {"NFO:NIFTY22SEP2623200PE": KITE_QUOTE}},
        )
        q = broker.get_quotes("NIFTY22SEP2623200PE", "NFO")
        assert q["lower_circuit"] is None and q["upper_circuit"] is None
