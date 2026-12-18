"""Prosty klient Google Gemini API (REST, bez dodatkowych bibliotek).

Klucz API: https://aistudio.google.com/apikey – wpisywany w ustawieniach programu
albo w zmiennej środowiskowej GEMINI_API_KEY / GOOGLE_API_KEY.
"""

from __future__ import annotations

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-flash-latest"
SUGGESTED_MODELS = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.5-pro", "gemini-flash-lite-latest"]

# transport(method, url, headers, body_bytes|None, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]


class GeminiError(RuntimeError):
    pass


def env_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        raise GeminiError(f"Brak połączenia z Gemini API: {e.reason}") from e
    except TimeoutError as e:
        raise GeminiError("Przekroczono czas oczekiwania na odpowiedź Gemini.") from e


@dataclass
class Image:
    """Obraz dołączany do zapytania."""

    data: bytes
    mime: str = "image/jpeg"

    @classmethod
    def from_pil(cls, img, max_side: int = 2000, quality: int = 85) -> "Image":
        if max(img.size) > max_side:
            f = max_side / max(img.size)
            img = img.resize((round(img.width * f), round(img.height * f)))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        return cls(buf.getvalue(), "image/jpeg")


@dataclass
class GeminiClient:
    api_key: str
    model: str = DEFAULT_MODEL
    timeout: float = 180.0
    retries: int = 2
    transport: Transport = field(default=_urllib_transport, repr=False)

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if not self.api_key:
            raise GeminiError("Brak klucza API Gemini. Wpisz go w ustawieniach modułu AI.")
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        url = f"{API_ROOT}/{path}"
        for attempt in range(self.retries + 1):
            status, raw = self.transport(method, url, headers, body, self.timeout)
            if status in (429, 500, 503, 504) and attempt < self.retries:
                time.sleep(2 * (attempt + 1))
                continue
            break
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            data = {}
        if status != 200:
            raise GeminiError(_error_message(status, data))
        return data

    def list_models(self) -> list[str]:
        """Nazwy modeli obsługujących generateContent."""
        names, token = [], ""
        for _ in range(10):
            data = self._request("GET", "models?pageSize=200" + (f"&pageToken={token}" if token else ""))
            for m in data.get("models", []):
                if "generateContent" in m.get("supportedGenerationMethods", []):
                    names.append(m["name"].removeprefix("models/"))
            token = data.get("nextPageToken", "")
            if not token:
                break
        return names

    def generate(self, prompt: str, images: list[Image] | None = None, system: str | None = None,
                 schema: dict | None = None, temperature: float = 0.2) -> str:
        """Zwraca tekst odpowiedzi (lub JSON jako tekst, gdy podano schema)."""
        parts: list[dict[str, Any]] = []
        for img in images or []:
            parts.append({"inline_data": {"mime_type": img.mime, "data": base64.b64encode(img.data).decode()}})
        parts.append({"text": prompt})
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature},
        }
        if system:
            payload["system_instruction"] = {"parts": [{"text": system}]}
        if schema:
            payload["generationConfig"]["responseMimeType"] = "application/json"
            payload["generationConfig"]["responseSchema"] = schema
        data = self._request("POST", f"models/{self.model}:generateContent", payload)
        return _extract_text(data)

    def generate_json(self, prompt: str, schema: dict, **kw) -> Any:
        text = self.generate(prompt, schema=schema, **kw)
        try:
            return json.loads(_strip_fences(text))
        except ValueError as e:
            raise GeminiError(f"Model zwrócił niepoprawny JSON: {text[:300]}") from e


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def _extract_text(data: dict) -> str:
    cands = data.get("candidates") or []
    if not cands:
        reason = (data.get("promptFeedback") or {}).get("blockReason")
        raise GeminiError(f"Gemini odrzucił zapytanie ({reason})." if reason else "Gemini nie zwrócił odpowiedzi.")
    cand = cands[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        reason = cand.get("finishReason", "")
        if reason == "MAX_TOKENS":
            raise GeminiError("Odpowiedź przekroczyła limit długości – wybierz mniej stron naraz.")
        raise GeminiError(f"Pusta odpowiedź modelu ({reason or 'brak powodu'}).")
    return text


def _error_message(status: int, data: dict) -> str:
    err = data.get("error") or {}
    msg = err.get("message", "")
    if status == 400 and "API key" in msg:
        return "Nieprawidłowy klucz API Gemini."
    if status in (401, 403):
        return f"Brak dostępu do Gemini API (sprawdź klucz). {msg}"
    if status == 404:
        return f"Nie znaleziono modelu – wybierz inny model w ustawieniach. {msg}"
    if status == 429:
        return f"Przekroczono limit zapytań Gemini – spróbuj za chwilę. {msg}"
    return f"Błąd Gemini API ({status}): {msg or 'nieznany błąd'}"
