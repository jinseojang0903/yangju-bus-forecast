"""요청별 상관관계 ID(X-Request-ID) ASGI 미들웨어.

클라이언트나 프록시가 보낸 X-Request-ID 가 안전한 ASCII 형식이면 그대로 유지하고,
없거나 허용 형식 밖이면 새 UUID4 16진 문자열을 발급해 응답 헤더와 scope state 에 남긴다.
"""

import re
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = b"x-request-id"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _extract_or_generate(scope: Scope) -> str:
    for name, value in scope.get("headers", ()):
        if name == REQUEST_ID_HEADER:
            try:
                decoded = value.decode("ascii").strip()
            except UnicodeDecodeError:
                break
            if _SAFE_REQUEST_ID_RE.fullmatch(decoded):
                return decoded
            break
    return uuid4().hex


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _extract_or_generate(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        header_value = request_id.encode("ascii")

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", ()) if k.lower() != REQUEST_ID_HEADER
                ]
                headers.append((REQUEST_ID_HEADER, header_value))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_request_id)
