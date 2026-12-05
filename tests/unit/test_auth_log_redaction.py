"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, chassis, auth, logging, redaction]
owner: engine-team
status: active
--- /L9_META ---

AUTH-LOG-REDACT (#642, code scanning #1135): ``chassis/auth`` never logs a token.

A malformed token's text, and every substring of 8 or more characters of it, appears in no log
record's message, arguments or traceback: not from the JWT claims decoder (which logs the error type
name only, with no ``exc_info``) and not from the middleware, whose malformed-header warning no longer
quotes the "scheme" (for ``Authorization: <key>`` that is the key itself). The auth decisions are
unchanged: a malformed token still decodes to ``{}``, and the middleware still answers 401 or 403.
"""

from __future__ import annotations

import base64
import logging
import secrets

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

from chassis.auth import auth
from chassis.auth.auth import BearerAuthMiddleware

pytestmark = pytest.mark.unit

API_KEY = secrets.token_hex(24)
WINDOW = 8


def _rendered(record: logging.LogRecord) -> str:
    """Everything a handler could write for ``record``: message, arguments and traceback."""
    text = logging.Formatter("%(levelname)s %(name)s %(message)s").format(record)
    return f"{text}\n{record.args!r}\n{record.exc_text or ''}"


def _assert_never_logged(records: list[logging.LogRecord], token: str) -> None:
    assert records, "the path under test must log something, or this check proves nothing"
    for record in records:
        rendered = _rendered(record)
        assert record.exc_info is None, record.getMessage()
        for start in range(len(token) - WINDOW + 1):
            fragment = token[start : start + WINDOW]
            assert fragment not in rendered, f"{fragment!r} of the token is in: {rendered!r}"


def _segment(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def _malformed_tokens() -> dict[str, str]:
    secret = secrets.token_hex(16)
    return {
        "bad_base64": f"{secrets.token_hex(8)}.{secret}%%%{secret}.{secrets.token_hex(8)}",
        "not_utf8": f"{secrets.token_hex(8)}.{_segment(b'\xff\xfe' + secret.encode())}.{secrets.token_hex(8)}",
        "not_json": f"{secrets.token_hex(8)}.{_segment(b'{"sub": ' + secret.encode())}.{secrets.token_hex(8)}",
        "non_ascii": f"{secrets.token_hex(8)}.{secret}é{secret}.{secrets.token_hex(8)}",
        "too_deep": f"{secrets.token_hex(8)}.{_segment(b'[' * 200_000)}.{secret}",
    }


@pytest.mark.parametrize("kind", sorted(_malformed_tokens()))
def test_a_malformed_jwt_decodes_to_nothing_and_logs_no_token_text(kind: str, caplog: pytest.LogCaptureFixture) -> None:
    token = _malformed_tokens()[kind]
    with caplog.at_level(logging.DEBUG, logger=auth.logger.name):
        assert auth._decode_jwt_payload(token) == {}  # the decision is unchanged
    records = [r for r in caplog.records if r.name == auth.logger.name]
    _assert_never_logged(records, token)
    (record,) = records
    assert record.getMessage().startswith("Failed to decode JWT claims from token (")


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, api_key=API_KEY, tenant_auth_enabled=False)

    @app.post("/v1/execute")
    async def execute() -> JSONResponse:
        return JSONResponse(content={"status": "success"})

    return app


@pytest.mark.parametrize(
    ("header", "status"),
    [
        ("{token}", 401),  # no scheme: the whole header is the token
        ("Token {token}", 401),  # a scheme other than Bearer
        ("Bearer {token}", 403),  # a wrong key
    ],
)
async def test_the_middleware_never_logs_a_presented_token(
    header: str, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    token = secrets.token_hex(24)
    transport = ASGITransport(app=_app())
    with caplog.at_level(logging.DEBUG, logger=auth.logger.name):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/v1/execute", headers={"Authorization": header.format(token=token)})
    assert response.status_code == status  # the decision is unchanged
    _assert_never_logged([r for r in caplog.records if r.name == auth.logger.name], token)
