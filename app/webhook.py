"""Real-time Pancake Webhook Processor with Human Handover & Deduplication."""

import time
from typing import Any, Dict, Optional

from .chatbot import NegotiationChatbot
from .db import Database
from .pancake_client import PancakeAPIError, PancakeClient, parse_timestamp
from .phone_utils import extract_vn_phones


def parse_pancake_webhook_payload(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize diverse Pancake webhook payload shapes (FB, Zalo, IG, TikTok, v1/v2)."""
    if not isinstance(payload, dict):
        return None

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    conv = data.get("conversation") if isinstance(data.get("conversation"), dict) else {}
    msg = data.get("message") if isinstance(data.get("message"), dict) else {}

    # Some Pancake webhooks send messages array directly
    if not msg and isinstance(data.get("messages"), list) and data["messages"]:
        msg = data["messages"][-1]

    page_id = str(
        payload.get("page_id")
        or data.get("page_id")
        or conv.get("page_id")
        or ""
    )
    conversation_id = str(
        conv.get("id")
        or data.get("conversation_id")
        or payload.get("conversation_id")
        or ""
    )
    if not conversation_id:
        return None

    sender = msg.get("from") or conv.get("from") or {}
    sender_id = str(sender.get("id") or msg.get("sender_id") or "")
    sender_name = str(sender.get("name") or (conv.get("from") or {}).get("name") or "Khách hàng")

    text = msg.get("original_message") or msg.get("message") or data.get("text") or ""
    if isinstance(text, dict):
        text = text.get("text") or ""
    text = str(text).strip()

    is_shop = (
        (bool(page_id) and sender_id == page_id)
        or bool(sender.get("admin_id"))
        or bool(msg.get("is_page"))
        or bool(msg.get("from_page"))
        or str(msg.get("sender_role") or "").lower() in ("shop", "admin", "page")
    )

    msg_id = str(msg.get("id") or data.get("message_id") or f"wh_{conversation_id}_{int(time.time() * 1000)}")
    iso, ts = parse_timestamp(msg.get("inserted_at") or msg.get("created_time") or int(time.time()))

    page_cust = conv.get("page_customer") or data.get("page_customer") or {}
    pancake_gender = str(page_cust.get("gender") or (conv.get("from") or {}).get("gender") or "")

    return {
        "event_type": str(payload.get("event_type") or data.get("event_type") or "messaging"),
        "page_id": page_id,
        "conversation_id": conversation_id,
        "customer_id": str((conv.get("from") or {}).get("id") or ("" if is_shop else sender_id)),
        "customer_name": str((conv.get("from") or {}).get("name") or ("Khách hàng" if is_shop else sender_name)),
        "pancake_gender": pancake_gender,
        "message_id": msg_id,
        "sender_role": "shop" if is_shop else "customer",
        "sender_id": sender_id,
        "sender_name": sender_name,
        "text": text,
        "inserted_at": iso,
        "inserted_ts": ts,
    }


class PancakeWebhookProcessor:
    def __init__(self, db: Database, pancake_client: Optional[PancakeClient] = None):
        self.db = db
        self.pancake = pancake_client or PancakeClient()
        self.chatbot = NegotiationChatbot(db)

    def handle_event(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        event = parse_pancake_webhook_payload(payload)
        if not event:
            return {"ok": True, "action": "ignored", "reason": "Payload không phải sự kiện tin nhắn hội thoại."}

        cid = event["conversation_id"]
        mid = event["message_id"]
        text = event["text"]

        if not self.db.mark_webhook_processed(mid, cid):
            return {"ok": True, "action": "duplicate_ignored", "message_id": mid}

        settings = self.db.get_settings()
        page_id = event["page_id"] or settings.get("pancake_page_id", "")
        handover_minutes = int(settings.get("handover_minutes") or "60")

        # Ensure conversation exists in DB
        existing_conv = self.db.get_conversation(cid)
        phones = list(existing_conv.get("phones", [])) if existing_conv else []
        new_phones = extract_vn_phones(text)
        for p in new_phones:
            if p not in phones:
                phones.append(p)

        self.db.upsert_conversation(
            {
                "id": cid,
                "page_id": page_id,
                "customer_id": event["customer_id"],
                "customer_name": event["customer_name"],
                "type": "INBOX",
                "has_phone": bool(phones),
                "phones": phones,
                "tags": existing_conv.get("tags", []) if existing_conv else [],
                "snippet": text[:140],
                "last_message_at": event["inserted_at"],
                "last_message_ts": event["inserted_ts"],
                "message_count": (existing_conv["message_count"] if existing_conv else 0) + 1,
                "raw": payload,
            }
        )

        # Case 1: Message sent by SHOP/PAGE -> distinguish Bot echo vs Human Staff intervention!
        if event["sender_role"] == "shop":
            if self.db.is_recent_bot_sent_message(cid, text, mid):
                return {"ok": True, "action": "bot_echo_ignored", "conversation_id": cid}

            # Genuine human agent replied -> activate Human Handover!
            self.db.upsert_messages(
                cid,
                [
                    {
                        "id": mid,
                        "sender_role": "shop",
                        "sender_id": event["sender_id"],
                        "sender_name": event["sender_name"] or "Nhân viên",
                        "text": text,
                        "attachments": [],
                        "inserted_at": event["inserted_at"],
                        "inserted_ts": event["inserted_ts"],
                    }
                ],
            )
            self.db.set_bot_pause(cid, minutes=handover_minutes, manual_override=True)
            self.db.add_bot_log(
                source="handover",
                conversation_id=cid,
                customer_message=f"[Nhân viên {event['sender_name']} nhắn tay]: {text}",
                bot_reply=f"Tự động tạm dừng AI Chatbot cho hội thoại này trong {handover_minutes} phút.",
                meta={"handover_minutes": handover_minutes},
            )
            return {
                "ok": True,
                "action": "human_handover_paused",
                "conversation_id": cid,
                "paused_minutes": handover_minutes,
            }

        # Case 2: Message from CUSTOMER
        if not text:
            return {"ok": True, "action": "empty_message_ignored", "conversation_id": cid}

        # Read history BEFORE appending current message
        conv_detail = self.db.get_conversation(cid)
        history = [
            {
                "role": "model" if m["sender_role"] in ("shop", "bot") else "user",
                "text": m["text"],
            }
            for m in (conv_detail.get("messages") or [])
        ]

        self.db.upsert_messages(
            cid,
            [
                {
                    "id": mid,
                    "sender_role": "customer",
                    "sender_id": event["sender_id"],
                    "sender_name": event["sender_name"],
                    "text": text,
                    "attachments": [],
                    "inserted_at": event["inserted_at"],
                    "inserted_ts": event["inserted_ts"],
                }
            ],
        )

        # Check if bot is paused due to human handover
        if self.db.is_bot_paused(cid):
            self.db.add_bot_log(
                source="handover",
                conversation_id=cid,
                customer_message=text,
                bot_reply="[Bot đang tạm dừng do nhân viên đã tiếp nhận hội thoại]",
                meta={"skipped": True},
            )
            return {"ok": True, "action": "paused_by_human_handover", "conversation_id": cid}

        # Generate AI reply (with per-conversation video deduplication)
        already_sent_videos = self.db.get_sent_video_keys(cid)
        result = self.chatbot.reply(
            history=history,
            customer_message=text,
            customer_name=event["customer_name"],
            conversation_id=cid,
            pancake_gender=event.get("pancake_gender") or None,
            already_sent_video_keys=already_sent_videos,
        )
        reply_text = result["reply"]
        videos_to_send = result.get("videos_to_send") or []
        bot_mode = settings.get("bot_mode", "sandbox")

        # If customer just sent phone number & setting enabled, pause bot after sending confirmation
        should_pause_after_phone = bool(result["phones_captured"]) and settings.get("handover_on_phone_captured") == "1"

        if bot_mode == "auto":
            page_token = settings.get("pancake_page_token", "").strip()
            sent_ok = False
            send_error = ""
            sent_msg_id = ""
            sent_videos_info = []
            video_errors = []
            if page_id and page_token:
                try:
                    resp = self.pancake.send_reply_inbox(page_id, page_token, cid, reply_text)
                    sent_ok = True
                    sent_msg_id = str((resp.get("data") or {}).get("id") or resp.get("id") or "")
                    self.db.record_bot_sent_message(cid, reply_text, sent_msg_id)
                except PancakeAPIError as e:
                    send_error = str(e)

                # Send matched real product video(s) right after text reply
                if sent_ok and videos_to_send:
                    for v in videos_to_send:
                        try:
                            content_id = v.get("pancake_content_id") or ""
                            if not content_id:
                                up = self.pancake.upload_media_content(page_id, page_token, v["file_path"])
                                content_id = up["content_id"]
                                self.db.cache_video_pancake_id(v["product_id"], v["file_path"], content_id)
                            v_resp = self.pancake.send_reply_media(page_id, page_token, cid, [content_id])
                            v_mid = str((v_resp.get("data") or {}).get("id") or v_resp.get("id") or "")
                            self.db.record_bot_sent_message(cid, "", v_mid)
                            self.db.record_bot_sent_video(cid, v["video_key"])
                            sent_videos_info.append({"label": v["label"], "content_id": content_id})
                        except PancakeAPIError as ve:
                            video_errors.append(f"{v['label']}: {ve}")
            else:
                send_error = "Chưa cấu hình page_id hoặc page_access_token để gửi tin nhắn thật lên Pancake."

            if sent_ok:
                now_ts = int(time.time())
                self.db.upsert_messages(
                    cid,
                    [
                        {
                            "id": sent_msg_id or f"bot_{cid}_{now_ts}",
                            "sender_role": "bot",
                            "sender_id": page_id,
                            "sender_name": "AI Chatbot",
                            "text": reply_text,
                            "attachments": [{"type": "video", "label": sv["label"]} for sv in sent_videos_info],
                            "inserted_at": event["inserted_at"],
                            "inserted_ts": now_ts,
                        }
                    ],
                )
            if should_pause_after_phone:
                self.db.set_bot_pause(cid, minutes=handover_minutes, manual_override=False)

            self.db.add_bot_log(
                source="webhook_auto",
                conversation_id=cid,
                customer_message=text,
                bot_reply=reply_text,
                meta={
                    "sent_to_pancake": sent_ok,
                    "send_error": send_error,
                    "sent_videos": sent_videos_info,
                    "video_errors": video_errors,
                    "tier": result["negotiation_tier"],
                    "guardrail_triggered": result["guardrail_triggered"],
                    "phones_captured": result["phones_captured"],
                    "handover_after_phone": should_pause_after_phone,
                },
            )
            return {
                "ok": True,
                "action": "replied_auto" if sent_ok else "auto_send_failed",
                "sent_to_pancake": sent_ok,
                "send_error": send_error,
                "sent_videos": sent_videos_info,
                "video_errors": video_errors,
                "reply": reply_text,
                "meta": result,
            }

        # Copilot or Sandbox mode: generate & log without sending to Pancake customer
        log_source = "webhook_copilot" if bot_mode == "copilot" else "sandbox"
        self.db.add_bot_log(
            source=log_source,
            conversation_id=cid,
            customer_message=text,
            bot_reply=reply_text,
            meta={
                "bot_mode": bot_mode,
                "sent_to_pancake": False,
                "tier": result["negotiation_tier"],
                "guardrail_triggered": result["guardrail_triggered"],
                "phones_captured": result["phones_captured"],
            },
        )
        return {
            "ok": True,
            "action": f"suggested_in_{bot_mode}_mode",
            "sent_to_pancake": False,
            "reply": reply_text,
            "meta": result,
        }
