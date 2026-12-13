"""Official Pancake (pages.fm) & Pancake POS (pos.pages.fm) REST API Client."""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    PANCAKE_POS_API_V1,
    PANCAKE_PUBLIC_API_V1,
    PANCAKE_PUBLIC_API_V2,
    PANCAKE_USER_API_BASE,
)
from .db import Database
from .phone_utils import extract_vn_phones, normalize_vn_phone


class PancakeAPIError(RuntimeError):
    def __init__(self, message: str, status_code: Optional[int] = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


def parse_timestamp(val: Any) -> Tuple[str, int]:
    """Parse ISO string or unix timestamp (seconds/ms) into (iso_utc, unix_seconds)."""
    if val is None or val == "":
        return "", 0
    if isinstance(val, (int, float)):
        ts = int(val / 1000) if val > 10_000_000_000 else int(val)
        iso = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso, ts
    s = str(val).strip()
    if s.isdigit():
        return parse_timestamp(int(s))
    # Normalize ISO strings like 2026-05-01T10:20:30.123456Z or without timezone
    cleaned = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())
        iso = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso, ts
    except ValueError:
        return s, 0


class PancakeClient:
    def __init__(self, timeout: int = 30):
        self.timeout = timeout

    def _request(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        retries: int = 2,
    ) -> Any:
        if params:
            clean_params = {k: v for k, v in params.items() if v is not None and v != ""}
            query = urllib.parse.urlencode(clean_params)
            sep = "&" if "?" in url else "?"
            full_url = f"{url}{sep}{query}"
        else:
            full_url = url

        data = None
        headers = {"Accept": "application/json", "User-Agent": "PancakeAIChatbot/1.0"}
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        last_err: Optional[Exception] = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(full_url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    if not raw.strip():
                        return {}
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get("success") is False:
                        msg = parsed.get("message") or parsed.get("error") or "Pancake API trả về success=false"
                        raise PancakeAPIError(str(msg), status_code=resp.status, payload=parsed)
                    return parsed
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                try:
                    parsed_err = json.loads(body) if body else {}
                except Exception:
                    parsed_err = {"raw": body[:500]}
                msg = (
                    parsed_err.get("message")
                    or parsed_err.get("error")
                    or f"HTTP {e.code}: {body[:240]}"
                )
                if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(1.0 * (attempt + 1))
                    last_err = PancakeAPIError(msg, status_code=e.code, payload=parsed_err)
                    continue
                raise PancakeAPIError(msg, status_code=e.code, payload=parsed_err) from e
            except urllib.error.URLError as e:
                last_err = PancakeAPIError(f"Không kết nối được tới Pancake API: {e.reason}")
                if attempt < retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise last_err from e
        if last_err:
            raise last_err
        return {}

    # ---------- Account / Pages ----------
    def list_pages(self, user_access_token: str) -> List[Dict[str, Any]]:
        """List activated pages using User Access Token."""
        resp = self._request(
            "GET",
            f"{PANCAKE_USER_API_BASE}/pages",
            params={"access_token": user_access_token},
        )
        raw_pages: List[Dict[str, Any]] = []
        if isinstance(resp, dict):
            cat = resp.get("categorized") or {}
            if isinstance(cat, dict) and isinstance(cat.get("activated"), list):
                raw_pages = cat["activated"]
            elif isinstance(resp.get("pages"), list):
                raw_pages = resp["pages"]
            elif isinstance(resp.get("data"), list):
                raw_pages = resp["data"]
        elif isinstance(resp, list):
            raw_pages = resp

        pages = []
        for p in raw_pages:
            pid = str(p.get("id") or p.get("page_id") or "")
            if not pid:
                continue
            pages.append(
                {
                    "id": pid,
                    "name": p.get("name") or p.get("username") or f"Page {pid}",
                    "platform": p.get("platform") or p.get("type") or "facebook",
                    "username": p.get("username") or "",
                }
            )
        return pages

    def generate_page_access_token(self, user_access_token: str, page_id: str) -> str:
        """Generate a Page Access Token for a specific page_id."""
        resp = self._request(
            "POST",
            f"{PANCAKE_USER_API_BASE}/pages/{urllib.parse.quote(str(page_id))}/generate_page_access_token",
            params={"access_token": user_access_token},
            json_body={},
        )
        token = (
            resp.get("page_access_token")
            or (resp.get("data") or {}).get("page_access_token")
            or resp.get("access_token")
            or ""
        )
        if not token:
            raise PancakeAPIError("Không nhận được page_access_token từ Pancake.", payload=resp)
        return str(token)

    # ---------- Conversations & Messages ----------
    def fetch_conversations_page(
        self,
        page_id: str,
        page_access_token: str,
        since_ts: Optional[int] = None,
        until_ts: Optional[int] = None,
        last_conversation_id: Optional[str] = None,
        has_phone_filter: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "page_access_token": page_access_token,
            "order_by": "updated_at",
        }
        if since_ts:
            params["since"] = int(since_ts)
        if until_ts:
            params["until"] = int(until_ts)
        if last_conversation_id:
            params["last_conversation_id"] = last_conversation_id
        if has_phone_filter:
            params["has_phone"] = "true"

        # Try v2 first, gracefully fallback to v1 if needed
        url_v2 = f"{PANCAKE_PUBLIC_API_V2}/pages/{urllib.parse.quote(str(page_id))}/conversations"
        url_v1 = f"{PANCAKE_PUBLIC_API_V1}/pages/{urllib.parse.quote(str(page_id))}/conversations"
        try:
            resp = self._request("GET", url_v2, params=params)
        except PancakeAPIError as err:
            if err.status_code in (400, 404, 422):
                resp = self._request("GET", url_v1, params=params)
            else:
                raise

        if isinstance(resp, dict):
            return resp.get("conversations") or resp.get("data") or []
        if isinstance(resp, list):
            return resp
        return []

    def fetch_messages_for_conversation(
        self,
        page_id: str,
        page_access_token: str,
        conversation_id: str,
        max_messages: int = 200,
    ) -> List[Dict[str, Any]]:
        all_msgs: List[Dict[str, Any]] = []
        seen_ids = set()
        current_count = 0

        url = (
            f"{PANCAKE_PUBLIC_API_V1}/pages/{urllib.parse.quote(str(page_id))}"
            f"/conversations/{urllib.parse.quote(str(conversation_id))}/messages"
        )
        while len(all_msgs) < max_messages:
            params: Dict[str, Any] = {"page_access_token": page_access_token}
            if current_count > 0:
                params["current_count"] = current_count
            resp = self._request("GET", url, params=params)
            batch = []
            if isinstance(resp, dict):
                batch = resp.get("messages") or resp.get("data") or []
            elif isinstance(resp, list):
                batch = resp
            if not batch:
                break

            added = 0
            for raw_m in batch:
                mid = str(raw_m.get("id") or f"{conversation_id}_{len(all_msgs)}")
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
                all_msgs.append(self._normalize_message(raw_m, page_id, conversation_id))
                added += 1

            if added == 0 or len(batch) < 15:
                break
            current_count += len(batch)
            time.sleep(0.12)

        all_msgs.sort(key=lambda m: (m["inserted_ts"], m["id"]))
        return all_msgs

    def _normalize_message(
        self, raw_m: Dict[str, Any], page_id: str, conversation_id: str
    ) -> Dict[str, Any]:
        sender = raw_m.get("from") or {}
        sender_id = str(sender.get("id") or raw_m.get("sender_id") or "")
        sender_name = str(sender.get("name") or raw_m.get("sender_name") or "")

        is_shop = (
            sender_id == str(page_id)
            or bool(sender.get("admin_id"))
            or bool(raw_m.get("is_page"))
            or bool(raw_m.get("from_page"))
        )
        text = raw_m.get("original_message") or raw_m.get("message") or ""
        if isinstance(text, dict):
            text = text.get("text") or ""
        # Strip minimal HTML tags if Pancake returns formatted message
        text = re.sub(r"<[^>]+>", " ", str(text)).strip()
        iso, ts = parse_timestamp(raw_m.get("inserted_at") or raw_m.get("created_time"))
        return {
            "id": str(raw_m.get("id") or f"{conversation_id}_{ts}_{abs(hash(text)) % 100000}"),
            "sender_role": "shop" if is_shop else "customer",
            "sender_id": sender_id,
            "sender_name": sender_name or ("Shop" if is_shop else "Khách hàng"),
            "text": text,
            "attachments": raw_m.get("attachments") or [],
            "inserted_at": iso,
            "inserted_ts": ts,
        }

    def _extract_conv_phones_from_meta(self, raw_c: Dict[str, Any]) -> List[str]:
        phones: List[str] = []
        candidates: List[Any] = []
        for key in ("recent_phone_numbers", "phone_numbers"):
            val = raw_c.get(key)
            if isinstance(val, list):
                candidates.extend(val)
        for cust in raw_c.get("customers") or []:
            if isinstance(cust, dict):
                if cust.get("phone_number"):
                    candidates.append(cust["phone_number"])
                if isinstance(cust.get("phone_numbers"), list):
                    candidates.extend(cust["phone_numbers"])
        for item in candidates:
            if isinstance(item, dict):
                item = item.get("phone_number") or item.get("number") or ""
            norm = normalize_vn_phone(str(item))
            if norm and norm not in phones:
                phones.append(norm)
        snippet_phones = extract_vn_phones(str(raw_c.get("snippet") or ""))
        for p in snippet_phones:
            if p not in phones:
                phones.append(p)
        return phones

    def sync_to_database(
        self,
        db: Database,
        page_id: str,
        page_access_token: str,
        since_ts: Optional[int] = None,
        until_ts: Optional[int] = None,
        only_with_phone: bool = True,
        max_conversations: int = 150,
        max_messages_per_conv: int = 120,
    ) -> Dict[str, Any]:
        """Sync conversations & full messages from Pancake into SQLite."""
        synced_convs = 0
        phone_convs = 0
        synced_msgs = 0
        scanned_convs = 0
        last_conv_id: Optional[str] = None
        seen_conv_ids = set()

        while synced_convs < max_conversations:
            # Fetch without hard server-side has_phone first if we want regex backup,
            # or use server filter when requested and user wants fast targeted sync.
            batch = self.fetch_conversations_page(
                page_id=page_id,
                page_access_token=page_access_token,
                since_ts=since_ts,
                until_ts=until_ts,
                last_conversation_id=last_conv_id,
                has_phone_filter=only_with_phone,
            )
            if not batch:
                break

            reached_older_than_since = False
            for raw_c in batch:
                cid = str(raw_c.get("id") or "")
                if not cid or cid in seen_conv_ids:
                    continue
                seen_conv_ids.add(cid)
                scanned_convs += 1
                last_conv_id = cid

                last_iso, last_ts = parse_timestamp(
                    raw_c.get("updated_at") or raw_c.get("inserted_at")
                )
                if since_ts and last_ts and last_ts < since_ts:
                    reached_older_than_since = True
                    continue
                if until_ts and last_ts and last_ts > until_ts:
                    continue

                meta_phones = self._extract_conv_phones_from_meta(raw_c)
                meta_has_phone = bool(raw_c.get("has_phone")) or bool(meta_phones)

                # Extract customer display info
                from_obj = raw_c.get("from") or {}
                customers = raw_c.get("customers") or []
                first_cust = customers[0] if customers and isinstance(customers[0], dict) else {}
                customer_name = (
                    from_obj.get("name")
                    or first_cust.get("name")
                    or raw_c.get("customer_name")
                    or "Khách hàng"
                )
                customer_id = str(from_obj.get("id") or first_cust.get("id") or "")
                tags = []
                for t in raw_c.get("tags") or []:
                    if isinstance(t, dict):
                        tags.append(str(t.get("text") or t.get("name") or t.get("id") or ""))
                    else:
                        tags.append(str(t))

                # Pull messages so we can verify phone numbers in chat body & feed AI analysis
                messages = self.fetch_messages_for_conversation(
                    page_id=page_id,
                    page_access_token=page_access_token,
                    conversation_id=cid,
                    max_messages=max_messages_per_conv,
                )
                all_phones = list(meta_phones)
                for m in messages:
                    for p in extract_vn_phones(m["text"]):
                        if p not in all_phones:
                            all_phones.append(p)

                has_phone_final = meta_has_phone or bool(all_phones)
                if only_with_phone and not has_phone_final:
                    continue

                db.upsert_conversation(
                    {
                        "id": cid,
                        "page_id": str(page_id),
                        "customer_id": customer_id,
                        "customer_name": customer_name,
                        "type": str(raw_c.get("type") or "INBOX"),
                        "has_phone": has_phone_final,
                        "phones": all_phones,
                        "tags": [t for t in tags if t],
                        "snippet": str(raw_c.get("snippet") or (messages[-1]["text"][:140] if messages else "")),
                        "last_message_at": last_iso or (messages[-1]["inserted_at"] if messages else ""),
                        "last_message_ts": last_ts or (messages[-1]["inserted_ts"] if messages else 0),
                        "message_count": len(messages),
                        "raw": raw_c,
                    }
                )
                db.upsert_messages(cid, messages)
                synced_convs += 1
                synced_msgs += len(messages)
                if has_phone_final:
                    phone_convs += 1

                if synced_convs >= max_conversations:
                    break
                time.sleep(0.1)

            if reached_older_than_since or len(batch) < 15:
                break

        return {
            "scanned_conversations": scanned_convs,
            "synced_conversations": synced_convs,
            "phone_conversations": phone_convs,
            "synced_messages": synced_msgs,
        }

    # ---------- Send Message & Media ----------
    def send_reply_inbox(
        self,
        page_id: str,
        page_access_token: str,
        conversation_id: str,
        message: str,
    ) -> Dict[str, Any]:
        url = (
            f"{PANCAKE_PUBLIC_API_V1}/pages/{urllib.parse.quote(str(page_id))}"
            f"/conversations/{urllib.parse.quote(str(conversation_id))}/messages"
        )
        return self._request(
            "POST",
            url,
            params={"page_access_token": page_access_token},
            json_body={"action": "reply_inbox", "message": message},
        )

    def upload_media_content(
        self,
        page_id: str,
        page_access_token: str,
        file_path: str,
    ) -> Dict[str, Any]:
        """Upload a local video/image to Pancake Page CDN via multipart/form-data to get a reusable content_id."""
        import mimetypes
        import os
        import uuid

        if not os.path.isfile(file_path):
            raise PancakeAPIError(f"Không tìm thấy file media trên ổ đĩa: {file_path}")

        filename = os.path.basename(file_path)
        mime_type, _ = mimetypes.guess_type(filename)
        if not mime_type:
            mime_type = "video/quicktime" if filename.lower().endswith(".mov") else "video/mp4"

        boundary = f"----PancakeAIBoundary{uuid.uuid4().hex}"
        with open(file_path, "rb") as f:
            file_bytes = f.read()

        part_header = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        part_footer = f"\r\n--{boundary}--\r\n".encode("utf-8")
        body = part_header + file_bytes + part_footer

        url = (
            f"{PANCAKE_PUBLIC_API_V1}/pages/{urllib.parse.quote(str(page_id))}/upload_contents"
            f"?page_access_token={urllib.parse.quote(str(page_access_token))}"
        )
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "Accept": "application/json",
                "User-Agent": "PancakeAIChatbot/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw) if raw.strip() else {}
                content_id = (
                    parsed.get("id")
                    or parsed.get("content_id")
                    or (parsed.get("data") or {}).get("id")
                    or (parsed.get("data") or {}).get("content_id")
                    or ""
                )
                if not content_id:
                    raise PancakeAPIError(f"Pancake upload_contents không trả về id: {raw[:240]}", payload=parsed)
                return {
                    "content_id": str(content_id),
                    "content_url": str(parsed.get("content_url") or (parsed.get("data") or {}).get("content_url") or ""),
                    "raw": parsed,
                }
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            raise PancakeAPIError(f"Upload video lên Pancake thất bại (HTTP {e.code}): {err_body[:240]}", status_code=e.code) from e
        except urllib.error.URLError as e:
            raise PancakeAPIError(f"Lỗi mạng khi upload video lên Pancake: {e.reason}") from e

    def send_reply_media(
        self,
        page_id: str,
        page_access_token: str,
        conversation_id: str,
        content_ids: List[str],
    ) -> Dict[str, Any]:
        """Send uploaded media attachments to customer inbox (separate call from text message)."""
        url = (
            f"{PANCAKE_PUBLIC_API_V1}/pages/{urllib.parse.quote(str(page_id))}"
            f"/conversations/{urllib.parse.quote(str(conversation_id))}/messages"
        )
        return self._request(
            "POST",
            url,
            params={"page_access_token": page_access_token},
            json_body={"action": "reply_inbox", "content_ids": list(content_ids)},
        )

    # ---------- Optional Pancake POS Products ----------
    def fetch_pos_products(self, shop_id: str, api_key: str, max_pages: int = 5) -> List[Dict[str, Any]]:
        products: List[Dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            resp = self._request(
                "GET",
                f"{PANCAKE_POS_API_V1}/shops/{urllib.parse.quote(str(shop_id))}/products",
                params={"api_key": api_key, "page": page, "page_size": 50},
            )
            items = resp.get("data") or []
            if not items:
                break
            for item in items:
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                prices = []
                for v in item.get("variations") or []:
                    rp = v.get("retail_price")
                    if isinstance(rp, (int, float)) and rp > 0:
                        prices.append(int(rp))
                products.append(
                    {
                        "name": name,
                        "category": str((item.get("categories") or [{}])[0].get("name", ""))
                        if isinstance(item.get("categories"), list) and item.get("categories")
                        else "",
                        "description": str(item.get("note_product") or ""),
                        "retail_price": max(prices) if prices else None,
                        "is_published": bool(item.get("is_published", True)),
                    }
                )
            if len(items) < 50:
                break
        return products
