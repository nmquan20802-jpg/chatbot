"""Zero-dependency Google Gemini REST API client (v1beta)."""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from .config import DEFAULT_GEMINI_MODEL, GEMINI_API_BASE


class GeminiAPIError(RuntimeError):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class GeminiClient:
    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_MODEL, timeout: int = 90):
        self.api_key = (api_key or "").strip()
        self.model = (model or DEFAULT_GEMINI_MODEL).strip()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate_content(
        self,
        contents: List[Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        json_mode: bool = False,
        max_output_tokens: int = 8192,
        retries: int = 2,
    ) -> str:
        if not self.api_key:
            raise GeminiAPIError("Chưa cấu hình Google Gemini API Key.")

        url = (
            f"{GEMINI_API_BASE}/models/{urllib.parse.quote(self.model)}:generateContent"
            f"?key={urllib.parse.quote(self.api_key)}"
        )
        body: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }
        if system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_instruction}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"

        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        last_err: Optional[Exception] = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    parsed = json.loads(raw)
                    candidates = parsed.get("candidates") or []
                    if not candidates:
                        feedback = parsed.get("promptFeedback") or {}
                        raise GeminiAPIError(f"Gemini không trả về câu trả lời: {feedback}")
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    texts = [str(p.get("text") or "") for p in parts if "text" in p]
                    return "".join(texts).strip()
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                try:
                    err_json = json.loads(err_body)
                    msg = (err_json.get("error") or {}).get("message") or err_body[:260]
                except Exception:
                    msg = err_body[:260] or f"HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    last_err = GeminiAPIError(f"Gemini HTTP {e.code}: {msg}", status_code=e.code)
                    continue
                raise GeminiAPIError(f"Gemini HTTP {e.code}: {msg}", status_code=e.code) from e
            except urllib.error.URLError as e:
                last_err = GeminiAPIError(f"Lỗi mạng khi gọi Gemini API: {e.reason}")
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_err from e
        if last_err:
            raise last_err
        return ""

    def generate_json(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
    ) -> Any:
        text = self.generate_content(
            contents=[{"role": "user", "parts": [{"text": prompt}]}],
            system_instruction=system_instruction,
            temperature=temperature,
            json_mode=True,
        )
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            # Try to recover first JSON object/array substring
            m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
            if m:
                return json.loads(m.group(1))
            raise GeminiAPIError(f"Gemini trả về JSON không hợp lệ: {cleaned[:300]}")

    def list_models(self) -> List[Dict[str, Any]]:
        if not self.api_key:
            raise GeminiAPIError("Chưa cấu hình Google Gemini API Key.")
        url = f"{GEMINI_API_BASE}/models?key={urllib.parse.quote(self.api_key)}&pageSize=100"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            raise GeminiAPIError(f"Gemini HTTP {e.code}: {err_body[:240]}", status_code=e.code) from e
        except urllib.error.URLError as e:
            raise GeminiAPIError(f"Lỗi mạng khi tải danh sách model Gemini: {e.reason}") from e

        models = []
        for m in parsed.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            short_id = raw_name.replace("models/", "")
            if "gemini" not in short_id.lower():
                continue
            models.append(
                {
                    "id": short_id,
                    "display_name": str(m.get("displayName") or short_id),
                }
            )
        return models

    def test_connection(self) -> Dict[str, Any]:
        reply = self.generate_content(
            contents=[{"role": "user", "parts": [{"text": "Trả lời ngắn gọn đúng 2 từ: Kết nối OK"}]}],
            temperature=0.0,
            max_output_tokens=64,
        )
        return {"ok": True, "model": self.model, "reply": reply}
