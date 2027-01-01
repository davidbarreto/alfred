"""The OAuth `state` value: signed and short-lived, so the open callback only accepts flows Alfred started."""
import hashlib
import hmac
import secrets
import time

_TTL_SECONDS = 600


def _signature(payload: str, key: str) -> str:
    return hmac.new(key.encode(), f"spotify-oauth.{payload}".encode(), hashlib.sha256).hexdigest()


def new_state(key: str) -> str:
    payload = f"{int(time.time())}.{secrets.token_hex(8)}"
    return f"{payload}.{_signature(payload, key)}"


def valid_state(state: str, key: str) -> bool:
    payload, _, signature = state.rpartition(".")
    if not payload or not hmac.compare_digest(signature.encode(), _signature(payload, key).encode()):
        return False
    return 0 <= time.time() - int(payload.split(".")[0]) <= _TTL_SECONDS
