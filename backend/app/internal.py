"""Authenticated Python -> pi messages. Only the service holds the transport key."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def runtime_host():
    return "pi-runtime" if os.getenv("APP_ENV") == "production" else "127.0.0.1"


def key(name):
    raw = bytes.fromhex(os.getenv(name, ""))
    if len(raw) != 32:
        raise ValueError("internal authentication unavailable")
    return raw


def issue(scope, path, *, now=None):
    claims = {
        "scope": scope,
        "path": path,
        "issued": int(time.time()) if now is None else now,
        "nonce": secrets.token_hex(16),
    }
    data = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    signature = hmac.new(key("KH_EXECUTION_KEY"), data, hashlib.sha256).hexdigest()
    return data.decode() + "." + signature


def seal(token, path, scope, payload):
    nonce = os.urandom(12)
    raw = json.dumps({"scope": scope, "payload": payload}, ensure_ascii=False).encode()
    encrypted = AESGCM(key("KH_SERVICE_KEY")).encrypt(
        nonce, raw, f"request:{path}:{token}".encode()
    )
    return json.dumps(
        {"token": token, "data": base64.b64encode(nonce + encrypted).decode()}
    ).encode()


def unseal(data, token, path):
    raw = base64.b64decode(data, validate=True)
    plain = AESGCM(key("KH_SERVICE_KEY")).decrypt(
        raw[:12], raw[12:], f"response:{path}:{token}".encode()
    )
    return json.loads(plain)


def check_model(uid, settings):
    from http.client import HTTPConnection, HTTPException

    from cryptography.exceptions import InvalidTag

    path = "/internal/probe"
    scope = {
        "run_id": secrets.token_hex(16),
        "attempt_id": secrets.token_hex(16),
        "project_id": "system",
        "revision": "0",
        "user_id": str(uid),
    }
    try:
        token = issue(scope, path)
        body = seal(token, path, scope, settings)
        port = int(os.getenv("KH_RUNTIME_PORT") or 8787)
        if not 1 <= port <= 65535:
            return "service"
    except ValueError:
        return "service_auth"
    conn = HTTPConnection(runtime_host(), port, timeout=50)
    try:
        conn.request("POST", path, body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            return "service_auth" if response.status == 401 else "service"
        result = unseal(response.read(65537), token, path)
    except (InvalidTag, ValueError):
        return "service_auth"
    except TimeoutError:
        return "timeout"
    except (HTTPException, OSError):
        return "service"
    finally:
        conn.close()
    if not isinstance(result, dict):
        return "service"
    outcome = result.get("outcome")
    if (
        outcome == "aborted"
        and result.get("tools") == 1
        and result.get("deltas") == 1
        and result.get("late") == 0
        and result.get("transportAborted") is True
        and result.get("requests") == 2
    ):
        return "ok"
    if outcome in ("incomplete", "tool_limit"):
        return "tool" if result.get("tools") != 1 or outcome == "tool_limit" else "stream"
    return (
        outcome if outcome in ("auth", "budget", "balance", "timeout", "transport") else "service"
    )
