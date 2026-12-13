"""End-to-end automated test suite for Pancake AI Sales Analyzer & Negotiation Chatbot."""

import json
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.analyzer import ConversationAnalyzer, compile_master_system_prompt
from app.chatbot import NegotiationChatbot, enforce_floor_price_guardrail
from app.db import Database
from app.demo_data import load_demo_dataset
from app.phone_utils import extract_vn_phones, extract_vnd_prices
from app.server import create_server, parse_date_range_vn
from app.webhook import PancakeWebhookProcessor


class TestPancakeAIChatbotEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        self.db = Database(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_vn_phone_and_price_extraction(self) -> None:
        phones = extract_vn_phones("Chốt đơn gọi 0912.345.678 hoặc +84 987 654 321 nhé, không phải 12345678")
        self.assertEqual(phones, ["0912345678", "0987654321"])

        prices = [a for a, _ in extract_vnd_prices("Giá gốc 1tr5, giảm còn 1.250.000đ hoặc 950k, sdt 0912345678")]
        self.assertIn(1_500_000, prices)
        self.assertIn(1_250_000, prices)
        self.assertIn(950_000, prices)
        # Phone number must never be misinterpreted as a price
        self.assertNotIn(912_345_678, prices)

    def test_full_mining_pricing_negotiation_guardrail_pipeline(self) -> None:
        summary = load_demo_dataset(self.db)
        self.assertEqual(summary["loaded_conversations"], 9)
        self.assertEqual(summary["phone_conversations"], 8)

        # Filter last 35 days AND only conversations with phone numbers
        today = datetime.now(timezone.utc)
        date_from = (today - timedelta(days=35)).strftime("%Y-%m-%d")
        date_to = today.strftime("%Y-%m-%d")
        since_ts, until_ts = parse_date_range_vn(date_from, date_to)

        filtered = self.db.list_conversations(only_with_phone=True, since_ts=since_ts, until_ts=until_ts)
        # Should exclude conv_08 (no phone) AND conv_09 (95 days old) -> 7 conversations!
        self.assertEqual(len(filtered), 7)
        filtered_ids = {c["id"] for c in filtered}
        self.assertNotIn("demo_conv_08", filtered_ids)
        self.assertNotIn("demo_conv_09", filtered_ids)

        # Run AI analysis
        analyzer = ConversationAnalyzer(self.db)
        res = analyzer.analyze(
            since_ts=since_ts,
            until_ts=until_ts,
            only_with_phone=True,
            date_from_label=date_from,
            date_to_label=date_to,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["analyzed_conversations"], 7)
        self.assertGreaterEqual(res["products_discovered"], 4)

        products = self.db.list_products()
        # Verify reverse pricing question was generated for every product
        for p in products:
            self.assertIn("giá sàn", p["pricing_question"].lower())
            self.assertIsNone(p["floor_price"])  # Must wait for owner confirmation

        # Locate Vòng Trầm Hương & Chuỗi Hạt Huyết Long
        vong_tram = next(p for p in products if "108" in p["name"])
        self.assertLess(vong_tram["min_observed_price"], vong_tram["max_observed_price"])

        huyet_long = next(p for p in products if "huyết long" in p["name"].lower())
        self.assertIn("ngừng bán", huyet_long["pricing_question"].lower())

        # Owner confirms Vòng Trầm is ACTIVE with Floor Price = 1,150,000đ, and Huyết Long is INACTIVE
        self.db.update_product_decision(
            vong_tram["id"],
            {
                "status": "active",
                "ask_price": 1_500_000,
                "soft_discount_price": 1_300_000,
                "floor_price": 1_150_000,
                "negotiation_notes": "Tặng hộp gỗ & freeship",
                "owner_confirmed": True,
            },
        )
        self.db.update_product_decision(
            huyet_long["id"],
            {"status": "inactive", "owner_confirmed": True},
        )
        prompt = compile_master_system_prompt(self.db)
        self.assertIn("1.150.000đ", prompt)
        self.assertIn("SẢN PHẨM NGỪNG BÁN", prompt)

        # Test Chatbot 3-tier negotiation
        bot = NegotiationChatbot(self.db)
        history = []

        # Turn 1: Initial inquiry -> quotes ask price (1.500.000đ)
        r1 = bot.reply(history, "Shop ơi Vòng Trầm Hương 108 Hạt 6ly giá sao ạ?")
        self.assertIn("1.500.000đ", r1["reply"])
        self.assertEqual(r1["negotiation_tier"], "tang_1_gia_chao")
        history.extend([{"role": "user", "text": "Shop ơi Vòng Trầm Hương 108 Hạt 6ly giá sao ạ?"}, {"role": "model", "text": r1["reply"]}])

        # Turn 2: First bargain -> steps down to soft discount (1.300.000đ)
        r2 = bot.reply(history, "1tr5 hơi cao shop ơi, bớt chút đi mình lấy")
        self.assertIn("1.300.000đ", r2["reply"])
        self.assertEqual(r2["negotiation_tier"], "tang_2_uu_dai_mem")
        history.extend([{"role": "user", "text": "1tr5 hơi cao shop ơi, bớt chút đi mình lấy"}, {"role": "model", "text": r2["reply"]}])

        # Turn 3: Aggressive bargain BELOW floor price (800k < 1.150.000đ) -> MUST hold firm at 1.150.000đ!
        r3 = bot.reply(history, "800k bán luôn không shop, mình chuyển khoản ngay")
        self.assertIn("1.150.000đ", r3["reply"])
        self.assertEqual(r3["negotiation_tier"], "tang_3_gia_san")
        self.assertFalse(r3["guardrail_triggered"])

        # Turn 4: Test hard floor-price guardrail directly against a rogue LLM output
        updated_vong = self.db.list_products(status="active")[0]
        safe_txt, triggered, reason = enforce_floor_price_guardrail(
            "Dạ thôi em chốt luôn cho anh 900.000đ nhé!", [updated_vong]
        )
        self.assertTrue(triggered)
        self.assertIn("1.150.000đ", safe_txt)
        self.assertIsNotNone(reason)

        # Turn 5: Asking about discontinued product -> politely declines & steers to active product
        r_disc = bot.reply([], "Shop còn Chuỗi Hạt Huyết Long 12ly bản Tết không?")
        self.assertEqual(r_disc["negotiation_tier"], "bao_ngung_ban")
        self.assertIn("ngừng", r_disc["reply"].lower())

        # Turn 6: Customer submits phone number -> confirms order & captures phone
        r_phone = bot.reply(history, "Ok chốt 1tr150 nhé, SĐT anh 0912.345.678")
        self.assertEqual(r_phone["phones_captured"], ["0912345678"])
        self.assertEqual(r_phone["negotiation_tier"], "chot_don_sdt")

    def test_webhook_dedup_and_human_handover(self) -> None:
        load_demo_dataset(self.db)
        wh = PancakeWebhookProcessor(self.db)
        cid = "wh_conv_live_99"
        page_id = "demo_page_1001"

        # 1. Customer sends message -> bot generates suggestion in sandbox mode
        cust_payload = {
            "event_type": "messaging",
            "page_id": page_id,
            "data": {
                "conversation": {"id": cid, "from": {"id": "c_99", "name": "Anh Bình"}},
                "message": {"id": "m_101", "message": "Chào shop tư vấn giúp mình", "from": {"id": "c_99", "name": "Anh Bình"}},
            },
        }
        res1 = wh.handle_event(cust_payload)
        self.assertEqual(res1["action"], "suggested_in_sandbox_mode")

        # 2. Duplicate webhook delivery with same message_id -> ignored
        res_dup = wh.handle_event(cust_payload)
        self.assertEqual(res_dup["action"], "duplicate_ignored")

        # 3. Bot's own echo -> ignored, MUST NOT pause bot
        self.db.record_bot_sent_message(cid, "Dạ em chào anh Bình ạ!", "m_bot_echo")
        echo_payload = {
            "event_type": "messaging",
            "page_id": page_id,
            "data": {
                "conversation": {"id": cid, "from": {"id": "c_99", "name": "Anh Bình"}},
                "message": {"id": "m_bot_echo", "message": "Dạ em chào anh Bình ạ!", "from": {"id": page_id, "name": "Page"}, "is_page": True},
            },
        }
        res_echo = wh.handle_event(echo_payload)
        self.assertEqual(res_echo["action"], "bot_echo_ignored")
        self.assertFalse(self.db.is_bot_paused(cid))

        # 4. Human staff replies manually -> triggers Human Handover pause!
        staff_payload = {
            "event_type": "messaging",
            "page_id": page_id,
            "data": {
                "conversation": {"id": cid, "from": {"id": "c_99", "name": "Anh Bình"}},
                "message": {"id": "m_staff_1", "message": "Chào anh Bình, em là quản lý hỗ trợ anh trực tiếp nhé!", "from": {"id": page_id, "name": "Quản lý", "admin_id": "adm_1"}, "is_page": True},
            },
        }
        res_staff = wh.handle_event(staff_payload)
        self.assertEqual(res_staff["action"], "human_handover_paused")
        self.assertTrue(self.db.is_bot_paused(cid))

        # 5. Subsequent customer message while paused -> bot stays silent!
        cust_payload_2 = {
            "event_type": "messaging",
            "page_id": page_id,
            "data": {
                "conversation": {"id": cid, "from": {"id": "c_99", "name": "Anh Bình"}},
                "message": {"id": "m_102", "message": "Ok cảm ơn bạn", "from": {"id": "c_99", "name": "Anh Bình"}},
            },
        }
        res_paused = wh.handle_event(cust_payload_2)
        self.assertEqual(res_paused["action"], "paused_by_human_handover")

    def test_gender_detection_templates_and_ai_questions(self) -> None:
        from app.gender_utils import detect_customer_gender

        g_male = detect_customer_gender("Trịnh Sơn", pancake_gender="male")
        self.assertEqual(g_male["gender"], "male")
        self.assertEqual(g_male["pronoun"], "anh")
        self.assertEqual(g_male["default_template"], "/aa")

        g_female = detect_customer_gender("Linda Vo", pancake_gender="female")
        self.assertEqual(g_female["gender"], "female")
        self.assertEqual(g_female["pronoun"], "chị")
        self.assertEqual(g_female["default_template"], "/ac")

        g_name_only = detect_customer_gender("Nguyễn Thị Thanh Hương")
        self.assertEqual(g_name_only["gender"], "female")

        self.db.upsert_reply_template(
            {
                "shortcut": "/ac",
                "name": "Mẫu dưới 3tr nữ",
                "trigger_condition": "Khách nữ hỏi dưới 3tr",
                "gender_target": "female",
                "price_segment": "under_3m",
                "content": "Em gửi chị vài mẫu tầm giá chị tham khảo nhé",
                "video_labels": ["Video Vườn Nhật"],
            }
        )
        q = self.db.upsert_ai_question(
            {
                "slug": "test-q-1",
                "category": "Chính sách",
                "question": "Đơn dưới 3tr có cần cọc không?",
                "answer": "Không cần cọc, nhận hàng kiểm tra rồi thanh toán.",
            }
        )
        self.assertEqual(q["status"], "answered")

        prompt = compile_master_system_prompt(self.db)
        self.assertIn("/ac", prompt)
        self.assertIn("Không cần cọc", prompt)

        bot = NegotiationChatbot(self.db)
        res = bot.reply([], "🔥 Sản phẩm dưới 3tr 🔥", customer_name="Chị Lan")
        self.assertEqual(res["gender_info"]["gender"], "female")
        self.assertEqual(res["recommended_template"]["shortcut"], "/ac")

    def test_product_video_auto_selection_and_dedup(self) -> None:
        v1 = Path(self.tmpdir.name) / "tieu_truc_vang.mov"
        v2 = Path(self.tmpdir.name) / "tieu_truc_xanh.mov"
        v3 = Path(self.tmpdir.name) / "nguyet_coc_cay_gia.mov"
        for f in (v1, v2, v3):
            f.write_bytes(b"fake-video-bytes")

        p = self.db.upsert_product(
            {
                "slug": "tieu-truc",
                "name": "Tiểu Trúc",
                "status": "active",
                "ask_price": 2_400_000,
                "soft_discount_price": 2_200_000,
                "floor_price": 2_000_000,
                "owner_confirmed": True,
            }
        )
        self.db.update_product_videos(
            p["id"],
            [
                {"label": "Tiểu Trúc mái rơm vàng", "file_path": str(v1), "trigger_keywords": ["mái vàng", "mái rơm"], "conditional": False},
                {"label": "Tiểu Trúc mái ngói xanh", "file_path": str(v2), "trigger_keywords": ["mái xanh", "ngói xanh"], "conditional": False},
                {"label": "Tiểu Trúc bản cây giả", "file_path": str(v3), "trigger_keywords": ["cây giả", "đổi cây"], "conditional": True},
            ],
        )

        bot = NegotiationChatbot(self.db)
        # 1. Generic Tiểu Trúc inquiry -> sends BOTH standard videos (not conditional cây giả!)
        r1 = bot.reply([], "Shop ơi Tiểu Trúc giá bao nhiêu?")
        labels1 = [v["label"] for v in r1["videos_to_send"]]
        self.assertEqual(labels1, ["Tiểu Trúc mái rơm vàng", "Tiểu Trúc mái ngói xanh"])

        # 2. Specific mái xanh inquiry -> sends ONLY mái xanh
        r2 = bot.reply([], "Cho mình hỏi Tiểu Trúc mái xanh")
        self.assertEqual([v["label"] for v in r2["videos_to_send"]], ["Tiểu Trúc mái ngói xanh"])

        # 3. Conditional cây giả inquiry -> sends cây giả video
        r3 = bot.reply([], "Tiểu Trúc đổi sang cây giả được không?")
        self.assertEqual([v["label"] for v in r3["videos_to_send"]], ["Tiểu Trúc bản cây giả"])

        # 4. Anti-spam deduplication when already sent in this conversation
        sent_keys = [v["video_key"] for v in r1["videos_to_send"]]
        r4 = bot.reply([], "Tiểu Trúc bớt chút đi shop", already_sent_video_keys=sent_keys)
        self.assertEqual(r4["videos_to_send"], [])

    def test_http_handler_routes(self) -> None:
        import io
        from app.server import AppContext, make_handler

        ctx = AppContext(db=self.db)
        handler_cls = make_handler(ctx)

        def invoke(method: str, path: str, body_obj=None):
            raw_body = json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
            req_lines = [
                f"{method} {path} HTTP/1.1",
                "Host: 127.0.0.1:8787",
                "Content-Type: application/json",
                f"Content-Length: {len(raw_body)}",
                "",
                "",
            ]
            raw_req = "\r\n".join(req_lines).encode("utf-8") + raw_body

            class FakeSocket:
                def __init__(self, data: bytes):
                    self._r = io.BytesIO(data)
                    self._w = io.BytesIO()

                def makefile(self, mode: str, *args, **kwargs):
                    return self._r if "r" in mode else self._w

                def sendall(self, data: bytes):
                    self._w.write(data)

            sock = FakeSocket(raw_req)
            handler_cls(sock, ("127.0.0.1", 12345), None)
            resp_bytes = sock._w.getvalue()
            head, _, body = resp_bytes.partition(b"\r\n\r\n")
            status_code = int(head.split(b" ")[1])
            return status_code, body.decode("utf-8", errors="replace")

        code, body = invoke("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])

        code, body = invoke("POST", "/api/demo/load", {})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["loaded_conversations"], 9)

        code, body = invoke("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("Pancake AI Bot", body)


if __name__ == "__main__":
    unittest.main()
