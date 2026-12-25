"""Minimal Gemini REST client using only the Python standard library.

Includes smart handling of rate limits: short per-minute limits are retried
automatically with a countdown, and long/daily limits fall back to an
alternative lightweight model when available.
"""

from __future__ import annotations

import base64
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Iterable, Iterator

from .prompts import OCR_PROMPT, OCR_SYSTEM

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-2.5-flash"
FALLBACK_MODELS = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]


class GeminiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_delay: float | None = None,
        rate_limited: bool = False,
        daily: bool = False,
        region_blocked: bool = False,
        transient: bool = False,
        model: str | None = None,
        detail: str | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.retry_delay = retry_delay
        self.rate_limited = rate_limited
        self.daily = daily
        self.region_blocked = region_blocked
        self.transient = transient
        self.model = model
        self.detail = detail


def _clean_model(model: str) -> str:
    m = (model or "").strip()
    if m.startswith("models/"):
        m = m[len("models/"):]
    return m or DEFAULT_MODEL


def _parse_duration_seconds(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s|m)?", text)
    if not m:
        return None
    number = float(m.group(1))
    unit = m.group(2) or "s"
    if unit == "ms":
        return number / 1000.0
    if unit == "m":
        return number * 60.0
    return number


def _extract_error_info(body: str, headers) -> dict:
    parsed = None
    try:
        parsed = json.loads(body)
    except Exception:
        parsed = None
    err = parsed.get("error") if isinstance(parsed, dict) else {}
    if not isinstance(err, dict):
        err = {}
    api_message = str(err.get("message") or "")
    api_status = str(err.get("status") or "")
    retry_delay = None
    daily = False
    details = err.get("details") if isinstance(err.get("details"), list) else []
    for detail in details:
        if not isinstance(detail, dict):
            continue
        if detail.get("retryDelay") is not None and retry_delay is None:
            retry_delay = _parse_duration_seconds(detail.get("retryDelay"))
        quota_text = json.dumps(detail, ensure_ascii=False)
        if re.search(r"(PerDay|per_day|PerProjectPerModel-FreeTier.*Day|requests per day|daily)", quota_text, re.IGNORECASE):
            if "PerMinute" not in quota_text and "per minute" not in quota_text.lower():
                daily = True
    if retry_delay is None and headers is not None:
        try:
            header_val = headers.get("Retry-After")
            if header_val:
                retry_delay = _parse_duration_seconds(header_val)
        except Exception:
            pass
    if re.search(r"per\s*day|daily|requests per day|PerDay", api_message, re.IGNORECASE):
        daily = True
    is_html = body.lstrip().startswith("<") or "<!doctype" in body[:200].lower()
    content_type = ""
    try:
        if headers is not None:
            content_type = str(headers.get("Content-Type") or "")
    except Exception:
        pass
    if "text/html" in content_type.lower():
        is_html = True
    clean_message = re.sub(r"<[^>]+>", " ", api_message or ("" if is_html else body or ""))
    clean_message = re.sub(r"\s+", " ", clean_message).strip()[:300]
    return {
        "parsed": parsed,
        "error": err,
        "api_message": clean_message,
        "api_status": api_status,
        "retry_delay": retry_delay,
        "daily": daily,
        "is_html": is_html,
        "raw_lower": (body or "").lower(),
    }


def make_http_error(status: int, body: str, headers=None, model: str | None = None) -> GeminiError:
    info = _extract_error_info(body or "", headers)
    message = info["api_message"]
    api_status = info["api_status"]
    retry_delay = info["retry_delay"]
    daily = info["daily"]
    is_html = info["is_html"]
    detail = f"HTTP {status} {api_status}".strip() + (f": {message}" if message else "")

    if status == 403 and is_html:
        return GeminiError(
            "گوگل دسترسی این شبکه یا منطقه را مسدود کرده است (403). اگر در منطقه محدود هستید، "
            "VPN/پروکسی را فعال کنید و آدرس پروکسی HTTP آن را در «تنظیمات ← اتصال پیشرفته» وارد کنید، "
            "یا از یک سرور واسط سازگار استفاده کنید.",
            status=403,
            region_blocked=True,
            model=model,
            detail=detail,
        )

    if status == 429 or api_status == "RESOURCE_EXHAUSTED":
        if daily:
            msg = (
                "سهمیه روزانه Gemini پر شده است. سهمیه روزانه معمولاً نیمه‌شب به وقت اقیانوس آرام "
                "(حدوداً ظهر به وقت ایران) ریست می‌شود. LeCat در صورت امکان مدل جایگزین را امتحان می‌کند."
            )
        else:
            msg = "محدودیت نرخ درخواست Gemini فعال شد؛ کمی صبر و تلاش مجدد."
        if retry_delay is not None:
            secs = int(math.ceil(retry_delay))
            msg += f" (پیشنهاد گوگل: {secs} ثانیه صبر)"
        return GeminiError(
            msg,
            status=429,
            retry_delay=retry_delay,
            rate_limited=True,
            daily=daily,
            model=model,
            detail=detail,
        )

    if status == 400:
        low = message.lower()
        if "api key" in low or "api_key" in low or "invalid key" in low or "invalid" in low:
            return GeminiError(
                "کلید API نامعتبر به نظر می‌رسد. لطفاً از Google AI Studio یک کلید معتبر بگیرید و دوباره وارد کنید.",
                status=400,
                model=model,
                detail=detail,
            )
        return GeminiError(f"درخواست نامعتبر بود: {message or 'اطلاعات ارسالی کامل نیست.'}",
                           status=400, model=model, detail=detail)

    if status == 401:
        return GeminiError(
            "کلید API معتبر نیست یا منقضی شده است. لطفاً دوباره از Google AI Studio کلید بگیرید.",
            status=401, model=model, detail=detail,
        )

    if status == 403:
        if "service_disabled" in info["raw_lower"] or "has not been used" in info["raw_lower"] or "disabled" in info["raw_lower"]:
            msg = (
                "سرویس Generative Language API برای پروژه شما فعال نیست یا دسترسی به این مدل مجاز نیست. "
                f"{message}"
            ).strip()
        else:
            msg = f"دسترسی به این مدل یا سرویس مجاز نیست: {message or 'دسترسی رد شد'}"
        return GeminiError(msg, status=403, model=model, detail=detail)

    if status == 404:
        return GeminiError(
            f"مدل انتخاب‌شده پیدا نشد. نام مدل را در تنظیمات بررسی کنید. ({message or 'not found'})",
            status=404, model=model, detail=detail,
        )

    if status >= 500:
        return GeminiError(
            f"سرور Gemini موقتاً خطا داد ({status}). کمی بعد دوباره تلاش می‌شود.",
            status=status, transient=True, retry_delay=2.5, model=model, detail=detail,
        )

    return GeminiError(
        f"خطای Gemini ({status}): {message or 'خطای نامشخص'}",
        status=status, model=model, detail=detail,
    )


def _extract_text_from_response(data: dict) -> str:
    candidates = data.get("candidates") or []
    if not candidates:
        feedback = data.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise GeminiError("پاسخ توسط فیلتر ایمنی Gemini مسدود شد.")
        return ""
    cand = candidates[0]
    finish = cand.get("finishReason")
    parts = ((cand.get("content") or {}).get("parts")) or []
    texts = []
    for part in parts:
        if part.get("thought"):
            continue
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
    text = "".join(texts)
    if not text and finish == "SAFETY":
        raise GeminiError("پاسخ به دلیل مسائل ایمنی متوقف شد.")
    return text


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        timeout: int = 180,
        proxy: str = "",
        base_url: str = "",
        fallback_models: list[str] | None = None,
        on_model_used: Callable[[str], None] | None = None,
    ):
        self.api_key = (api_key or "").strip()
        self.model = _clean_model(model)
        self.timeout = timeout
        self.proxy = (proxy or "").strip()
        self.base_url = (base_url or API_BASE).strip().rstrip("/")
        self.fallback_models = [str(m).replace("models/", "", 1) for m in (fallback_models or []) if str(m).strip()]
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
            raise GeminiError("کلید API تنظیم نشده است. از بخش تنظیمات کلید Gemini خود را وارد کنید.")

    @staticmethod
    def _fallback_priority(model_id: str) -> tuple:
        low = model_id.lower()
        if "flash" in low and "lite" in low:
            rank = 0
        elif "flash" in low and "preview" not in low:
            rank = 1
        elif "flash" in low:
            rank = 2
        elif "pro" in low:
            rank = 4
        else:
            rank = 3
        return (rank, 1 if ("preview" in low or "exp" in low) else 0, model_id)

    def _model_candidates(self) -> list[str]:
        candidates = [self.model]
        discovered = sorted(
            [m for m in self.fallback_models if m != self.model],
            key=self._fallback_priority,
        )
        for m in discovered[:2]:
            if m not in candidates:
                candidates.append(m)
        for m in FALLBACK_MODELS:
            if m not in candidates:
                candidates.append(m)
        return candidates[:4]

    def _opener(self) -> urllib.request.OpenerDirector:
        if not self.proxy:
            return urllib.request.build_opener()
        proxy = self.proxy
        if "://" not in proxy:
            proxy = "http://" + proxy
        if proxy.lower().startswith("socks"):
            # urllib does not support SOCKS natively; most desktop VPN clients
            # expose an HTTP/mixed proxy on localhost instead.
            raise GeminiError(
                "پروکسی SOCKS مستقیم پشتیبانی نمی‌شود. از پورت HTTP/Mixed برنامه VPN استفاده کنید "
                "(مثلاً http://127.0.0.1:7890 یا http://127.0.0.1:10809)."
            )
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)

    def _url(self, model: str, method: str, extra_query: str = "") -> str:
        key = urllib.parse.quote(self.api_key, safe="")
        query = f"key={key}"
        if extra_query:
            query = extra_query + "&" + query
        return f"{self.base_url}/models/{model}:{method}?{query}"

    def _open(self, req: urllib.request.Request, model: str | None):
        try:
            return self._opener().open(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise make_http_error(exc.code, err_body, exc.headers, model=model) from exc
        except GeminiError:
            raise
        except urllib.error.URLError as exc:
            raise GeminiError(
                "اتصال به Gemini برقرار نشد. اتصال اینترنت را بررسی کنید؛ اگر در منطقه محدود هستید "
                "فعال بودن VPN/پروکسی و درست بودن آدرس پروکسی در تنظیمات را بررسی کنید.",
                transient=False,
            ) from exc
        except TimeoutError as exc:
            raise GeminiError("درخواست به Gemini بیش از حد طول کشید. دوباره تلاش کنید.",
                              transient=True, retry_delay=2.0) from exc

    def _generate_once(
        self,
        model: str,
        contents: list[dict],
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
        response_mime_type: str | None,
        response_schema: dict | None,
    ) -> str:
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
        if response_mime_type:
            payload["generationConfig"]["responseMimeType"] = response_mime_type
        if response_schema:
            payload["generationConfig"]["responseSchema"] = response_schema
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._url(model, "generateContent"),
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._open(req, model) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ نامعتبر از سرور Gemini دریافت شد. دوباره تلاش کنید.") from exc
        return _extract_text_from_response(parsed)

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
        models = self._model_candidates()
        last_error: GeminiError | None = None
        for idx, model in enumerate(models):
            retries_left = 1
            while True:
                try:
                    text = self._generate_once(
                        model, contents, system_prompt, temperature, max_tokens,
                        response_mime_type, response_schema,
                    )
                    self._mark_used(model)
                    return text
                except GeminiError as exc:
                    last_error = exc
                    if (exc.rate_limited or exc.transient) and retries_left > 0:
                        wait = exc.retry_delay if exc.retry_delay is not None else (2.0 if exc.transient else None)
                        if wait is not None and wait <= max_retry_wait:
                            time.sleep(max(0.5, wait) + 0.3)
                            retries_left -= 1
                            continue
                    can_fallback = (
                        idx + 1 < len(models)
                        and not exc.region_blocked
                        and (exc.rate_limited or exc.transient or exc.status in (403, 404, 500, 502, 503, 504))
                    )
                    if can_fallback:
                        break
                    raise
        if last_error:
            raise last_error
        raise GeminiError("درخواست به Gemini ناموفق بود.")

    def _stream_once(
        self,
        model: str,
        contents: list[dict],
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
    ) -> Iterator[str]:
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._url(model, "streamGenerateContent", extra_query="alt=sse"),
            data=data,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        try:
            with self._open(req, model) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    payload_str = line[len("data:"):].strip()
                    if payload_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error"):
                        err = chunk["error"]
                        fake_body = json.dumps({"error": err}, ensure_ascii=False)
                        raise make_http_error(int(err.get("code") or 500), fake_body, None, model=model)
                    text = _extract_text_from_response(chunk)
                    if text:
                        yield text
        except (GeminiError, GeneratorExit):
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise GeminiError("ارتباط با Gemini در میانه پاسخ قطع شد. دوباره تلاش کنید.",
                              transient=True, retry_delay=2.0) from exc

    @staticmethod
    def _wait_with_status(delay: float, on_status: Callable[[str], None] | None) -> None:
        if on_status is None:
            time.sleep(delay)
            return
        end = time.monotonic() + delay
        last_second = None
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            seconds = max(1, int(math.ceil(remaining)))
            if seconds != last_second:
                on_status(f"کمی شلوغ شده؛ تا {seconds} ثانیه دیگر دوباره تلاش می‌کنم…")
                last_second = seconds
            time.sleep(min(1.0, max(0.05, remaining)))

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
        models = self._model_candidates()
        last_error: GeminiError | None = None
        for idx, model in enumerate(models):
            retries_left = 1
            while True:
                try:
                    for piece in self._stream_once(model, contents, system_prompt, temperature, max_tokens):
                        yield piece
                    self._mark_used(model)
                    return
                except GeminiError as exc:
                    last_error = exc
                    if (exc.rate_limited or exc.transient) and retries_left > 0:
                        wait = exc.retry_delay if exc.retry_delay is not None else (2.0 if exc.transient else None)
                        if wait is not None and wait <= max_retry_wait:
                            if on_status:
                                on_status("کمی شلوغ شده؛ چند لحظه صبر می‌کنم و دوباره تلاش می‌کنم…")
                            self._wait_with_status(max(0.5, wait), on_status)
                            retries_left -= 1
                            continue
                    can_fallback = (
                        idx + 1 < len(models)
                        and not exc.region_blocked
                        and (exc.rate_limited or exc.transient or exc.status in (403, 404, 500, 502, 503, 504))
                    )
                    if can_fallback:
                        break
                    raise
        if last_error:
            raise last_error
        raise GeminiError("درخواست به Gemini ناموفق بود.")

    def generate_json(self, system_prompt: str, user_prompt: str, schema: dict) -> object:
        contents = [{"role": "user", "parts": [{"text": user_prompt}]}]
        text = self.generate_content(
            contents,
            system_prompt=system_prompt,
            temperature=0.45,
            max_tokens=8192,
            response_mime_type="application/json",
            response_schema=schema,
        )
        cleaned = text.strip()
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
        raise GeminiError("خروجی JSON مدل قابل خواندن نبود. دوباره تلاش کنید.")

    def synthesize_speech(self, text: str, voice: str = "Kore",
                          model: str = "gemini-2.5-flash-preview-tts") -> tuple[bytes, str]:
        """Generate speech audio for the given text using a Gemini-compatible TTS model."""
        self._require_key()
        payload = {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice},
                    },
                },
            },
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._url(model, "generateContent"),
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._open(req, model) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiError("پاسخ صوتی نامعتبر از سرور Gemini دریافت شد.") from exc
        for cand in parsed.get("candidates") or []:
            for part in ((cand.get("content") or {}).get("parts") or []):
                inline = part.get("inlineData") or part.get("inline_data")
                if isinstance(inline, dict) and inline.get("data"):
                    try:
                        audio = base64.b64decode(inline["data"])
                    except Exception as exc:
                        raise GeminiError("صدای دریافتی از Gemini قابل رمزگشایی نیست.") from exc
                    mime = str(inline.get("mimeType") or inline.get("mime_type") or "audio/L16;rate=24000")
                    return audio, mime
        raise GeminiError("پاسخ صوتی از Gemini دریافت نشد. ممکن است این مدل با کلید تو در دسترس نباشد.")

    def _list_raw_model_items(self) -> list[dict]:
        """Return all raw model entries visible to this API key."""
        self._require_key()
        key = urllib.parse.quote(self.api_key, safe="")
        items: list[dict] = []
        page_token = None
        for _ in range(5):
            url = f"{self.base_url}/models?key={key}&pageSize=1000"
            if page_token:
                url += "&pageToken=" + urllib.parse.quote(str(page_token), safe="")
            req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
            with self._open(req, None) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                raise GeminiError("پاسخ لیست مدل‌ها از سرور Gemini قابل خواندن نبود.") from exc
            for item in data.get("models") or []:
                if isinstance(item, dict):
                    items.append(item)
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return items

    def list_models(self) -> list[dict]:
        """Return models available to this API key that support generateContent."""
        items = self._list_raw_model_items()
        models: list[dict] = []
        seen: set[str] = set()
        for item in items:
            methods = item.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = str(item.get("name") or "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            if not name or name in seen:
                continue
            seen.add(name)
            models.append({
                "id": name,
                "display_name": str(item.get("displayName") or name),
            })
        excluded = ("embedding", "aqa", "imagen", "veo", "tts", "audio", "robotics", "computer-use")
        filtered = [m for m in models if not any(k in m["id"].lower() for k in excluded)]
        result = filtered or models
        result.sort(key=lambda m: self._fallback_priority(m["id"]))
        return result

    def list_tts_models(self) -> list[str]:
        """Return speech-synthesis models available to this API key."""
        items = self._list_raw_model_items()
        found: list[str] = []
        seen: set[str] = set()
        for item in items:
            methods = item.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = str(item.get("name") or "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            low = name.lower()
            if not name or name in seen or "tts" not in low:
                continue
            seen.add(name)
            found.append(name)
        found.sort(key=lambda m: (0 if "flash" in m.lower() else 1, 0 if "preview" not in m.lower() else 1, m))
        return found

    def transcribe_image(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        """Transcribe text from an image (used for OCR of scanned PDF pages)."""
        self._require_key()
        b64 = base64.b64encode(image_bytes).decode("ascii")
        contents = [{
            "role": "user",
            "parts": [
                {"inline_data": {"mime_type": mime_type, "data": b64}},
                {"text": OCR_PROMPT},
            ],
        }]
        text = self.generate_content(
            contents,
            system_prompt=OCR_SYSTEM,
            temperature=0.0,
            max_tokens=8192,
            max_retry_wait=20.0,
        )
        return text.strip()

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str = "audio/wav",
                         language: str = "fa") -> str:
        """Transcribe a short spoken question (used by the voice chat mode)."""
        self._require_key()
        b64 = base64.b64encode(audio_bytes).decode("ascii")
        lang_name = "فارسی" if str(language or "").lower().startswith("fa") else str(language or "")
        prompt = (
            f"این یک قطعه صدای کوتاه از یک پرسش یا صحبت {lang_name} است. "
            "فقط متن دقیق گفته‌شده را به همان زبان بنویس؛ بدون توضیح، بدون ترجمه، "
            "بدون علامت نقل‌قول و بدون اضافه‌کردن چیزی از خودت. "
            "اگر بخشی نامفهوم بود همان را حذف کن."
        )
        contents = [{
            "role": "user",
            "parts": [
                {"inline_data": {"mime_type": mime_type or "audio/wav", "data": b64}},
                {"text": prompt},
            ],
        }]
        text = self.generate_content(
            contents,
            system_prompt="تو یک رونویس‌گر دقیق گفتار هستی. فقط متن شنیده‌شده را بنویس.",
            temperature=0.0,
            max_tokens=2048,
            max_retry_wait=20.0,
        )
        return text.strip()

    def test_connection(self) -> str:
        contents = [{"role": "user", "parts": [{"text": "فقط بنویس: سلام"}]}]
        return self.generate_content(contents, temperature=0.0, max_tokens=32)


def history_to_contents(messages: Iterable[dict]) -> list[dict]:
    contents = []
    for msg in messages:
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if not content or role not in ("user", "assistant"):
            continue
        contents.append({
            "role": "user" if role == "user" else "model",
            "parts": [{"text": content}],
        })
    return contents
