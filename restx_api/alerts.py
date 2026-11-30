"""Broker alerts, incl. ATO (Alert Triggers Order): POST /api/v1/alerts/<action> with the apikey in the JSON body.

    create   {apikey, symbol, exchange, operator, value, type: simple|ato, name?, tag?, orders?: [{symbol, exchange,
              action, quantity, pricetype, price?, trigger_price?, product?}]}       -> Kite's alert (data.uuid, ...)
    modify   {apikey, uuid, + the create fields}                                     -> the modified alert
    delete   {apikey, uuids: [...]}
    get      {apikey, uuid}           list {apikey, status?}           history {apikey, uuid}

Zerodha only (broker/zerodha/api/alerts_api.py); other brokers get 501. Refused in analyzer mode: there is no sandbox
for alerts, and an ATO alert places real orders when it fires.
"""
import importlib
import os

from flask import jsonify, make_response, request
from flask_restx import Namespace, Resource

from database.auth_db import get_auth_token_broker
from database.settings_db import get_analyze_mode
from limiter import limiter
from utils.logging import get_logger

ORDER_RATE_LIMIT = os.getenv("ORDER_RATE_LIMIT", "10 per second")
api = Namespace("alerts", description="Broker alerts and ATO (Alert Triggers Order)")
logger = get_logger(__name__)

WRITES = ("create", "modify", "delete")
ACTIONS = WRITES + ("get", "list", "history")


def _err(msg, code):
    return make_response(jsonify({"status": "error", "message": msg}), code)


@api.route("/<string:action>", strict_slashes=False)
class Alerts(Resource):
    @limiter.limit(ORDER_RATE_LIMIT)
    def post(self, action):
        if action not in ACTIONS:
            return _err(f"unknown alerts action '{action}' (use {', '.join(ACTIONS)})", 404)
        data = request.json or {}
        auth, broker = get_auth_token_broker(data.get("apikey", ""))
        if auth is None:
            return _err("Invalid openalgo apikey", 403)
        if get_analyze_mode():
            return _err("alerts are not available in analyzer mode (an ATO alert places real orders)", 400)
        try:
            mod = importlib.import_module(f"broker.{broker}.api.alerts_api")
        except ImportError:
            return _err(f"alerts are not supported for broker '{broker}'", 501)
        try:
            if action == "create":
                body, code = mod.create_alert(data, auth)
            elif action == "modify":
                body, code = mod.modify_alert(str(data["uuid"]), data, auth)
            elif action == "delete":
                body, code = mod.delete_alerts([str(u) for u in (data.get("uuids") or [])], auth)
            elif action == "get":
                body, code = mod.get_alert(str(data["uuid"]), auth)
            elif action == "list":
                body, code = mod.list_alerts(auth, data.get("status"))
            else:
                body, code = mod.alert_history(str(data["uuid"]), auth)
        except (KeyError, ValueError) as e:
            return _err(f"bad request: {e}", 400)
        except Exception:
            logger.exception(f"alerts/{action} failed")
            return _err("An unexpected error occurred", 500)
        if action in WRITES:
            logger.info(f"alerts/{action}: {code} {str(body)[:200]}")
        return make_response(jsonify(body), code)
