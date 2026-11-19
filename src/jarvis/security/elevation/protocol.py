"""Elevated-helper protocol (docs/12 §5, ADR-011), shared by JARVIS and the helper.

A request is ``{op, args, nonce, issued_at}`` plus ``sig = HMAC-SHA256(key, canonical JSON)``.
The key is random per JARVIS session and lives in a folder only the current user can read.
The helper verifies the signature, freshness (< 2 minutes), single use of the nonce, that the
operation is in its compiled-in allowlist, and the arguments. Results are signed the same way
so JARVIS can tell a real result from a planted file.

This module is deliberately small and imports nothing from the rest of JARVIS except the
standard library, because the helper runs it elevated.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any

MAX_AGE_S = 120
PACKAGE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_]{1,99}$")
# Compiled-in allowlist of services the helper may start/stop (owner can extend in code only).
SERVICES = {"Spooler": "Print Spooler", "WSearch": "Windows Search"}
SERVICE_ACTIONS = {"start", "stop", "restart"}
OPS = {"winget_install", "winget_uninstall", "service_control"}


class ProtocolError(Exception):
    """Request or result rejected; the message says why (never contains the key)."""


def canonical(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sign(key: bytes, data: dict[str, Any]) -> str:
    return hmac.new(key, canonical(data), hashlib.sha256).hexdigest()


def validate_args(op: str, args: dict[str, Any]) -> None:
    if op not in OPS:
        raise ProtocolError(f"operation {op!r} is not allowed")
    if op in ("winget_install", "winget_uninstall"):
        if set(args) != {"package_id"}:
            raise ProtocolError("winget operations take exactly one argument: package_id")
        pid = args["package_id"]
        if not isinstance(pid, str) or not PACKAGE_ID.match(pid):
            raise ProtocolError("package_id has an invalid format")
    else:
        if set(args) != {"name", "action"}:
            raise ProtocolError("service_control takes exactly name and action")
        if args["name"] not in SERVICES:
            raise ProtocolError(f"service {args['name']!r} is not in the allowlist")
        if args["action"] not in SERVICE_ACTIONS:
            raise ProtocolError(f"action {args['action']!r} is not allowed")


def make_request(
    key: bytes, op: str, args: dict[str, Any], *, now: float | None = None
) -> dict[str, Any]:
    validate_args(op, args)
    body = {"op": op, "args": args, "nonce": secrets.token_hex(16), "issued_at": now or time.time()}
    return {**body, "sig": sign(key, body)}


def verify_request(
    key: bytes, req: dict[str, Any], used_nonces: set[str], *, now: float | None = None
) -> None:
    """Raise ProtocolError unless the request is authentic, fresh, unused and allowed."""
    if not isinstance(req, dict) or set(req) != {"op", "args", "nonce", "issued_at", "sig"}:
        raise ProtocolError("malformed request")
    body = {k: req[k] for k in ("op", "args", "nonce", "issued_at")}
    if not isinstance(req["sig"], str) or not hmac.compare_digest(sign(key, body), req["sig"]):
        raise ProtocolError("bad signature")
    age = (now or time.time()) - float(req["issued_at"])
    if age > MAX_AGE_S or age < -5:
        raise ProtocolError("request is too old")
    if not isinstance(req["nonce"], str) or req["nonce"] in used_nonces:
        raise ProtocolError("request was already used")
    if not isinstance(req["args"], dict):
        raise ProtocolError("malformed arguments")
    validate_args(req["op"], req["args"])


def sign_result(key: bytes, nonce: str, result: dict[str, Any]) -> dict[str, Any]:
    body = {"nonce": nonce, "result": result}
    return {**body, "sig": sign(key, body)}


def verify_result(key: bytes, nonce: str, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != {"nonce", "result", "sig"}:
        raise ProtocolError("malformed result")
    body = {"nonce": data["nonce"], "result": data["result"]}
    if data["nonce"] != nonce or not hmac.compare_digest(sign(key, body), str(data["sig"])):
        raise ProtocolError("result signature does not match")
    return data["result"]
