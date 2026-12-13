"""HTTP Server serving the REST API, Pancake Webhook endpoint, and Admin Dashboard SPA."""

import json
import mimetypes
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .analyzer import ConversationAnalyzer, compile_master_system_prompt, slugify_vi
from .chatbot import NegotiationChatbot
from .config import DEFAULT_HOST, DEFAULT_PORT, STATIC_DIR
from .db import Database
from .demo_data import load_demo_dataset
from .gemini_client import GeminiAPIError, GeminiClient
from .pancake_client import PancakeAPIError, PancakeClient
from .webhook import PancakeWebhookProcessor

VN_TZ = timezone(timedelta(hours=7))


def parse_date_range_vn(date_from: str, date_to: str) -> Tuple[Optional[int], Optional[int]]:
    """Convert YYYY-MM-DD (Vietnam UTC+7) into inclusive (since_ts, until_ts) Unix timestamps."""
    since_ts = None
    until_ts = None
    if date_from:
        try:
            dt = datetime.strptime(date_from.strip(), "%Y-%m-%d").replace(tzinfo=VN_TZ)
            since_ts = int(dt.timestamp())
        except ValueError:
            pass
    if date_to:
        try:
            dt = datetime.strptime(date_to.strip(), "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=VN_TZ
            )
            until_ts = int(dt.timestamp())
        except ValueError:
            pass
    return since_ts, until_ts


class AppContext:
    def __init__(self, db: Optional[Database] = None):
        self.db = db or Database()
        self.pancake = PancakeClient()
        self.analyzer = ConversationAnalyzer(self.db)
        self.chatbot = NegotiationChatbot(self.db)
        self.webhook = PancakeWebhookProcessor(self.db, self.pancake)


def make_handler(ctx: AppContext):
    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Quiet clean access logging
            pass

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_video_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy file video trên ổ đĩa (kiểm tra ổ cứng T7 Shield đã cắm chưa)."})
                return
            file_size = path.stat().st_size
            ext = path.suffix.lower()
            mime = "video/mp4" if ext == ".mp4" else "video/quicktime" if ext == ".mov" else (mimetypes.guess_type(str(path))[0] or "application/octet-stream")

            range_header = self.headers.get("Range")
            if range_header and range_header.startswith("bytes="):
                spec = range_header.replace("bytes=", "").split(",")[0].strip()
                start_s, _, end_s = spec.partition("-")
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else file_size - 1
                start = max(0, min(start, file_size - 1))
                end = max(start, min(end, file_size - 1))
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with path.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(file_size))
            self.end_headers()
            with path.open("rb") as f:
                while True:
                    chunk = f.read(256 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def _send_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy tài nguyên."})
                return
            mime, _ = mimetypes.guess_type(str(path))
            data = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            if not raw.strip():
                return {}
            return json.loads(raw)

        def _masked_settings(self) -> Dict[str, Any]:
            s = dict(ctx.db.get_settings())
            # Keep actual values usable in local single-user app, also include flags
            s["has_gemini_key"] = bool(s.get("gemini_api_key"))
            s["has_pancake_page_token"] = bool(s.get("pancake_page_token"))
            s["has_pancake_user_token"] = bool(s.get("pancake_user_token"))
            return s

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            def qget(name: str, default: str = "") -> str:
                vals = qs.get(name)
                return vals[0] if vals else default

            try:
                if path == "/api/health":
                    return self._send_json(200, {"ok": True, "service": "pancake-ai-chatbot"})

                if path == "/api/dashboard":
                    return self._send_json(
                        200,
                        {
                            "stats": ctx.db.get_dashboard_stats(),
                            "settings": self._masked_settings(),
                            "knowledge": ctx.db.get_knowledge_profile(),
                        },
                    )

                if path == "/api/settings":
                    return self._send_json(200, {"settings": self._masked_settings()})

                if path == "/api/conversations":
                    only_phone = qget("only_with_phone", "true").lower() in ("1", "true", "yes")
                    since_ts, until_ts = parse_date_range_vn(qget("date_from"), qget("date_to"))
                    convs = ctx.db.list_conversations(
                        only_with_phone=only_phone,
                        since_ts=since_ts,
                        until_ts=until_ts,
                        search=qget("search"),
                        limit=int(qget("limit", "200")),
                    )
                    return self._send_json(200, {"conversations": convs, "count": len(convs)})

                m_conv = re.match(r"^/api/conversations/([^/]+)$", path)
                if m_conv:
                    cid = urllib.parse.unquote(m_conv.group(1))
                    conv = ctx.db.get_conversation(cid)
                    if not conv:
                        return self._send_json(404, {"error": "Không tìm thấy hội thoại."})
                    return self._send_json(200, {"conversation": conv})

                if path == "/api/media/video":
                    try:
                        pid = int(qget("product_id", "0"))
                        idx = int(qget("idx", "0"))
                    except ValueError:
                        return self._send_json(400, {"error": "Tham số video không hợp lệ."})
                    prods = ctx.db.list_products()
                    prod = next((p for p in prods if p["id"] == pid), None)
                    if not prod:
                        return self._send_json(404, {"error": "Không tìm thấy sản phẩm."})
                    vids = prod.get("videos") or []
                    if idx < 0 or idx >= len(vids):
                        return self._send_json(404, {"error": "Không tìm thấy video tương ứng."})
                    vpath = Path(str(vids[idx].get("file_path") or ""))
                    return self._send_video_file(vpath)

                if path == "/api/products":
                    status = qget("status") or None
                    prods = ctx.db.list_products(status=status)
                    return self._send_json(200, {"products": prods, "count": len(prods)})

                if path == "/api/knowledge":
                    return self._send_json(
                        200,
                        {
                            "knowledge": ctx.db.get_knowledge_profile(),
                            "templates": ctx.db.list_reply_templates(),
                            "questions": ctx.db.list_ai_questions(),
                        },
                    )

                if path == "/api/templates":
                    return self._send_json(200, {"templates": ctx.db.list_reply_templates()})

                if path == "/api/questions":
                    return self._send_json(200, {"questions": ctx.db.list_ai_questions()})

                if path == "/api/logs":
                    logs = ctx.db.list_bot_logs(limit=int(qget("limit", "80")))
                    return self._send_json(200, {"logs": logs})

                if path == "/webhook/pancake":
                    # Support webhook challenge / ping verification
                    challenge = qget("hub.challenge") or qget("challenge") or "pancake-ai-webhook-ok"
                    body = challenge.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                # Static SPA files
                if path in ("/", "/index.html"):
                    return self._send_file(STATIC_DIR / "index.html")
                rel = path.lstrip("/")
                if ".." not in rel:
                    candidate = STATIC_DIR / rel
                    if candidate.exists() and candidate.is_file():
                        return self._send_file(candidate)
                return self._send_file(STATIC_DIR / "index.html")
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
            except json.JSONDecodeError:
                return self._send_json(400, {"error": "JSON body không hợp lệ."})

            try:
                if path == "/api/settings":
                    updated = ctx.db.update_settings(body)
                    # Recompile prompt if shop_name / negotiation_style changed
                    compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "settings": self._masked_settings()})

                if path == "/api/pancake/pages":
                    token = (body.get("user_access_token") or ctx.db.get_settings().get("pancake_user_token") or "").strip()
                    if not token:
                        return self._send_json(400, {"error": "Vui lòng nhập Pancake User Access Token trước."})
                    pages = ctx.pancake.list_pages(token)
                    return self._send_json(200, {"ok": True, "pages": pages})

                if path == "/api/pancake/generate-page-token":
                    user_token = (body.get("user_access_token") or ctx.db.get_settings().get("pancake_user_token") or "").strip()
                    page_id = str(body.get("page_id") or "").strip()
                    page_name = str(body.get("page_name") or "").strip()
                    if not user_token or not page_id:
                        return self._send_json(400, {"error": "Cần có User Access Token và Page ID."})
                    page_token = ctx.pancake.generate_page_access_token(user_token, page_id)
                    ctx.db.update_settings(
                        {
                            "pancake_user_token": user_token,
                            "pancake_page_id": page_id,
                            "pancake_page_name": page_name,
                            "pancake_page_token": page_token,
                        }
                    )
                    return self._send_json(
                        200,
                        {"ok": True, "page_id": page_id, "page_access_token": page_token},
                    )

                if path == "/api/gemini/models":
                    s = ctx.db.get_settings()
                    key = (body.get("gemini_api_key") or s.get("gemini_api_key") or "").strip()
                    models = GeminiClient(key).list_models()
                    return self._send_json(200, {"ok": True, "models": models})

                if path == "/api/gemini/test":
                    s = ctx.db.get_settings()
                    key = (body.get("gemini_api_key") or s.get("gemini_api_key") or "").strip()
                    model = (body.get("gemini_model") or s.get("gemini_model") or "gemini-3.5-flash-lite").strip()
                    res = GeminiClient(key, model).test_connection()
                    return self._send_json(200, res)

                if path == "/api/demo/load":
                    summary = load_demo_dataset(ctx.db)
                    return self._send_json(200, {"ok": True, **summary})

                if path == "/api/data/clear":
                    ctx.db.clear_synced_data()
                    return self._send_json(200, {"ok": True})

                if path == "/api/sync":
                    s = ctx.db.get_settings()
                    page_id = (body.get("page_id") or s.get("pancake_page_id") or "").strip()
                    page_token = (body.get("page_access_token") or s.get("pancake_page_token") or "").strip()
                    if not page_id or not page_token:
                        return self._send_json(
                            400,
                            {
                                "error": "Chưa có Pancake Page ID hoặc Page Access Token. Vui lòng nhập ở tab Kết nối hoặc bấm 'Nạp dữ liệu mẫu Demo' để trải nghiệm ngay."
                            },
                        )
                    since_ts, until_ts = parse_date_range_vn(
                        str(body.get("date_from") or ""), str(body.get("date_to") or "")
                    )
                    only_phone = bool(body.get("only_with_phone", True))
                    max_convs = int(body.get("max_conversations") or 120)
                    result = ctx.pancake.sync_to_database(
                        db=ctx.db,
                        page_id=page_id,
                        page_access_token=page_token,
                        since_ts=since_ts,
                        until_ts=until_ts,
                        only_with_phone=only_phone,
                        max_conversations=max_convs,
                    )
                    return self._send_json(200, {"ok": True, **result})

                if path == "/api/analyze":
                    date_from = str(body.get("date_from") or "")
                    date_to = str(body.get("date_to") or "")
                    since_ts, until_ts = parse_date_range_vn(date_from, date_to)
                    only_phone = bool(body.get("only_with_phone", True))

                    # Optionally fetch Pancake POS products if configured
                    pos_products = None
                    s = ctx.db.get_settings()
                    if s.get("pancake_pos_shop_id") and s.get("pancake_pos_api_key"):
                        try:
                            pos_products = ctx.pancake.fetch_pos_products(
                                s["pancake_pos_shop_id"], s["pancake_pos_api_key"]
                            )
                        except PancakeAPIError:
                            pos_products = None

                    result = ctx.analyzer.analyze(
                        since_ts=since_ts,
                        until_ts=until_ts,
                        only_with_phone=only_phone,
                        date_from_label=date_from,
                        date_to_label=date_to,
                        pos_products=pos_products,
                    )
                    status = 200 if result.get("ok") else 400
                    return self._send_json(status, result)

                if path == "/api/products/merge":
                    src_id = int(body.get("source_id") or 0)
                    tgt_id = int(body.get("target_id") or 0)
                    merged = ctx.db.merge_products(src_id, tgt_id)
                    if not merged:
                        return self._send_json(400, {"error": "Không thể gộp hai sản phẩm này."})
                    compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "product": merged})

                if path == "/api/products":
                    name = str(body.get("name") or "").strip()
                    if not name:
                        return self._send_json(400, {"error": "Tên sản phẩm không được để trống."})
                    prod = ctx.db.upsert_product(
                        {
                            "slug": slugify_vi(name),
                            "name": name,
                            "aliases": body.get("aliases") or [],
                            "category": body.get("category") or "",
                            "description": body.get("description") or "",
                            "source": "manual",
                            "status": body.get("status") or "active",
                            "ask_price": body.get("ask_price"),
                            "soft_discount_price": body.get("soft_discount_price"),
                            "floor_price": body.get("floor_price"),
                            "negotiation_notes": body.get("negotiation_notes") or "",
                            "owner_confirmed": True,
                        }
                    )
                    compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "product": prod})

                if path == "/api/templates":
                    shortcut = str(body.get("shortcut") or "").strip()
                    if not shortcut:
                        return self._send_json(400, {"error": "Cần nhập mã phím tắt mẫu (vd /aa, /ac, /qa)."})
                    tpl = ctx.db.upsert_reply_template(body)
                    prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "template": tpl, "system_prompt": prompt})

                if path == "/api/questions":
                    q_text = str(body.get("question") or "").strip()
                    if not q_text:
                        return self._send_json(400, {"error": "Nội dung câu hỏi/quy tắc không được để trống."})
                    slug = str(body.get("slug") or slugify_vi(q_text)[:55] + "-" + str(int(datetime.now().timestamp())))
                    q_obj = ctx.db.upsert_ai_question(
                        {
                            "slug": slug,
                            "category": body.get("category") or "Góp ý từ Phòng Test",
                            "question": q_text,
                            "evidence": body.get("evidence") or "",
                            "answer": body.get("answer") or "",
                            "status": "answered" if (body.get("answer") or "").strip() else "open",
                        }
                    )
                    prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "question": q_obj, "system_prompt": prompt})

                if path == "/api/knowledge/rebuild-prompt":
                    prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "system_prompt": prompt})

                m_up_vid = re.match(r"^/api/products/(\d+)/videos/upload-pancake$", path)
                if m_up_vid:
                    pid = int(m_up_vid.group(1))
                    s = ctx.db.get_settings()
                    page_id = (s.get("pancake_page_id") or "").strip()
                    page_token = (s.get("pancake_page_token") or "").strip()
                    if not page_id or not page_token:
                        return self._send_json(400, {"error": "Chưa cấu hình Pancake Page ID / Page Access Token."})
                    prod = next((p for p in ctx.db.list_products() if p["id"] == pid), None)
                    if not prod:
                        return self._send_json(404, {"error": "Không tìm thấy sản phẩm."})
                    uploaded = []
                    for v in prod.get("videos") or []:
                        if v.get("pancake_content_id"):
                            uploaded.append({"label": v["label"], "content_id": v["pancake_content_id"], "cached": True})
                            continue
                        up = ctx.pancake.upload_media_content(page_id, page_token, v["file_path"])
                        ctx.db.cache_video_pancake_id(pid, v["file_path"], up["content_id"])
                        uploaded.append({"label": v["label"], "content_id": up["content_id"], "cached": False})
                    return self._send_json(200, {"ok": True, "uploaded": uploaded})

                if path == "/api/sandbox/chat":
                    msg = str(body.get("message") or "").strip()
                    if not msg:
                        return self._send_json(400, {"error": "Tin nhắn không được để trống."})
                    history = body.get("history") or []
                    customer_name = str(body.get("customer_name") or "anh/chị")
                    raw_gender = str(body.get("customer_gender") or "").strip().lower()
                    override_gender = raw_gender if raw_gender in ("male", "female") else None
                    sent_video_keys = body.get("sent_video_keys") or []
                    res = ctx.chatbot.reply(
                        history=history,
                        customer_message=msg,
                        customer_name=customer_name,
                        conversation_id="sandbox_ui",
                        customer_gender=override_gender,
                        already_sent_video_keys=sent_video_keys,
                    )
                    ctx.db.add_bot_log(
                        source="sandbox",
                        conversation_id="sandbox_ui",
                        customer_message=msg,
                        bot_reply=res["reply"],
                        meta={
                            "tier": res["negotiation_tier"],
                            "guardrail_triggered": res["guardrail_triggered"],
                            "phones_captured": res["phones_captured"],
                            "engine": res["engine"],
                        },
                    )
                    return self._send_json(200, {"ok": True, **res})

                m_handover = re.match(r"^/api/conversations/([^/]+)/handover$", path)
                if m_handover:
                    cid = urllib.parse.unquote(m_handover.group(1))
                    action = body.get("action", "resume")
                    if action == "pause":
                        minutes = int(body.get("minutes") or ctx.db.get_settings().get("handover_minutes") or "60")
                        ctx.db.set_bot_pause(cid, minutes=minutes, manual_override=True)
                    else:
                        ctx.db.set_bot_pause(cid, minutes=0, manual_override=False)
                    return self._send_json(200, {"ok": True, "conversation": ctx.db.get_conversation(cid)})

                if path in ("/webhook/pancake", "/api/webhook/simulate"):
                    res = ctx.webhook.handle_event(body)
                    return self._send_json(200, res)

                return self._send_json(404, {"error": f"Không tìm thấy endpoint POST {path}"})
            except (PancakeAPIError, GeminiAPIError) as e:
                return self._send_json(400, {"error": str(e)})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        def do_PUT(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except json.JSONDecodeError:
                return self._send_json(400, {"error": "JSON body không hợp lệ."})

            try:
                m_prod = re.match(r"^/api/products/(\d+)$", path)
                if m_prod:
                    pid = int(m_prod.group(1))
                    updated = ctx.db.update_product_decision(pid, body)
                    if not updated:
                        return self._send_json(404, {"error": "Không tìm thấy sản phẩm."})
                    new_prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(
                        200,
                        {"ok": True, "product": updated, "system_prompt": new_prompt},
                    )

                m_tpl = re.match(r"^/api/templates/(\d+)$", path)
                if m_tpl:
                    tid = int(m_tpl.group(1))
                    updated = ctx.db.update_reply_template(tid, body)
                    if not updated:
                        return self._send_json(404, {"error": "Không tìm thấy mẫu trả lời."})
                    new_prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "template": updated, "system_prompt": new_prompt})

                m_q = re.match(r"^/api/questions/(\d+)$", path)
                if m_q:
                    qid = int(m_q.group(1))
                    updated = ctx.db.answer_ai_question(qid, str(body.get("answer") or ""))
                    if not updated:
                        return self._send_json(404, {"error": "Không tìm thấy câu hỏi."})
                    new_prompt = compile_master_system_prompt(ctx.db)
                    return self._send_json(200, {"ok": True, "question": updated, "system_prompt": new_prompt})

                if path == "/api/knowledge":
                    cur = ctx.db.get_knowledge_profile()
                    cur.update(body)
                    saved = ctx.db.save_knowledge_profile(cur)
                    return self._send_json(200, {"ok": True, "knowledge": saved})

                return self._send_json(404, {"error": f"Không tìm thấy endpoint PUT {path}"})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            m_prod = re.match(r"^/api/products/(\d+)$", path)
            if m_prod:
                pid = int(m_prod.group(1))
                ok = ctx.db.delete_product(pid)
                if ok:
                    compile_master_system_prompt(ctx.db)
                return self._send_json(200 if ok else 404, {"ok": ok})
            m_tpl = re.match(r"^/api/templates/(\d+)$", path)
            if m_tpl:
                ok = ctx.db.delete_reply_template(int(m_tpl.group(1)))
                if ok:
                    compile_master_system_prompt(ctx.db)
                return self._send_json(200 if ok else 404, {"ok": ok})
            m_q = re.match(r"^/api/questions/(\d+)$", path)
            if m_q:
                ok = ctx.db.delete_ai_question(int(m_q.group(1)))
                if ok:
                    compile_master_system_prompt(ctx.db)
                return self._send_json(200 if ok else 404, {"ok": ok})
            return self._send_json(404, {"error": f"Không tìm thấy endpoint DELETE {path}"})

    return RequestHandler


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, db: Optional[Database] = None) -> ThreadingHTTPServer:
    ctx = AppContext(db=db)
    return ThreadingHTTPServer((host, port), make_handler(ctx))
