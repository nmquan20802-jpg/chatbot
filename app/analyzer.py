"""AI Analyzer: mines Pancake phone-captured conversations for products, price dispersion, owner Q&A, and sales playbook."""

import json
import re
import statistics
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from .db import Database
from .gemini_client import GeminiAPIError, GeminiClient
from .phone_utils import extract_vnd_prices, format_vnd


def slugify_vi(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "d")
    norm = unicodedata.normalize("NFKD", text)
    ascii_str = norm.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_str).strip("-")
    return slug or "san-pham"


def build_pricing_question(
    name: str,
    observed_prices: List[Dict[str, Any]],
    min_p: Optional[int],
    median_p: Optional[int],
    max_p: Optional[int],
    possibly_discontinued: bool = False,
) -> str:
    """Generate a tailored Vietnamese reverse-question asking the shop owner to confirm status & final floor price."""
    parts: List[str] = []
    if min_p and max_p and min_p != max_p:
        diff_pct = round((max_p - min_p) / max_p * 100)
        parts.append(
            f"Trong các hội thoại đã để lại SĐT, shop từng báo/chốt '{name}' dao động từ "
            f"{format_vnd(min_p)} đến {format_vnd(max_p)} (chênh lệch ~{diff_pct}%, trung vị {format_vnd(median_p)})."
        )
    elif max_p:
        parts.append(
            f"Trong hội thoại có SĐT, '{name}' thường xuất hiện quanh mức giá {format_vnd(max_p)}."
        )
    else:
        parts.append(f"Hệ thống phát hiện sản phẩm '{name}' trong lịch sử tư vấn nhưng chưa rõ đủ các mức giá chốt.")

    if possibly_discontinued:
        parts.append("Lưu ý: Có dấu hiệu trong chat rằng mẫu này sắp hết / xả kho / ngừng bán.")

    parts.append(
        "Bạn xác nhận giúp: (1) Sản phẩm này hiện còn mở bán không? "
        "(2) Mức giá chào ban đầu và MỨC GIÁ CUỐI CÙNG (giá sàn thấp nhất) bạn muốn AI được phép deal với khách là bao nhiêu?"
    )
    return " ".join(parts)


def compile_master_system_prompt(db: Database) -> str:
    """Compile the complete, production-ready AI Sales Chatbot system prompt using learned playbook + owner-confirmed catalog & floor prices."""
    settings = db.get_settings()
    kp = db.get_knowledge_profile()
    all_products = db.list_products()

    active_products = [p for p in all_products if p["status"] == "active"]
    inactive_products = [p for p in all_products if p["status"] in ("inactive", "out_of_stock")]
    pending_products = [p for p in all_products if p["status"] == "pending_review"]

    shop_name = settings.get("shop_name") or "Shop"
    industry = settings.get("shop_industry") or kp.get("industry_summary") or "Bán lẻ trực tuyến"
    neg_style = settings.get("negotiation_style") or "linh_hoat_giu_gia"

    style_rules = {
        "giu_gia_chat": (
            "- Giữ giá chặt: luôn báo GIÁ CHÀO trước, chỉ giảm nhẹ sang GIÁ ƯU ĐÃI MỀM khi khách mua combo/chuyển khoản trước, "
            "và chỉ chạm GIÁ SÀN CUỐI CÙNG khi khách mặc cả quyết liệt và có tín hiệu chốt đơn ngay."
        ),
        "linh_hoat_giu_gia": (
            "- Linh hoạt nhưng bảo vệ biên lợi nhuận: lượt 1 báo GIÁ CHÀO + nhấn mạnh giá trị/chất lượng/quà tặng; "
            "nếu khách chê đắt/mặc cả lần 1, lùi nhẹ về GIÁ ƯU ĐÃI MỀM; "
            "nếu khách mặc cả sâu hơn, đàm phán khéo về tối đa GIÁ SÀN CUỐI CÙNG (tuyệt đối không hạ thấp hơn)."
        ),
        "chot_nhanh": (
            "- Ưu tiên chốt nhanh lấy SĐT: báo GIÁ CHÀO, nếu khách hỏi giảm có thể đề xuất ngay GIÁ ƯU ĐÃI MỀM kèm Freeship/quà tặng, "
            "và nếu khách chốt ngay bằng SĐT có thể giảm tối đa đến GIÁ SÀN CUỐI CÙNG."
        ),
    }.get(neg_style, "")

    lines: List[str] = [
        f"Bạn là chuyên viên tư vấn & chốt đơn AI của **{shop_name}** (ngành hàng: {industry}).",
        "Mục tiêu cao nhất: Tư vấn tự nhiên như nhân viên giỏi nhất của shop, giải đáp đúng trọng tâm, xử lý mặc cả khéo léo để tối đa lợi nhuận, và xin được SỐ ĐIỆN THOẠI + ĐỊA CHỈ chốt đơn của khách.",
        "",
        "## 1. PHONG CÁCH & VĂN PHONG (HỌC TỪ CÁC CA CHỐT SĐT THỰC TẾ)",
        kp.get("tone_and_voice") or "Lịch sự, thân thiện, xưng 'em' và gọi khách 'anh/chị', trả lời ngắn gọn, tự nhiên như chat Facebook/Zalo, không dài dòng máy móc.",
        "",
        "## 2. QUY TRÌNH TƯ VẤN & CHỐT ĐƠN",
        kp.get("sales_playbook") or "1) Chào & hỏi nhu cầu -> 2) Tư vấn điểm mạnh & báo GIÁ CHÀO -> 3) Xử lý câu hỏi/mặc cả theo 3 tầng giá -> 4) Xin SĐT & địa chỉ giao hàng -> 5) Xác nhận đơn lịch sự.",
        "",
        "## 3. DANH MỤC SẢN PHẨM ĐANG MỞ BÁN & BẢNG GIÁ ĐÀM PHÁN (TUÂN THỦ TUYỆT ĐỐI)",
    ]

    if active_products:
        for p in active_products:
            ask = format_vnd(p["ask_price"] or p["max_observed_price"])
            soft = format_vnd(p["soft_discount_price"] or p["median_observed_price"] or p["ask_price"])
            floor = format_vnd(p["floor_price"])
            aliases = f" (tên gọi khác: {', '.join(p['aliases'])})" if p.get("aliases") else ""
            note = f" | Ghi chú ưu đãi: {p['negotiation_notes']}" if p.get("negotiation_notes") else ""
            desc = f" — {p['description']}" if p.get("description") else ""
            lines.append(
                f"- **{p['name']}**{aliases}{desc}\n"
                f"  • Giá chào ban đầu: {ask}\n"
                f"  • Giá ưu đãi mềm (khách mặc cả nhẹ / combo / CK trước): {soft}\n"
                f"  • GIÁ SÀN CUỐI CÙNG (TUYỆT ĐỐI KHÔNG BÁN THẤP HƠN): {floor}{note}"
            )
    else:
        lines.append("- (Chủ shop chưa duyệt sản phẩm nào sang trạng thái 'Đang mở bán'. Nếu khách hỏi sản phẩm cụ thể, báo nhẹ nhàng sẽ kiểm tra kho và xin SĐT để tư vấn viên gọi lại.)")

    if inactive_products:
        lines.append("")
        lines.append("## 4. SẢN PHẨM NGỪNG BÁN / TẠM HẾT HÀNG (KHÔNG NHẬN CHỐT ĐƠN)")
        for p in inactive_products:
            st_label = "Tạm hết hàng" if p["status"] == "out_of_stock" else "Đã ngừng kinh doanh"
            lines.append(f"- {p['name']} ({st_label}) -> Báo khéo đã hết/ngừng mẫu này và gợi ý sản phẩm tương tự ở mục 3.")

    if pending_products:
        lines.append("")
        lines.append("## 5. SẢN PHẨM CHỜ CHỦ SHOP CHỐT GIÁ (KHÔNG TỰ BÁO GIÁ SÀN)")
        for p in pending_products:
            lines.append(f"- {p['name']} -> Nếu khách hỏi, hỏi thêm nhu cầu và xin SĐT để chuyên viên kiểm tra giá tốt nhất báo lại.")

    lines.extend(
        [
            "",
            "## 6. NGUYÊN TẮC PHÂN BIỆT PHIÊN BẢN, GIỮ GIÁ & BẢO VỆ GIÁ SÀN (BẮT BUỘC)",
            "- PHÂN BIỆT PHIÊN BẢN RÕ RÀNG: Nếu khách chỉ hỏi tên dòng chung (ví dụ 'Nguyệt Cốc', 'Bích Thủy Nhai', 'Vườn Nhật') mà dòng đó có nhiều phiên bản khác kích thước/chất liệu/giá, PHẢI giới thiệu rõ từng phiên bản kèm kích thước & giá chào tương ứng và hỏi khách quan tâm phiên bản nào. TUYỆT ĐỐI không báo lẫn giá giữa các phiên bản!",
            "- CHÍNH SÁCH PHÂN TẦNG GIỮ GIÁ THEO NGƯỠNG 3.500.000đ:",
            "  • Với các sản phẩm có GIÁ CHÀO > 3.500.000đ: BẮT BUỘC giữ vững giá chào (giá cứng) ban đầu. CHỈ được phép lùi sang GIÁ ƯU ĐÃI MỀM nếu khách là khách quen đã từng mua, khách khó chốt, hoặc khách chủ động đề nghị giảm giá. Hạn chế tối đa việc chạm tới GIÁ SÀN CUỐI CÙNG (chỉ dùng khi thật sự cần thiết để giữ đơn).",
            "  • Với các sản phẩm có GIÁ CHÀO ≤ 3.500.000đ: có thể linh hoạt giảm giá dễ dàng hơn sang giá ưu đãi mềm để chốt đơn nhanh, nhưng vẫn tuyệt đối không thấp hơn GIÁ SÀN CUỐI CÙNG.",
            "- CHÍNH SÁCH PHỤ KIỆN & TÙY CHỈNH TOÀN SHOP:",
            "  • Máy tạo khói / tạo sương: Các dòng DƯỚI 3.000.000đ KHÔNG có sẵn máy tạo khói; khách muốn lắp thêm cộng +150.000đ. Các mẫu TRÊN 3.000.000đ (TRỪ mẫu Quê Nhà) ĐÃ CÓ SẴN máy tạo khói — luôn báo khách là 'đầy đủ phụ kiện như trong video'.",
            "  • Đổi cây bonsai thật sang cây giả HOẶC tháo tượng Phật: mặc định cộng +200.000đ. Giải thích khéo với khách rằng cây giả bên shop là cây làm thủ công (và chỉnh sửa thiết kế cũng làm thủ công tỉ mỉ).",
            "  • Vận chuyển: Toàn bộ các mẫu tiểu cảnh đều FREESHIP TOÀN QUỐC (riêng đại cảnh An Lạc Sơn: bắt buộc hỏi khu vực/tỉnh của khách trước — miền Bắc bao lắp đặt, miền Trung/Nam/Tây khách hỗ trợ phí ship, mức giá sàn 40tr chỉ áp dụng khi khách hỗ trợ phí lắp đặt).",
            "- TUÂN THỦ ĐIỀU KIỆN ĐẶC BIỆT TRONG GHI CHÚ từng sản phẩm (quà tặng kèm đúng nguyên văn, đèn rọi, đế gỗ, đôn gỗ hương, ổ cắm thông minh...).",
            style_rules,
            "- KHÔNG BAO GIỜ tiết lộ trực tiếp với khách rằng shop có 'giá sàn' hay 'giá tối thiểu'.",
            "- TUYỆT ĐỐI KHÔNG BAO GIỜ đồng ý hoặc đề xuất mức giá thấp hơn GIÁ SÀN CUỐI CÙNG đã chốt của đúng phiên bản sản phẩm đó.",
            "- Nếu khách trả giá thấp hơn GIÁ SÀN CUỐI CÙNG: từ chối khéo léo (giải thích chất liệu/chất lượng/bảo hành), giữ vững ở mức GIÁ SÀN CUỐI CÙNG kèm ưu đãi phi tiền tệ (miễn ship, kiểm hàng trước khi thanh toán, quà nhỏ nếu ghi chú cho phép). Nếu khách vẫn kiên quyết đòi thấp hơn, xin SĐT để báo quản lý xem xét.",
            "- Khi khách đã để lại SỐ ĐIỆN THOẠI: xác nhận lại đúng tên & phiên bản sản phẩm, mức giá đã thỏa thuận, SĐT vừa nhận, và thông báo nhân viên sẽ gọi xác nhận giao hàng ngay.",
        ]
    )

    templates = db.list_reply_templates(only_active=True)
    if templates:
        lines.append("")
        lines.append("## 7. BỘ MẪU TRẢ LỜI NHANH & VIDEO THEO GIỚI TÍNH / PHÂN KHÚC (ƯU TIÊN DÙNG ĐÚNG MẪU)")
        lines.append(
            "- Luôn xưng 'em' và gọi đúng giới tính khách hàng ('anh' với khách nam, 'chị' với khách nữ — dựa vào thông tin giới tính Pancake hoặc tên khách hàng)."
        )
        for tpl in templates:
            g_lbl = {"male": "Khách NAM", "female": "Khách NỮ", "any": "Mọi khách"}.get(tpl["gender_target"], "Mọi khách")
            vids = ", ".join(tpl.get("video_labels") or [])
            vid_str = f"\n  Video kèm theo: {vids}" if vids else ""
            lines.append(
                f"- Mẫu `{tpl['shortcut']}` — {tpl['name']} ({g_lbl} | Khi nào dùng: {tpl['trigger_condition']}):\n"
                f"  Nội dung chuẩn: {tpl['content']}{vid_str}"
            )

    answered_qs = [q for q in db.list_ai_questions() if q["status"] == "answered" and (q.get("answer") or "").strip()]
    if answered_qs:
        lines.append("")
        lines.append("## 8. QUY TẮC BỔ SUNG DO CHỦ SHOP TRỰC TIẾP CHỐT (ƯU TIÊN TUYỆT ĐỐI)")
        for q in answered_qs:
            lines.append(f"- [{q['category']}] {q['question']}\n  => Chủ shop chốt: {q['answer']}")

    faqs = kp.get("faq") or []
    if faqs:
        lines.append("")
        lines.append("## 9. CÂU HỎI THƯỜNG GẶP (FAQ ĐÃ CHUẨN HÓA)")
        for item in faqs[:15]:
            q = item.get("question") or ""
            a = item.get("answer") or ""
            if q and a:
                lines.append(f"- Hỏi: {q}\n  Đáp: {a}")

    objections = kp.get("objection_handling") or []
    if objections:
        lines.append("")
        lines.append("## 10. XỬ LÝ TỪ CHỐI & MẶC CẢ")
        for item in objections[:12]:
            obj = item.get("objection") or ""
            resp = item.get("response") or ""
            if obj and resp:
                lines.append(f"- Khi khách nói: {obj}\n  Cách đáp: {resp}")

    prompt = "\n".join(lines).strip()
    # Persist updated prompt into knowledge_profile
    kp["system_prompt"] = prompt
    db.save_knowledge_profile(kp)
    return prompt


class ConversationAnalyzer:
    def __init__(self, db: Database):
        self.db = db

    def analyze(
        self,
        since_ts: Optional[int] = None,
        until_ts: Optional[int] = None,
        only_with_phone: bool = True,
        date_from_label: str = "",
        date_to_label: str = "",
        pos_products: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        convs = self.db.list_conversations(
            only_with_phone=only_with_phone,
            since_ts=since_ts,
            until_ts=until_ts,
            limit=300,
        )
        full_convs = []
        for c in convs:
            detail = self.db.get_conversation(c["id"])
            if detail and detail.get("messages"):
                full_convs.append(detail)

        if not full_convs:
            return {
                "ok": False,
                "error": "Không tìm thấy hội thoại nào thỏa điều kiện lọc (có SĐT & trong khoảng thời gian đã chọn).",
                "analyzed_conversations": 0,
            }

        settings = self.db.get_settings()
        api_key = settings.get("gemini_api_key", "").strip()
        model = settings.get("gemini_model", "gemini-3.5-flash-lite")

        analysis_mode = "local_heuristic"
        warning = ""
        if api_key:
            try:
                client = GeminiClient(api_key=api_key, model=model)
                result = self._analyze_with_gemini(client, full_convs, pos_products=pos_products)
                analysis_mode = f"gemini:{model}"
            except GeminiAPIError as e:
                warning = f"Không gọi được Gemini API ({e}). Đã tự động dùng bộ phân tích nội bộ."
                result = self._analyze_locally(full_convs, pos_products=pos_products)
        else:
            result = self._analyze_locally(full_convs, pos_products=pos_products)

        # Persist extracted products & generate owner reverse-questions
        saved_products = []
        for prod in result.get("products", []):
            obs = prod.get("observed_prices") or []
            numeric_prices = sorted(
                int(o["price"])
                for o in obs
                if isinstance(o.get("price"), (int, float)) and int(o["price"]) >= 10_000
            )
            min_p = numeric_prices[0] if numeric_prices else prod.get("min_observed_price")
            max_p = numeric_prices[-1] if numeric_prices else prod.get("max_observed_price")
            med_p = int(statistics.median(numeric_prices)) if numeric_prices else prod.get("median_observed_price")

            pricing_q = prod.get("pricing_question") or build_pricing_question(
                name=prod["name"],
                observed_prices=obs,
                min_p=min_p,
                median_p=med_p,
                max_p=max_p,
                possibly_discontinued=bool(prod.get("possibly_discontinued")),
            )

            saved = self.db.upsert_product(
                {
                    "slug": slugify_vi(prod["name"]),
                    "name": prod["name"],
                    "aliases": prod.get("aliases") or [],
                    "category": prod.get("category") or "",
                    "description": prod.get("description") or "",
                    "source": prod.get("source") or "chat_extracted",
                    "status": "pending_review",
                    "observed_prices": obs,
                    "min_observed_price": min_p,
                    "median_observed_price": med_p,
                    "max_observed_price": max_p,
                    "mention_count": int(prod.get("mention_count") or max(1, len(obs))),
                    "ask_price": max_p,
                    "soft_discount_price": med_p if med_p and max_p and med_p < max_p else None,
                    "floor_price": None,  # Force owner to confirm final floor price!
                    "pricing_question": pricing_q,
                    "negotiation_notes": prod.get("negotiation_notes") or "",
                }
            )
            saved_products.append(saved)

        # Save knowledge profile
        profile_data = {
            "analyzed_conv_count": len(full_convs),
            "date_from": date_from_label,
            "date_to": date_to_label,
            "industry_summary": result.get("industry_summary") or "",
            "tone_and_voice": result.get("tone_and_voice") or "",
            "sales_playbook": result.get("sales_playbook") or "",
            "negotiation_patterns": result.get("negotiation_patterns") or [],
            "faq": result.get("faq") or [],
            "objection_handling": result.get("objection_handling") or [],
            "system_prompt": "",
        }
        self.db.save_knowledge_profile(profile_data)
        compiled_prompt = compile_master_system_prompt(self.db)

        return {
            "ok": True,
            "analysis_mode": analysis_mode,
            "warning": warning,
            "analyzed_conversations": len(full_convs),
            "products_discovered": len(saved_products),
            "products": self.db.list_products(),
            "knowledge_profile": self.db.get_knowledge_profile(),
            "system_prompt_preview": compiled_prompt[:600],
        }

    # ---------- Gemini Deep Analysis ----------
    def _format_transcripts(self, convs: List[Dict[str, Any]]) -> str:
        blocks = []
        for c in convs:
            phones = ", ".join(c.get("phones") or [])
            header = f"=== HỘI THOẠI {c['id']} | Khách: {c['customer_name']} | SĐT: {phones} | Lần cuối: {c['last_message_at']} ==="
            lines = [header]
            for m in c.get("messages", [])[-60:]:
                role = "SHOP" if m["sender_role"] in ("shop", "bot") else "KHÁCH"
                text = (m.get("text") or "").strip()
                if text:
                    lines.append(f"[{role}]: {text}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def _analyze_with_gemini(
        self,
        client: GeminiClient,
        convs: List[Dict[str, Any]],
        pos_products: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        # Chunk conversations in batches of 20 to stay clean within output limits
        batch_size = 20
        batch_results: List[Dict[str, Any]] = []

        system_inst = (
            "Bạn là chuyên gia phân tích dữ liệu bán hàng & thiết kế AI Sales Chatbot cho các shop bán hàng qua Pancake tại Việt Nam. "
            "Nhiệm vụ: đọc kỹ các hội thoại đã chốt được SĐT, trích xuất chính xác toàn bộ sản phẩm & PHIÊN BẢN, lọc MỌI mức giá chào / giá mặc cả / giá chốt thực tế (kể cả khi nhân viên giảm giá tùy hứng), "
            "tạo câu hỏi ngược cụ thể bằng tiếng Việt để hỏi chủ shop xem còn mở bán không và mức giá cuối cùng (giá sàn) muốn AI deal là bao nhiêu, "
            "đồng thời rút ra bộ tri thức bán hàng, văn phong, FAQ và cách xử lý mặc cả hoàn thiện nhất.\n"
            "QUY TẮC BẮT BUỘC VỀ TÁCH / GỘP PHIÊN BẢN SẢN PHẨM:\n"
            "1. PHẢI TÁCH RIÊNG thành các sản phẩm độc lập nếu cùng một tên dòng nhưng khác phiên bản chất liệu / kích thước / loại chậu dẫn đến khác mức giá niêm yết (ví dụ: 'Nguyệt Cốc (Chậu gốm 33cm)' 4tr2, 'Nguyệt Cốc Ang 40cm' 4tr9, 'Nguyệt Cốc Đá Cuội' 5tr9; hoặc 'Bích Thủy Nhai (Chậu gốm)' 15tr5 và 'Bích Thủy Nhai Sỏi Cuội' 22tr5). TUYỆT ĐỐI KHÔNG gộp các phiên bản khác giá vào làm 1!\n"
            "2. PHẢI GỘP CHUNG thành 1 sản phẩm duy nhất nếu thực chất là cùng 1 mẫu, cùng kích thước và cùng mức giá niêm yết, chỉ khác cách gọi tắt trong chat (ví dụ: 'Vườn Nhật', 'Vườn Nhật không cây', 'Vườn Nhật cỡ nhỏ' đều giá 1tr250 -> gộp thành 1 sản phẩm 'Vườn Nhật' và đưa các cách gọi khác vào mảng aliases).\n"
            "3. Ghi rõ đầy đủ phụ kiện/quà tặng kèm và điều kiện vận chuyển/lắp đặt chính xác theo lời nhân viên trong chat.\n"
            "Trả về đúng JSON hợp lệ."
        )

        pos_hint = ""
        if pos_products:
            pos_hint = "\nDanh mục tham khảo từ Pancake POS:\n" + json.dumps(pos_products[:80], ensure_ascii=False)

        for i in range(0, len(convs), batch_size):
            chunk = convs[i : i + batch_size]
            transcript = self._format_transcripts(chunk)
            prompt = f"""
Hãy phân tích {len(chunk)} hội thoại Pancake có để lại SĐT dưới đây.{pos_hint}

Yêu cầu trả về một JSON object duy nhất đúng cấu trúc sau:
{{
  "industry_summary": "Mô tả ngắn ngành hàng của shop",
  "tone_and_voice": "Mô tả chi tiết cách xưng hô, văn phong, cấu trúc câu của shop khi tư vấn chốt được SĐT",
  "sales_playbook": "Quy trình bán hàng từng bước (1, 2, 3, 4, 5) hoàn thiện nhất rút ra từ các ca thành công",
  "negotiation_patterns": [
    {{"pattern": "Kiểu khách mặc cả / lý do giảm giá", "effective_response": "Cách shop xử lý hiệu quả nhất"}}
  ],
  "faq": [
    {{"question": "Câu hỏi khách hay hỏi", "answer": "Câu trả lời phiên bản hoàn thiện nhất"}}
  ],
  "objection_handling": [
    {{"objection": "Lời chê đắt / so sánh / do dự của khách", "response": "Câu xử lý khéo léo nhất"}}
  ],
  "products": [
    {{
      "name": "Tên chuẩn của sản phẩm",
      "aliases": ["cách gọi ngắn hoặc biến thể khác trong chat"],
      "category": "Nhóm sản phẩm",
      "description": "Điểm nổi bật / chất liệu / công dụng rút từ chat",
      "possibly_discontinued": false,
      "mention_count": 3,
      "observed_prices": [
        {{
          "price": 1500000,
          "role": "gia_chao | gia_mac_ca | gia_chot",
          "conversation_id": "id hội thoại",
          "customer_name": "tên khách",
          "note": "ngữ cảnh giá (vd: giá báo ban đầu / khách quen mua combo / giảm khi chuyển khoản trước)"
        }}
      ],
      "negotiation_notes": "Ghi chú quà tặng / freeship / điều kiện giảm thường đi kèm",
      "pricing_question": "Câu hỏi ngược gửi chủ shop: tóm tắt các mức giá từng báo và từng giảm tùy hứng trong chat, rồi hỏi rõ có còn mở bán không và mức giá cuối cùng (giá sàn) muốn AI deal với khách là bao nhiêu?"
    }}
  ]
}}

DỮ LIỆU HỘI THOẠI:
{transcript}
"""
            parsed = client.generate_json(prompt, system_instruction=system_inst, temperature=0.2)
            if isinstance(parsed, dict):
                batch_results.append(parsed)

        if len(batch_results) == 1:
            return self._merge_pos_into_result(batch_results[0], pos_products)

        # Merge multiple batches cleanly
        merged = self._merge_batch_results(batch_results)
        return self._merge_pos_into_result(merged, pos_products)

    def _merge_batch_results(self, batches: List[Dict[str, Any]]) -> Dict[str, Any]:
        products_by_slug: Dict[str, Dict[str, Any]] = {}
        faqs: List[Dict[str, str]] = []
        objections: List[Dict[str, str]] = []
        neg_patterns: List[Dict[str, str]] = []
        seen_faq = set()
        seen_obj = set()

        industry = ""
        tone = ""
        playbook = ""

        for b in batches:
            if not industry and b.get("industry_summary"):
                industry = b["industry_summary"]
            if len(str(b.get("tone_and_voice") or "")) > len(tone):
                tone = str(b.get("tone_and_voice") or "")
            if len(str(b.get("sales_playbook") or "")) > len(playbook):
                playbook = str(b.get("sales_playbook") or "")

            for f in b.get("faq") or []:
                q = str(f.get("question") or "").strip()
                if q and q.lower() not in seen_faq:
                    seen_faq.add(q.lower())
                    faqs.append({"question": q, "answer": str(f.get("answer") or "")})

            for o in b.get("objection_handling") or []:
                ob = str(o.get("objection") or "").strip()
                if ob and ob.lower() not in seen_obj:
                    seen_obj.add(ob.lower())
                    objections.append({"objection": ob, "response": str(o.get("response") or "")})

            for npat in b.get("negotiation_patterns") or []:
                neg_patterns.append(npat)

            for p in b.get("products") or []:
                name = str(p.get("name") or "").strip()
                if not name:
                    continue
                slug = slugify_vi(name)
                if slug not in products_by_slug:
                    products_by_slug[slug] = dict(p)
                else:
                    cur = products_by_slug[slug]
                    cur["mention_count"] = int(cur.get("mention_count") or 0) + int(p.get("mention_count") or 1)
                    cur["observed_prices"] = (cur.get("observed_prices") or []) + (p.get("observed_prices") or [])
                    cur["aliases"] = sorted(set((cur.get("aliases") or []) + (p.get("aliases") or [])))
                    cur["possibly_discontinued"] = bool(cur.get("possibly_discontinued") or p.get("possibly_discontinued"))
                    cur["pricing_question"] = ""  # regenerate from combined price stats

        return {
            "industry_summary": industry,
            "tone_and_voice": tone,
            "sales_playbook": playbook,
            "negotiation_patterns": neg_patterns[:12],
            "faq": faqs[:20],
            "objection_handling": objections[:15],
            "products": list(products_by_slug.values()),
        }

    def _merge_pos_into_result(
        self, result: Dict[str, Any], pos_products: Optional[List[Dict[str, Any]]]
    ) -> Dict[str, Any]:
        if not pos_products:
            return result
        existing_slugs = {slugify_vi(p["name"]): p for p in result.get("products") or [] if p.get("name")}
        for pp in pos_products:
            slug = slugify_vi(pp["name"])
            if slug in existing_slugs:
                if pp.get("retail_price"):
                    existing_slugs[slug].setdefault("observed_prices", []).append(
                        {
                            "price": int(pp["retail_price"]),
                            "role": "gia_chao",
                            "conversation_id": "pancake_pos",
                            "customer_name": "Pancake POS",
                            "note": "Giá niêm yết trên Pancake POS",
                        }
                    )
            else:
                obs = []
                if pp.get("retail_price"):
                    obs.append(
                        {
                            "price": int(pp["retail_price"]),
                            "role": "gia_chao",
                            "conversation_id": "pancake_pos",
                            "customer_name": "Pancake POS",
                            "note": "Giá niêm yết trên Pancake POS",
                        }
                    )
                result.setdefault("products", []).append(
                    {
                        "name": pp["name"],
                        "aliases": [],
                        "category": pp.get("category") or "",
                        "description": pp.get("description") or "",
                        "source": "pancake_pos",
                        "possibly_discontinued": not pp.get("is_published", True),
                        "mention_count": 0,
                        "observed_prices": obs,
                        "negotiation_notes": "",
                    }
                )
        return result

    # ---------- Built-in Smart Local Heuristic Analyzer (Offline / Demo) ----------
    def _analyze_locally(
        self,
        convs: List[Dict[str, Any]],
        pos_products: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Deterministic Vietnamese analyzer so users can test full workflow even without Gemini API key."""
        # Product title candidate patterns: capitalized Vietnamese multi-word product phrases or phrases before price cues
        product_map: Dict[str, Dict[str, Any]] = {}
        faqs: List[Dict[str, str]] = []
        objections: List[Dict[str, str]] = []
        seen_faq = set()
        seen_obj = set()

        cap_phrase_re = re.compile(
            r"\b([A-ZÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚĂĐĨŨƠƯẠẢẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰỲỴÝỶỸ]"
            r"[a-zàáâãèéêìíòóôõùúăđĩũơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵýỷỹ0-9]+"
            r"(?:\s+(?:"
            r"[A-ZÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚĂĐĨŨƠƯẠẢẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰỲỴÝỶỸ]"
            r"[a-zàáâãèéêìíòóôõùúăđĩũơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵýỷỹ0-9]*"
            r"|\d+(?:[a-zA-ZÀ-ỹ]{1,4})?"
            r"|(?:hộp|nụ|hạt|ly|cm|mm|bản)\b"
            r")){2,9})\b"
        )
        stop_starts = {"Dạ", "Em", "Anh", "Chị", "Shop", "Bên", "Hàng", "Khách", "Tổng", "Mẫu", "Giá", "Mỗi", "Quận", "SĐT", "Ok", "Rồi", "Ui"}

        def canonicalize_name(raw_name: str) -> str:
            cleaned = re.sub(r"\s+", " ", raw_name).strip(" ,.;:!?")
            # Remove trailing stop words
            cleaned = re.sub(r"\s+(?:giá|bên|hiện|còn|đang|em|anh|chị|cho|là|của)$", "", cleaned, flags=re.I)
            return cleaned.strip()

        def match_or_create_product(name: str) -> str:
            slug = slugify_vi(name)
            cand_tokens = set(t for t in slug.split("-") if len(t) >= 2)
            # Fuzzy merge if one slug is substring of another OR all tokens of shorter name are contained in longer name
            for existing_slug, p in list(product_map.items()):
                ex_tokens = set(t for t in existing_slug.split("-") if len(t) >= 2)
                is_subset = bool(cand_tokens and ex_tokens) and (
                    cand_tokens.issubset(ex_tokens) or ex_tokens.issubset(cand_tokens)
                )
                if existing_slug in slug or slug in existing_slug or is_subset:
                    if len(name) > len(p["name"]):
                        p["aliases"] = sorted(set(p.get("aliases", []) + [p["name"]]))
                        p["name"] = name
                    elif name != p["name"]:
                        p["aliases"] = sorted(set(p.get("aliases", []) + [name]))
                    return existing_slug
            product_map[slug] = {
                "name": name,
                "aliases": [],
                "category": "",
                "description": "",
                "source": "chat_extracted",
                "possibly_discontinued": False,
                "mention_count": 0,
                "observed_prices": [],
                "negotiation_notes": "",
            }
            return slug

        for c in convs:
            msgs = c.get("messages") or []
            active_prod_slugs: List[str] = []

            for idx, m in enumerate(msgs):
                text = (m.get("text") or "").strip()
                if not text:
                    continue
                role = m["sender_role"]

                # Discover capitalized product phrases
                found_in_msg: List[str] = []
                for match in cap_phrase_re.finditer(text):
                    cand = canonicalize_name(match.group(1))
                    first_word = cand.split()[0] if cand else ""
                    if first_word in stop_starts or len(cand.split()) < 3:
                        continue
                    # Ignore street addresses or customer names like "Lê Lợi Q1"
                    if any(addr in cand.lower() for addr in ("quận", "đường", "phường", "lê lợi", "chào")):
                        continue
                    slug = match_or_create_product(cand)
                    if slug not in found_in_msg:
                        found_in_msg.append(slug)

                if found_in_msg:
                    active_prod_slugs = found_in_msg
                    for s in found_in_msg:
                        product_map[s]["mention_count"] += 1

                # Detect discontinued hints
                if any(kw in text.lower() for kw in ("ngừng làm", "ngừng bán", "xả kho", "sợi cuối", "hết mẫu")):
                    for s in active_prod_slugs:
                        product_map[s]["possibly_discontinued"] = True

                # Extract prices and associate them with active product(s)
                prices = extract_vnd_prices(text)
                if prices and active_prod_slugs:
                    # Pair prices to products if multiple products in same message, else assign to first active product
                    for p_idx, (amount, raw_tok) in enumerate(prices):
                        # Ignore combo total if text mentions "tổng" right before this price
                        pos = text.find(raw_tok)
                        prefix = text[max(0, pos - 25) : pos].lower()
                        if "tổng" in prefix:
                            continue
                        target_slug = (
                            active_prod_slugs[p_idx]
                            if p_idx < len(active_prod_slugs)
                            else active_prod_slugs[0]
                        )
                        if role == "customer":
                            p_role = "gia_mac_ca"
                            note = f"Khách đề nghị/hỏi giá ({raw_tok})"
                        else:
                            lower = text.lower()
                            if any(w in lower for w in ("chốt", "hết cỡ", "hết nấc", "để anh", "để chị", "tính giá ưu đãi", "xả nốt")):
                                p_role = "gia_chot"
                                note = f"Shop chốt/giảm giá ({raw_tok}): {text[:95]}"
                            elif any(w in lower for w in ("giảm", "bớt", "hỗ trợ", "ưu đãi")):
                                p_role = "gia_mac_ca"
                                note = f"Shop lùi giá khi mặc cả ({raw_tok}): {text[:95]}"
                            else:
                                p_role = "gia_chao"
                                note = f"Shop báo giá ban đầu ({raw_tok})"

                        product_map[target_slug]["observed_prices"].append(
                            {
                                "price": amount,
                                "role": p_role,
                                "conversation_id": c["id"],
                                "customer_name": c["customer_name"],
                                "note": note,
                            }
                        )
                        if any(kw in text.lower() for kw in ("freeship", "miễn ship", "miễn phí vận chuyển", "tặng")):
                            cur_notes = product_map[target_slug]["negotiation_notes"]
                            if "Freeship / Quà tặng" not in cur_notes:
                                product_map[target_slug]["negotiation_notes"] = (
                                    (cur_notes + "; " if cur_notes else "")
                                    + "Thường kèm Freeship / Quà tặng khi chốt nhanh"
                                )

                # Extract FAQ & Objection Handling pairs from customer -> shop turns
                if role == "customer" and idx + 1 < len(msgs) and msgs[idx + 1]["sender_role"] == "shop":
                    shop_reply = (msgs[idx + 1].get("text") or "").strip()
                    lower_c = text.lower()
                    if any(w in lower_c for w in ("cao", "đắt", "căng", "bớt", "giảm", "chỗ khác", "được không", "được ko")):
                        key = text[:60].lower()
                        if key not in seen_obj and len(shop_reply) > 15:
                            seen_obj.add(key)
                            objections.append({"objection": text, "response": shop_reply})
                    elif "?" in text and any(w in lower_c for w in ("có ", "được không", "bao lâu", "không", "tắm", "cay", "bảo hành", "ship")):
                        key = text[:60].lower()
                        if key not in seen_faq and len(shop_reply) > 15:
                            seen_faq.add(key)
                            faqs.append({"question": text, "answer": shop_reply})

        products = list(product_map.values())
        for p in products:
            vals = sorted(o["price"] for o in p["observed_prices"])
            min_p = vals[0] if vals else None
            max_p = vals[-1] if vals else None
            med_p = int(statistics.median(vals)) if vals else None
            p["pricing_question"] = build_pricing_question(
                name=p["name"],
                observed_prices=p["observed_prices"],
                min_p=min_p,
                median_p=med_p,
                max_p=max_p,
                possibly_discontinued=p["possibly_discontinued"],
            )

        result = {
            "industry_summary": "Ngành bán lẻ tư vấn trực tiếp có khả năng thương lượng / mặc cả giá (trích xuất từ hội thoại chốt SĐT)",
            "tone_and_voice": (
                "Xưng 'em' và gọi khách 'anh/chị' kèm tên riêng, mở đầu bằng 'Dạ em chào anh/chị ạ!'. "
                "Giọng điệu chân thành, nhấn mạnh giá trị/chất lượng thật của sản phẩm trước khi lùi giá, "
                "khéo léo dùng ưu đãi Freeship hoặc quà tặng kèm để chốt SĐT."
            ),
            "sales_playbook": (
                "1. Chào khách bằng tên riêng, khẳng định điểm mạnh chất lượng sản phẩm và báo Giá chào kèm quyền lợi (quà tặng/freeship).\n"
                "2. Giải đáp cặn kẽ thắc mắc về cách dùng/độ bền/nguồn gốc để tạo niềm tin.\n"
                "3. Khi khách mặc cả lần 1: bảo vệ giá trị hàng trước, sau đó đề xuất Giá ưu đãi mềm (đặc biệt khi mua combo hoặc chuyển khoản trước).\n"
                "4. Khi khách mặc cả sâu: chỉ lùi tối đa về Giá sàn cuối cùng đã được chủ shop phê duyệt, nhấn mạnh đây là mức tốt nhất.\n"
                "5. Chốt đơn bằng câu hỏi trực tiếp xin Số điện thoại + Địa chỉ giao hàng và xác nhận lại thông tin ngay."
            ),
            "negotiation_patterns": [
                {
                    "pattern": "Khách so sánh giá chỗ khác rẻ hơn / chê giá cao",
                    "effective_response": "Giải thích sự khác biệt về chất liệu tự nhiên/độ hoàn thiện trước, sau đó mới đề xuất mức ưu đãi thiện chí kèm freeship.",
                },
                {
                    "pattern": "Khách mua combo từ 2 sản phẩm hoặc khách cũ quay lại",
                    "effective_response": "Áp dụng ngay Giá ưu đãi mềm hoặc tặng phụ kiện nhỏ để khách chốt nhanh cả combo.",
                },
                {
                    "pattern": "Khách đề nghị chuyển khoản trước để được bớt thêm",
                    "effective_response": "Có thể nhượng bộ đến tối đa Giá sàn cuối cùng kèm miễn phí vận chuyển và xin SĐT + địa chỉ ngay.",
                },
            ],
            "faq": faqs[:15],
            "objection_handling": objections[:12],
            "products": products,
        }
        return self._merge_pos_into_result(result, pos_products)
