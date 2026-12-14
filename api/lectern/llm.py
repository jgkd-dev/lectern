"""Client for any OpenAI-compatible chat endpoint: Ollama (default), OpenRouter,
or anything else that serves /v1/chat/completions. Standard library only."""

from __future__ import annotations

import ipaddress
import json
import logging
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .config import Settings

log = logging.getLogger("lectern.llm")

LOCAL_NAMES = frozenset({"localhost", "ollama", "host.docker.internal", "host.containers.internal"})


class LLMError(Exception):
    """The endpoint failed or returned something unusable. `retryable` is False for
    errors a retry will not fix (bad key, unknown model)."""

    def __init__(self, message: str, retryable: bool = True, partial: str | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.partial = partial  # what the model wrote before it was cut off


def is_hosted(base_url: str) -> bool:
    """True when the URL points somewhere other than this machine or local network."""
    host = (urlsplit(base_url).hostname or "").lower()
    if host in LOCAL_NAMES or host.endswith(".local") or host.endswith(".localhost"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # a public DNS name
    return not (ip.is_loopback or ip.is_private or ip.is_link_local)


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base_url = settings.llm_base_url.rstrip("/")
        self.model = settings.llm_model
        self.host = urlsplit(self.base_url).netloc
        self.hosted = is_hosted(self.base_url) if settings.llm_hosted is None else settings.llm_hosted

    # transport -----------------------------------------------------------

    def _request(self, url: str, body: dict | None = None, timeout: float = 30) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "lectern"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            # 4xx other than rate limits and timeouts will fail the same way again.
            retryable = e.code in (408, 409, 429) or e.code >= 500
            raise LLMError(f"{self.host} returned {e.code}: {detail}", retryable) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise LLMError(f"could not reach {self.host}: {reason}") from None
        except json.JSONDecodeError:
            raise LLMError(f"{self.host} returned something that is not JSON") from None

    # API -----------------------------------------------------------------

    def chat(self, system: str, user: str, json_mode: bool = True, max_tokens: int = 800) -> str:
        body: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.settings.llm_temperature,
            # Small models sometimes repeat themselves until the context is full;
            # a cap turns that into a quick, retryable failure.
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        out = self._request(f"{self.base_url}/chat/completions", body, timeout=self.settings.llm_timeout_s)
        try:
            choice = out["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected response from {self.host}: {str(out)[:200]}") from None
        if choice.get("finish_reason") == "length":
            raise LLMError(f"the reply was cut off at {max_tokens} tokens (the model may have looped)",
                           partial=content if isinstance(content, str) else None)
        if not isinstance(content, str) or not content.strip():
            raise LLMError("the model returned an empty reply")
        return content

    def check(self) -> tuple[str, str | None]:
        """Returns (state, error): ready, missing (model not found) or unreachable."""
        try:
            out = self._request(f"{self.base_url}/models", timeout=10)
        except LLMError as e:
            return "unreachable", f"{e}. {self.hint()}".strip()
        # Some servers send "data": null (or no list at all) when nothing is installed.
        models = out.get("data") if isinstance(out, dict) else None
        if not isinstance(models, list):
            models = []
        ids = {m.get("id") for m in models if isinstance(m, dict)}
        if ids and self.model not in ids and f"{self.model}:latest" not in ids:
            return "missing", f"model {self.model} is not available at {self.host}"
        if not ids and not self.hosted:
            return "missing", f"no models are installed at {self.host}"
        return "ready", None

    def hint(self) -> str:
        """What to check when the endpoint cannot be reached."""
        host = (urlsplit(self.base_url).hostname or "").lower()
        if host == "ollama":
            return ("The bundled Ollama is not running: start lectern with the \"ollama\" profile "
                    "(COMPOSE_PROFILES=ollama in .env), or set LLM_BASE_URL to another endpoint.")
        if host in ("host.docker.internal", "host.containers.internal"):
            return ("Is Ollama running on this machine, and listening on an address containers "
                    "can reach? See \"Summaries\" in the README.")
        return ""

    # Ollama only ---------------------------------------------------------

    @property
    def ollama_root(self) -> str:
        return self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url

    def is_ollama(self) -> bool:
        try:
            return "version" in self._request(f"{self.ollama_root}/api/version", timeout=5)
        except LLMError:
            return False

    def pull(self, on_progress=None) -> None:
        """Download the model into Ollama, reporting progress as a 0..1 fraction."""
        req = urllib.request.Request(
            f"{self.ollama_root}/api/pull",
            data=json.dumps({"model": self.model, "stream": True}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=3600) as resp:
                for line in resp:
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    if "error" in msg:
                        raise LLMError(f"pull failed: {msg['error']}", retryable=False)
                    if on_progress and msg.get("total"):
                        on_progress(msg.get("completed", 0) / msg["total"])
        except urllib.error.URLError as e:
            raise LLMError(f"could not pull {self.model}: {getattr(e, 'reason', e)}") from None
