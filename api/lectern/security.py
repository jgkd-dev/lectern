"""Request checks for an API with no sign-in (before 0.3).

Binding to 127.0.0.1 stops other machines, but not other websites open in
the same browser:
- DNS rebinding: a site can point its own domain at 127.0.0.1 and read the
  API as if it were same-origin. Rejecting unknown Host headers stops this.
- Cross-site requests: a site can send simple POSTs to localhost. Rejecting
  writes whose Origin or Sec-Fetch-Site says "another site" stops this.
No CORS headers are ever sent, so other origins cannot read responses.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def hostname(value: str) -> str:
    """'localhost:8080' -> 'localhost', '[::1]:8080' -> '::1'."""
    value = value.strip().lower()
    if value.startswith("["):
        return value[1:value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def check(method: str, host: str | None, origin: str | None, fetch_site: str | None,
          allowed: frozenset[str]) -> tuple[int, str] | None:
    """Return (status, reason) to refuse the request, or None to allow it."""
    if not host or hostname(host) not in allowed:
        return 421, "host not allowed"
    if method.upper() in SAFE_METHODS:
        return None
    if fetch_site and fetch_site.lower() not in ("same-origin", "none"):
        return 403, "cross-site request refused"
    if origin and (origin == "null" or hostname(urlsplit(origin).netloc) not in allowed):
        return 403, "cross-site request refused"
    return None


class GuardMiddleware:
    """Applies `check` to every HTTP request and adds nosniff to every response."""

    def __init__(self, app: ASGIApp, allowed_hosts: frozenset[str]):
        self.app = app
        self.allowed = frozenset(h.lower() for h in allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        refusal = check(scope["method"], headers.get("host"), headers.get("origin"),
                        headers.get("sec-fetch-site"), self.allowed)
        if refusal:
            status, reason = refusal
            body = ('{"detail":"%s"}' % reason).encode()
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"x-content-type-options", b"nosniff"),
            ]})
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-content-type-options", b"nosniff")]
            await send(message)

        await self.app(scope, receive, send_with_headers)
