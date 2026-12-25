"""OpenAI-compatible client for OpenAI, OpenRouter and local Ollama.

Reuses GeminiError and the same method surface as GeminiClient so the rest of
the application can talk to any provider without special-casing.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import time
import urllib.error
import urllib.request
from typing import Callable, Iterable, Iterator
from urllib.parse import urlparse

from .config import PROVIDER_LABELS, provider_default_base_url, provider_default_model
from .gemini import GeminiError

OPENAI_COMPAT_PROVIDERS = ("openai", "openrouter", "ollama", "deepseek", "groq", "xai", "mistral", "requesty", "tokenrouter", "freepi", "megaseek")
DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
OLLAMA_NOT_RUNNING = "Ollama در حال اجرا نیست؛ برنامه Ollama را باز کن."


def _is_local_base_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")


def _extract_provider_error(body: str) -> tuple[str, str]:
    """Extract a readable message/code from OpenAI/Anthropic-style error bodies."""
    raw = (body or "").strip()
    message = ""
    code = ""
    parsed = None
    try:
        parsed = json.loads(raw) if raw else None
    except Exception:
        parsed = None
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or err.get("detail") or err.get("type") or "")
            code = str(err.get("code") or err.get("type") or err.get("status") or "")
        elif isinstance(err, str):
            message = err
        if not message:
            message = str(parsed.get("message") or parsed.get("detail") or parsed.get("error_description") or "")
        if not code:
            code = str(parsed.get("code") or "")
    if not message:
        stripped = re.sub(r"<[^>]+>", " ", raw)
        message = re.sub(r"\s+", " ", stripped).strip()
    message = re.sub(r"\s+", " ", message).strip()
    if len(message) > 280:
        message = message[:280] + "…"
    return message, code.strip()


def _retry_after_seconds(headers) -> float | None:
    try:
        value = headers.get("Retry-After") if headers is not None else None
    except Exception:
        value = None
    if not value:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s|m)?", str(value).strip().lower())
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2) or "s"
    if unit == "ms":
        return number / 1000.0
    if unit == "m":
        return number * 60.0
    return number


def _provider_http_error(provider: str, label: str, status: int, body: str,
                         headers=None, model: str | None = None) -> GeminiError:
    """Build an error message that names the active provider (never a fixed Gemini message)."""
    message, code = _extract_provider_error(body)
    low = f"{message} {code}".lower()
    raw = (body or "")
    is_html = raw.lstrip().startswith("<") or "<!doctype" in raw[:200].lower()
    retry_delay = _retry_after_seconds(headers)
    detail = f"HTTP {status}" + (f" {code}" if code else "") + (f": {message}" if message else "")

    if provider == "ollama":
        if status == 404:
            return GeminiError(
                "مدل انتخاب‌شده در Ollama پیدا نشد. آن را با دستور ollama pull نصب کن "
                "یا از لیست مدل‌های محلی یکی را انتخاب کن.",
                status=404, model=model, detail=detail,
            )
        if status >= 500:
            return GeminiError(
                "سرور محلی Ollama با خطا مواجه شد. مطمئن شو Ollama در حال اجرا و سالم است.",
                status=status, transient=True, retry_delay=2.5, model=model, detail=detail,
            )
        return GeminiError(
            f"خطای Ollama ({status}): {message or 'خطای نامشخص'}",
            status=status, model=model, detail=detail,
        )

    if status in (401, 403):
        if status == 403 and (is_html or "region" in low or "country" in low or "location" in low):
            text = (
                f"دسترسی به {label} از این شبکه یا منطقه مسدود یا محدود شده است (403). "
                "اتصال اینترنت یا VPN/پروکسی را بررسی کن."
            )
        else:
            text = (
                f"کلید API {label} نامعتبر است یا به این درخواست دسترسی ندارد ({status}). "
                "کلید را در تنظیمات بررسی کن و مطمئن شو دسترسی لازم را دارد."
            )
        if message:
            text += f" ({message})"
        return GeminiError(text, status=status, model=model, detail=detail)

    if status == 429:
        quota_like = any(k in low for k in ("quota", "credit", "balance", "billing", "insufficient", "exceeded your current"))
        if quota_like:
            text = (
                f"سهمیه یا اعتبار {label} تمام شده است. اعتبار حساب و سهمیه سرویس را بررسی کن "
                "یا مدل/سرویس دیگری انتخاب کن."
            )
        else:
            text = f"محدودیت نرخ درخواست {label} فعال شد؛ کمی صبر کن و دوباره تلاش کن."
        if message:
            text += f" ({message})"
        if retry_delay is not None:
            text += f" (حدود {int(math.ceil(retry_delay))} ثانیه صبر)"
        return GeminiError(
            text, status=429, retry_delay=retry_delay,
            rate_limited=True, model=model, detail=detail,
        )

    if status == 402:
        return GeminiError(
            f"مدل انتخاب‌شده در {label} نیاز به اعتبار دارد یا اعتبار حساب کافی نیست (402). "
            "یک مدل رایگان انتخاب کن یا اعتبار حساب را شارژ کن."
            + (f" ({message})" if message else ""),
            status=402, model=model, detail=detail,
        )

    if status == 400:
        if any(k in low for k in ("api key", "api_key", "invalid key", "incorrect api key", "unauthorized")):
            return GeminiError(
                f"کلید API {label} نامعتبر است. کلید را در تنظیمات دوباره بررسی و ذخیره کن.",
                status=400, model=model, detail=detail,
            )
        return GeminiError(
            f"درخواست به {label} نامعتبر است (400): {message or 'خطای نامشخص'}",
            status=400, model=model, detail=detail,
        )

    if status == 404:
        return GeminiError(
            f"مدل انتخاب‌شده در {label} پیدا نشد یا این کلید به آن دسترسی ندارد. "
            f"نام مدل را در تنظیمات بررسی کن. ({message or 'not found'})",
            status=404, model=model, detail=detail,
        )

    if status == 422:
        return GeminiError(
            f"درخواست به {label} نامعتبر است (422): {message or 'خطای نامشخص'}",
            status=422, model=model, detail=detail,
        )

    if status >= 500:
        return GeminiError(
            f"سرور {label} موقتاً با خطا مواجه شد ({status}). کمی بعد دوباره تلاش کن.",
            status=status, transient=True, retry_delay=2.5, model=model, detail=detail,
        )

    return GeminiError(
        f"خطای {label} ({status}): {message or 'خطای نامشخص'}",
        status=status, model=model, detail=detail,
    )


class OpenAICompatClient:
    def __init__(
        self,
        provider: str,
        api_key: str = "",
        model: str = "",
        timeout: int = 180,
        proxy: str = "",
        base_url: str = "",
        fallback_models: list[str] | None = None,
        on_model_used: Callable[[str], None] | None = None,
    ):
        self.provider = provider if provider in OPENAI_COMPAT_PROVIDERS else "openai"
        self.label = PROVIDER_LABELS.get(self.provider, self.provider)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or provider_default_model(self.provider)
        self.timeout = timeout
        self.proxy = (proxy or "").strip()
        self.base_url = (base_url or provider_default_base_url(self.provider)).strip().rstrip("/")
        if self.provider == "ollama":
            if not self.base_url:
                self.base_url = "http://127.0.0.1:11434/v1"
            if not re.search(r"/v\d+$", self.base_url):
                self.base_url += "/v1"
            # Local Ollama requests must never go through a proxy.
            self.proxy = ""
        self.fallback_models = [str(m) for m in (fallback_models or []) if str(m).strip()]
        self.on_model_used = on_model_used
        self.last_used_model: str | None = None

    def _mark_used(self, model: str) -> None:
        self.last_used_model = model
        if self.on_model_used is not None:
            try:
                self.on_model_used(model)
            except Exception:
                pass

    def _require_key(self) -> None:
        if self.provider != "ollama" and not self.api_key:
            raise GeminiError(
                f"کلید API برای {self.label} تنظیم نشده است. از بخش تنظیمات کلید خود را وارد کن."
            )

    def _opener(self) -> urllib.request.OpenerDirector:
        if self.provider == "ollama" or _is_local_base_url(self.base_url):
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if not self.proxy:
            return urllib.request.build_opener()
        proxy = self.proxy
        if "://" not in proxy:
            proxy = "http://" + proxy
        if proxy.lower().startswith("socks"):
            raise GeminiError(
                "پروکسی SOCKS مستقیم پشتیبانی نمی‌شود. از پورت HTTP/Mixed برنامه VPN استفاده کن "
                "(مثلاً http://127.0.0.1:7890)."
            )
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)

    def _headers(self, accept: str = "application/json") -> dict:
        headers = {
            "Content-Type": "application/json",
            "Accept": accept,
            "User-Agent": DEFAULT_USER_AGENT,
        }
        if self.api_key and self.provider != "ollama":
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.provider in ("openrouter", "requesty"):
            headers["HTTP-Referer"] = "https://lecat.local"
            headers["X-Title"] = "LeCat"
        return headers

    def _open(self, req: urllib.request.Request, model: str | None):
        try:
            return self._opener().open(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise _provider_http_error(
                self.provider, self.label, exc.code, err_body, exc.headers, model=model,
            ) from exc
        except GeminiError:
            raise
        except urllib.error.URLError as exc:
            if self.provider == "ollama":
                raise GeminiError(OLLAMA_NOT_RUNNING) from exc
            raise GeminiError(
                f"اتصال به {self.label} برقرار نشد. اتصال اینترنت و آدرس سرویس را بررسی کن."
            ) from exc
        except TimeoutError as exc:
            if self.provider == "ollama":
                raise GeminiError(OLLAMA_NOT_RUNNING) from exc
            raise GeminiError(
                f"درخواست به {self.label} بیش از حد طول کشید. دوباره تلاش کن.",
                transient=True,
                retry_delay=2.0,
            ) from exc
        except OSError as exc:
            if self.provider == "ollama":
                raise GeminiError(OLLAMA_NOT_RUNNING) from exc
            raise GeminiError(
                f"اتصال به {self.label} برقرار نشد. اتصال اینترنت و آدرس سرویس را بررسی کن."
            ) from exc

    @staticmethod
    def _contents_to_messages(contents: Iterable[dict], system_prompt: str | None) -> list[dict]:
        messages: list[dict] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        for item in contents or []:
            role = item.get("role")
            parts = item.get("parts") or []
            texts = []
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    texts.append(part["text"])
            text = "".join(texts)
            if not text.strip():
                continue
            messages.append({
                "role": "assistant" if role in ("model", "assistant") else "user",
                "content": text,
            })
        return messages

    def _build_payload(self, model: str, contents: list[dict], system_prompt: str | None,
                       temperature: float, max_tokens: int, stream: bool) -> dict:
        return {
            "model": model,
            "messages": self._contents_to_messages(contents, system_prompt),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }

    def _generate_once(self, model: str, contents: list[dict], system_prompt: str | None,
                       temperature: float, max_tokens: int) -> str:
        payload = self._build_payload(model, contents, system_prompt, temperature, max_tokens, False)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=data,
            headers=self._headers(),
            method="POST",
        )
        with self._open(req, model) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ نامعتبر از سرویس‌دهنده دریافت شد. دوباره تلاش کن.") from exc
        choices = parsed.get("choices") or []
        if not choices:
            err = parsed.get("error")
            if err:
                raise GeminiError(f"خطای {self.label}: {err.get('message') if isinstance(err, dict) else err}")
            return ""
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(str(c.get("text") or "") for c in content if isinstance(c, dict))
        return str(content or "")

    def generate_content(
        self,
        contents: list[dict],
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        response_mime_type: str | None = None,
        response_schema: dict | None = None,
        max_retry_wait: float = 15.0,
    ) -> str:
        self._require_key()
        model = self.model
        retries_left = 1
        while True:
            try:
                text = self._generate_once(model, contents, system_prompt, temperature, max_tokens)
                self._mark_used(model)
                return text
            except GeminiError as exc:
                if (exc.rate_limited or exc.transient) and retries_left > 0:
                    wait = exc.retry_delay if exc.retry_delay is not None else (2.0 if exc.transient else None)
                    if wait is not None and wait <= max_retry_wait:
                        time.sleep(max(0.5, wait) + 0.3)
                        retries_left -= 1
                        continue
                raise

    def _stream_once(self, model: str, contents: list[dict], system_prompt: str | None,
                     temperature: float, max_tokens: int) -> Iterator[str]:
        payload = self._build_payload(model, contents, system_prompt, temperature, max_tokens, True)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=data,
            headers=self._headers("text/event-stream"),
            method="POST",
        )
        try:
            with self._open(req, model) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("data:"):
                        payload_str = line[len("data:"):].strip()
                    else:
                        payload_str = line
                    if payload_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error"):
                        err = chunk["error"]
                        message = err.get("message") if isinstance(err, dict) else str(err)
                        raise GeminiError(f"خطای {self.label}: {message}")
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        piece = delta.get("content")
                        if isinstance(piece, list):
                            piece = "".join(str(c.get("text") or "") for c in piece if isinstance(c, dict))
                        if piece:
                            yield str(piece)
        except (GeminiError, GeneratorExit):
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise GeminiError("ارتباط با سرویس‌دهنده در میانه پاسخ قطع شد. دوباره تلاش کن.",
                              transient=True, retry_delay=2.0) from exc

    def stream_content(
        self,
        contents: list[dict],
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        on_status: Callable[[str], None] | None = None,
        max_retry_wait: float = 75.0,
    ) -> Iterator[str]:
        self._require_key()
        model = self.model
        retries_left = 1
        while True:
            started = False
            try:
                for piece in self._stream_once(model, contents, system_prompt, temperature, max_tokens):
                    started = True
                    yield piece
                self._mark_used(model)
                return
            except GeminiError as exc:
                if started:
                    raise
                if (exc.rate_limited or exc.transient) and retries_left > 0:
                    wait = exc.retry_delay if exc.retry_delay is not None else (2.0 if exc.transient else None)
                    if wait is not None and wait <= max_retry_wait:
                        if on_status:
                            on_status("کمی شلوغ شده؛ چند لحظه صبر می‌کنم و دوباره تلاش می‌کنم…")
                        if on_status is not None:
                            end = time.monotonic() + max(0.5, wait)
                            while time.monotonic() < end:
                                time.sleep(min(0.5, max(0.05, end - time.monotonic())))
                        else:
                            time.sleep(max(0.5, wait))
                        retries_left -= 1
                        continue
                raise

    def generate_json(self, system_prompt: str, user_prompt: str, schema: dict) -> object:
        contents = [{"role": "user", "parts": [{"text": user_prompt}]}]
        text = self.generate_content(
            contents,
            system_prompt=system_prompt,
            temperature=0.45,
            max_tokens=8192,
        )
        cleaned = (text or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        for start_ch, end_ch in (("{" , "}"), ("[", "]")):
            start = cleaned.find(start_ch)
            end = cleaned.rfind(end_ch)
            if start != -1 and end > start:
                try:
                    return json.loads(cleaned[start:end + 1])
                except json.JSONDecodeError:
                    continue
        raise GeminiError("خروجی JSON مدل قابل خواندن نبود. دوباره تلاش کن.")

    def _ollama_get_json(self, url: str):
        req = urllib.request.Request(url, headers=self._headers(), method="GET")
        try:
            with self._opener().open(req, timeout=min(self.timeout, 15)) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            raise GeminiError(OLLAMA_NOT_RUNNING) from exc
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ لیست مدل‌های Ollama قابل خواندن نبود.") from exc

    def _list_raw_model_items(self) -> list[dict]:
        self._require_key()
        if self.provider == "ollama":
            # Primary: OpenAI-compatible /v1/models. Fallback: native /api/tags.
            try:
                data = self._ollama_get_json(f"{self.base_url}/models")
                raw = data.get("data") if isinstance(data, dict) else None
                if not isinstance(raw, list):
                    raw = data.get("models") if isinstance(data, dict) else None
                if isinstance(raw, list) and raw:
                    return [item for item in raw if isinstance(item, dict)]
            except Exception:
                pass
            root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
            data = self._ollama_get_json(root.rstrip("/") + "/api/tags")
            raw = data.get("models") if isinstance(data, dict) else None
            items = []
            for item in raw or []:
                if not isinstance(item, dict):
                    continue
                model_id = str(item.get("name") or item.get("model") or item.get("id") or "").strip()
                if model_id:
                    items.append({"id": model_id, "name": model_id})
            return items
        req = urllib.request.Request(f"{self.base_url}/models", headers=self._headers(), method="GET")
        with self._open(req, None) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ لیست مدل‌ها قابل خواندن نبود.") from exc
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            items = data.get("models") if isinstance(data, dict) else None
        if not isinstance(items, list):
            items = []
        return [item for item in items if isinstance(item, dict)]

    def list_models(self) -> list[dict]:
        items = self._list_raw_model_items()
        excluded = ("embed", "whisper", "tts", "dall-e", "moderation", "audio", "image", "realtime", "transcribe")
        seen: set[str] = set()
        models: list[dict] = []
        for item in items:
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if not model_id or model_id in seen:
                continue
            if self.provider == "ollama":
                # Only local models: hide cloud-hosted Ollama models.
                if ":cloud" in model_id.lower():
                    continue
                seen.add(model_id)
                models.append({"id": model_id, "display_name": str(item.get("name") or model_id)})
                continue
            if self.provider == "requesty":
                api = str(item.get("api") or "chat").strip().lower()
                if api and api != "chat":
                    continue
            low = model_id.lower()
            if any(key in low for key in excluded):
                continue
            seen.add(model_id)
            display = str(item.get("name") or model_id)
            free = False
            if self.provider == "requesty":
                try:
                    free = (float(item.get("input_price") or 0) == 0
                            and float(item.get("output_price") or 0) == 0)
                except (TypeError, ValueError):
                    free = False
            entry = {"id": model_id, "display_name": display}
            if self.provider == "requesty":
                entry["_free"] = free
            models.append(entry)
        if self.provider == "requesty":
            # Free models first (Requesty marks zero-price chat models), then the rest.
            models.sort(key=lambda m: (
                0 if m.get("_free") else 1,
                0 if "gemma" in m["id"].lower() else 1,
                m["id"],
            ))
        elif self.provider == "tokenrouter":
            models.sort(key=lambda m: (0 if "free" in m["id"].lower() else 1, m["id"]))
        elif self.provider == "megaseek":
            models.sort(key=lambda m: (0 if m["id"].lower() == "deepseek-v4.1-flash" else 1, m["id"]))
        elif self.provider == "openrouter":
            # Free models first, then cheaper/mini ones, to keep the list useful.
            models.sort(key=lambda m: (0 if m["id"].endswith(":free") else 1, m["id"]))
        elif self.provider == "ollama":
            # Keep the order returned by the local Ollama server.
            pass
        else:
            models.sort(key=lambda m: m["id"])
        for m in models:
            m.pop("_free", None)
        return models[:300]

    def list_speech_models(self) -> list[str]:
        """Return speech-synthesis models exposed by this OpenAI-compatible service."""
        found: list[str] = []
        seen: set[str] = set()
        for item in self._list_raw_model_items():
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if not model_id or model_id in seen:
                continue
            low = model_id.lower()
            if "tts" not in low:
                continue
            if any(key in low for key in ("embed", "whisper", "transcribe", "realtime", "moderation", "dall-e")):
                continue
            seen.add(model_id)
            found.append(model_id)
        found.sort(key=lambda m: (0 if "mini" in m.lower() else 1, len(m), m))
        return found

    def transcribe_image(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        raise GeminiError("OCR صفحات اسکن‌شده فقط با سرویس‌دهنده Gemini پشتیبانی می‌شود.")

    def synthesize_speech(self, text: str, voice: str = "alloy", model: str = "tts-1") -> tuple[bytes, str]:
        """Generate speech through an OpenAI-compatible /audio/speech endpoint."""
        self._require_key()
        payload = {
            "model": model or "tts-1",
            "input": text,
            "voice": voice or "alloy",
            "response_format": "mp3",
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/audio/speech",
            data=data,
            headers=self._headers("audio/mpeg"),
            method="POST",
        )
        with self._open(req, model) as resp:
            audio = resp.read()
            mime = ""
            try:
                mime = str(resp.headers.get("Content-Type") or "")
            except Exception:
                mime = ""
        if not audio:
            raise GeminiError("پاسخ صوتی خالی از سرویس‌دهنده دریافت شد.")
        if "json" in mime.lower() or "text/" in mime.lower():
            raise GeminiError("این سرویس‌دهنده از تولید صدا پشتیبانی نمی‌کند.")
        return audio, mime.split(";")[0].strip() or "audio/mpeg"

    def transcribe_audio(self, audio_bytes: bytes, mime: str = "audio/wav",
                         filename: str = "speech.wav", model: str = "whisper-1",
                         language: str = "fa") -> str:
        """Transcribe speech through an OpenAI-compatible /audio/transcriptions endpoint."""
        self._require_key()
        if not audio_bytes:
            raise GeminiError("فایل صوتی خالی است.")
        boundary = "----LeCatVoice" + secrets.token_hex(12)
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="language"\r\n\r\n{language}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime or 'audio/wav'}\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        data = head + audio_bytes + tail
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
            "User-Agent": DEFAULT_USER_AGENT,
            "Authorization": f"Bearer {self.api_key}",
        }
        req = urllib.request.Request(
            f"{self.base_url}/audio/transcriptions",
            data=data,
            headers=headers,
            method="POST",
        )
        with self._open(req, model) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            # Some gateways return the raw transcript as plain text.
            return body.strip()
        if isinstance(parsed, dict):
            if parsed.get("text") is not None:
                return str(parsed.get("text") or "").strip()
            err = parsed.get("error")
            if err:
                raise GeminiError(str(err.get("message") if isinstance(err, dict) else err))
        return body.strip()

    def test_connection(self) -> str:
        contents = [{"role": "user", "parts": [{"text": "فقط بنویس: سلام"}]}]
        return self.generate_content(contents, temperature=0.0, max_tokens=32)


class AnthropicClient:
    """Minimal native Anthropic Messages API client for Claude models."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        timeout: int = 180,
        proxy: str = "",
        base_url: str = "",
        fallback_models: list[str] | None = None,
        on_model_used: Callable[[str], None] | None = None,
    ):
        self.provider = "anthropic"
        self.label = PROVIDER_LABELS.get("anthropic", "Claude (Anthropic)")
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or provider_default_model("anthropic")
        self.timeout = timeout
        self.proxy = (proxy or "").strip()
        self.base_url = (base_url or provider_default_base_url("anthropic")).strip().rstrip("/")
        self.fallback_models = [str(m) for m in (fallback_models or []) if str(m).strip()]
        self.on_model_used = on_model_used
        self.last_used_model: str | None = None

    def _mark_used(self, model: str) -> None:
        self.last_used_model = model
        if self.on_model_used is not None:
            try:
                self.on_model_used(model)
            except Exception:
                pass

    def _require_key(self) -> None:
        if not self.api_key:
            raise GeminiError(
                "کلید API برای Claude (Anthropic) تنظیم نشده است. از بخش تنظیمات کلید خود را وارد کن."
            )

    def _opener(self) -> urllib.request.OpenerDirector:
        if not self.proxy:
            return urllib.request.build_opener()
        proxy = self.proxy
        if "://" not in proxy:
            proxy = "http://" + proxy
        if proxy.lower().startswith("socks"):
            raise GeminiError(
                "پروکسی SOCKS مستقیم پشتیبانی نمی‌شود. از پورت HTTP/Mixed برنامه VPN استفاده کن "
                "(مثلاً http://127.0.0.1:7890)."
            )
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)

    def _headers(self, accept: str = "application/json") -> dict:
        return {
            "Content-Type": "application/json",
            "Accept": accept,
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }

    def _open(self, req: urllib.request.Request, model: str | None):
        try:
            return self._opener().open(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            message = ""
            status_code = exc.code
            try:
                parsed = json.loads(err_body)
                err = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err, dict):
                    message = str(err.get("message") or "")
            except Exception:
                pass
            if status_code in (401, 403):
                friendly = "کلید API کلود (Anthropic) معتبر نیست یا دسترسی ندارد."
            elif status_code == 404:
                friendly = "مدل انتخاب‌شده پیدا نشد. نام مدل را در تنظیمات بررسی کن."
            elif status_code == 429:
                friendly = "محدودیت درخواست Claude پر شده است. کمی بعد دوباره تلاش کن."
            elif status_code >= 500:
                friendly = "سرویس Claude موقتاً در دسترس نیست. دوباره تلاش کن."
            else:
                friendly = f"خطای Claude: {message or ('HTTP ' + str(status_code))}"
            retry_delay = None
            try:
                ra = exc.headers.get("Retry-After") if exc.headers is not None else None
                if ra:
                    retry_delay = float(ra)
            except Exception:
                retry_delay = None
            raise GeminiError(
                friendly[:300],
                status=status_code,
                retry_delay=retry_delay,
                rate_limited=status_code == 429,
                transient=status_code >= 500,
                model=model,
            ) from exc
        except GeminiError:
            raise
        except urllib.error.URLError as exc:
            raise GeminiError(
                "اتصال به Claude (Anthropic) برقرار نشد. اتصال اینترنت و آدرس سرویس را بررسی کن."
            ) from exc
        except TimeoutError as exc:
            raise GeminiError("درخواست به Claude بیش از حد طول کشید. دوباره تلاش کن.",
                              transient=True, retry_delay=2.0) from exc

    @staticmethod
    def _messages_from_contents(contents: Iterable[dict], system_prompt: str | None) -> list[dict]:
        messages: list[dict] = []
        system_text = (system_prompt or "").strip()
        for item in contents or []:
            role = item.get("role")
            parts = item.get("parts") or []
            texts = []
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    texts.append(part["text"])
            text = "".join(texts).strip()
            if not text:
                continue
            if not system_text and role in ("system",) and messages == []:
                system_text = text
                continue
            mapped = "assistant" if role in ("model", "assistant") else "user"
            if mapped == "assistant" and not messages:
                continue
            if messages and messages[-1]["role"] == mapped:
                messages[-1]["content"] += "\n\n" + text
            else:
                messages.append({"role": mapped, "content": text})
        if not messages:
            messages = [{"role": "user", "content": "سلام"}]
        return messages

    @staticmethod
    def _extract_system(system_prompt: str | None) -> str:
        return (system_prompt or "").strip()

    def _build_payload(self, model: str, contents: list[dict], system_prompt: str | None,
                       temperature: float, max_tokens: int, stream: bool) -> dict:
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": self._messages_from_contents(contents, None),
            "temperature": max(0.0, min(1.0, float(temperature or 0))),
            "stream": stream,
        }
        system_text = self._extract_system(system_prompt)
        if system_text:
            payload["system"] = system_text
        return payload

    def _generate_once(self, model: str, contents: list[dict], system_prompt: str | None,
                       temperature: float, max_tokens: int) -> str:
        payload = self._build_payload(model, contents, system_prompt, temperature, max_tokens, False)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/messages", data=data, headers=self._headers(), method="POST",
        )
        with self._open(req, model) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ نامعتبر از سرویس Claude دریافت شد. دوباره تلاش کن.") from exc
        if isinstance(parsed, dict) and parsed.get("error"):
            err = parsed["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise GeminiError(f"خطای Claude: {msg}")
        blocks = parsed.get("content") if isinstance(parsed, dict) else None
        texts = []
        for block in blocks or []:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(str(block.get("text") or ""))
        return "".join(texts)

    def generate_content(
        self,
        contents: list[dict],
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        response_mime_type: str | None = None,
        response_schema: dict | None = None,
        max_retry_wait: float = 15.0,
    ) -> str:
        self._require_key()
        model = self.model
        retries_left = 1
        while True:
            try:
                text = self._generate_once(model, contents, system_prompt, temperature, max_tokens)
                self._mark_used(model)
                return text
            except GeminiError as exc:
                if (exc.rate_limited or exc.transient) and retries_left > 0:
                    wait = exc.retry_delay if exc.retry_delay is not None else 2.0
                    if wait <= max_retry_wait:
                        time.sleep(max(0.5, wait) + 0.3)
                        retries_left -= 1
                        continue
                raise

    def _stream_once(self, model: str, contents: list[dict], system_prompt: str | None,
                     temperature: float, max_tokens: int) -> Iterator[str]:
        payload = self._build_payload(model, contents, system_prompt, temperature, max_tokens, True)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/messages", data=data,
            headers=self._headers("text/event-stream"), method="POST",
        )
        try:
            with self._open(req, model) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    payload_str = line[len("data:"):].strip()
                    if not payload_str or payload_str == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    ctype = chunk.get("type")
                    if ctype == "error":
                        err = chunk.get("error") or {}
                        msg = err.get("message") if isinstance(err, dict) else str(err)
                        raise GeminiError(f"خطای Claude: {msg}")
                    if ctype == "content_block_delta":
                        delta = chunk.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield str(delta["text"])
        except (GeminiError, GeneratorExit):
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise GeminiError("ارتباط با Claude در میانه پاسخ قطع شد. دوباره تلاش کن.",
                              transient=True, retry_delay=2.0) from exc

    def stream_content(
        self,
        contents: list[dict],
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        on_status: Callable[[str], None] | None = None,
        max_retry_wait: float = 75.0,
    ) -> Iterator[str]:
        self._require_key()
        model = self.model
        retries_left = 1
        while True:
            started = False
            try:
                for piece in self._stream_once(model, contents, system_prompt, temperature, max_tokens):
                    started = True
                    yield piece
                self._mark_used(model)
                return
            except GeminiError as exc:
                if started:
                    raise
                if (exc.rate_limited or exc.transient) and retries_left > 0:
                    wait = exc.retry_delay if exc.retry_delay is not None else 2.0
                    if wait <= max_retry_wait:
                        if on_status:
                            on_status("کمی شلوغ شده؛ چند لحظه صبر می‌کنم و دوباره تلاش می‌کنم…")
                        time.sleep(max(0.5, wait))
                        retries_left -= 1
                        continue
                raise

    def generate_json(self, system_prompt: str, user_prompt: str, schema: dict) -> object:
        contents = [{"role": "user", "parts": [{"text": user_prompt}]}]
        text = self.generate_content(
            contents, system_prompt=system_prompt, temperature=0.45, max_tokens=8192,
        )
        cleaned = (text or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        for start_ch, end_ch in (("{", "}"), ("[", "]")):
            start = cleaned.find(start_ch)
            end = cleaned.rfind(end_ch)
            if start != -1 and end > start:
                try:
                    return json.loads(cleaned[start:end + 1])
                except json.JSONDecodeError:
                    continue
        raise GeminiError("خروجی JSON مدل قابل خواندن نبود. دوباره تلاش کن.")

    def list_models(self) -> list[dict]:
        self._require_key()
        req = urllib.request.Request(f"{self.base_url}/models?limit=1000", headers=self._headers(), method="GET")
        with self._open(req, None) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ لیست مدل‌های Claude قابل خواندن نبود.") from exc
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            items = []
        models = []
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            models.append({"id": mid, "display_name": str(item.get("display_name") or mid)})
        return models[:300]

    def list_speech_models(self) -> list[str]:
        return []

    def transcribe_image(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        raise GeminiError("OCR صفحات اسکن‌شده فقط با سرویس‌دهنده Gemini پشتیبانی می‌شود.")

    def synthesize_speech(self, *args, **kwargs):
        raise GeminiError("سرویس Claude امکان تولید صدا ندارد.")

    def test_connection(self) -> str:
        contents = [{"role": "user", "parts": [{"text": "فقط بنویس: سلام"}]}]
        return self.generate_content(contents, temperature=0.0, max_tokens=32)
