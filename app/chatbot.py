"""AI Negotiation Chatbot with 3-tier pricing strategy & hard floor-price safety guardrail."""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from .analyzer import compile_master_system_prompt
from .db import Database
from .gemini_client import GeminiAPIError, GeminiClient
from .gender_utils import detect_customer_gender
from .phone_utils import extract_vn_phones, extract_vnd_prices, format_vnd


def _fold_vi(text: str) -> str:
    text = (text or "").replace("đ", "d").replace("Đ", "d")
    norm = unicodedata.normalize("NFKD", text)
    return re.sub(r"\s+", " ", norm.encode("ascii", "ignore").decode("ascii").lower()).strip()


def match_products_in_text(text: str, products: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find catalog products referenced in customer/conversation text using Vietnamese accent-folded token overlap."""
    folded = _fold_vi(text)
    if not folded:
        return []
    scored: List[Tuple[float, int, int, Dict[str, Any]]] = []
    for p in products:
        names = [p["name"]] + list(p.get("aliases") or [])
        best_score = 0.0
        best_len = 0
        for name in names:
            fn = _fold_vi(name)
            if not fn:
                continue
            if fn in folded:
                if 1.0 > best_score or (best_score == 1.0 and len(fn) > best_len):
                    best_score = 1.0
                    best_len = len(fn)
                continue
            tokens = [t for t in re.split(r"[^a-z0-9]+", fn) if len(t) >= 2]
            if not tokens:
                continue
            hits = sum(1 for t in tokens if t in folded)
            ratio = hits / len(tokens)
            # Require at least 2 meaningful tokens matched or >= 40% overlap
            if hits >= 2 and ratio >= 0.4 and ratio > best_score:
                best_score = ratio
                best_len = len(fn)
        if best_score > 0:
            active_bonus = 1 if p.get("status") == "active" else 0
            scored.append((best_score, best_len, active_bonus, p))
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    return [p for _, _, _, p in scored[:5]]


def enforce_floor_price_guardrail(
    reply_text: str,
    matched_products: List[Dict[str, Any]],
) -> Tuple[str, bool, Optional[str]]:
    """Mathematically verify the AI reply never offers below a product's locked floor_price."""
    active_with_floor = [
        p for p in matched_products if p["status"] == "active" and p.get("floor_price")
    ]
    if not active_with_floor or not reply_text:
        return reply_text, False, None

    # If multiple variants of the same family are being presented together, only check against the lowest active floor among matched variants
    if len(active_with_floor) > 1:
        # Check if reply mentions more than one distinct matched product's ask price (catalog listing mode)
        mentioned_variants = sum(
            1 for p in active_with_floor if _fold_vi(p["name"]) in _fold_vi(reply_text)
        )
        if mentioned_variants >= 2:
            min_floor = min(int(p["floor_price"]) for p in active_with_floor)
            prices_in_reply = extract_vnd_prices(reply_text)
            for amount, _ in prices_in_reply:
                if amount >= int(min_floor * 0.45) and amount < min_floor:
                    return reply_text, False, None
            return reply_text, False, None

    target = active_with_floor[0]
    floor_price = int(target["floor_price"])
    ask_price = int(target.get("ask_price") or floor_price)

    prices_in_reply = extract_vnd_prices(reply_text)
    for amount, raw_token in prices_in_reply:
        # Ignore small shipping/discount deltas (< 40% of floor price, e.g., "giảm 100k", "ship 30k")
        if amount < int(floor_price * 0.45):
            continue
        # If the AI mentions a price strictly below floor_price without explicitly saying "không bán được / chưa tới"
        if amount < floor_price:
            pos = reply_text.find(raw_token)
            window = reply_text[max(0, pos - 40) : min(len(reply_text), pos + len(raw_token) + 45)].lower()
            rejection_cues = (
                "không bán được",
                "không thể",
                "chưa được",
                "chưa đủ",
                "thấp quá",
                "không chốt được",
                "không hỗ trợ được",
                "chưa tới",
                "lỗ",
            )
            if any(cue in window for cue in rejection_cues):
                continue

            safe_reply = (
                f"Dạ với **{target['name']}**, bên em rất trân trọng sự thiện chí của anh/chị ạ. "
                f"Tuy nhiên mức giá tốt nhất cuối cùng mà bên em có thể hỗ trợ hết nấc là **{format_vnd(floor_price)}** "
                f"(giá gốc {format_vnd(ask_price)}) kèm hỗ trợ kiểm tra hàng trước khi thanh toán. "
                f"Thấp hơn mức này bên em thực sự không thể hạ thêm được nữa ạ. "
                f"Anh/chị ưng mức {format_vnd(floor_price)} thì gửi giúp em SĐT và địa chỉ để em giữ hàng đẹp nhất cho mình nhé!"
            )
            reason = (
                f"Guardrail đã chặn mức {format_vnd(amount)} thấp hơn giá sàn "
                f"{format_vnd(floor_price)} của '{target['name']}'."
            )
            return safe_reply, True, reason

    return reply_text, False, None


class NegotiationChatbot:
    def __init__(self, db: Database):
        self.db = db

    def _pick_recommended_template(
        self,
        customer_message: str,
        gender: str,
        templates: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        lower = _fold_vi(customer_message)
        if not templates:
            return None

        # Check explicit segment intent
        wants_over_5m = any(k in lower for k in ("tren 5tr", "khong lo", "lon", "dai canh", "ban cong", "phong khach", "cao cap", "80cmx1m", "tren 5 trieu"))
        wants_under_3m = any(k in lower for k in ("duoi 3tr", "duoi 3 trieu", "de ban", "mini", "nho gon", "tam 1tr", "tam 2tr"))
        wants_under_5m = any(k in lower for k in ("duoi 5tr", "duoi 5 trieu", "tam gia", "gui mau", "xem mau", "cac mau", "nhung mau"))

        target_seg = None
        if wants_over_5m and not wants_under_3m and not wants_under_5m:
            target_seg = "over_5m"
        elif wants_under_3m:
            target_seg = "under_3m"
        elif wants_under_5m:
            target_seg = "under_5m"

        if not target_seg:
            return None

        # Score templates by segment + gender match
        best = None
        best_score = -1
        for tpl in templates:
            score = 0
            if tpl.get("price_segment") == target_seg:
                score += 10
            elif target_seg == "under_3m" and tpl.get("price_segment") == "under_5m":
                score += 4
            elif target_seg == "under_5m" and tpl.get("price_segment") == "under_3m":
                score += 4
            else:
                continue

            gt = tpl.get("gender_target", "any")
            if gender in ("male", "female") and gt == gender:
                score += 5
            elif gt == "any":
                score += 2
            elif gender in ("male", "female") and gt != gender:
                score -= 5

            if score > best_score:
                best_score = score
                best = tpl
        return best if best_score > 0 else None

    def _select_videos_to_send(
        self,
        customer_message: str,
        all_products: List[Dict[str, Any]],
        context_matched_products: List[Dict[str, Any]],
        phones_captured: List[str],
        already_sent_keys: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Pick exact real product video(s) matching the model(s) the customer is asking about."""
        import os

        folded_msg = _fold_vi(customer_message)
        explicit_video_req = any(
            k in folded_msg
            for k in ("video", "clip", "xem mau", "gui mau", "hinh anh", "xem thuc te", "quay thuc te", "gui lai")
        )
        # Don't randomly send videos when customer is just submitting phone number to close order
        if phones_captured and not explicit_video_req:
            return []

        active_products = [p for p in all_products if p.get("status") == "active" and p.get("videos")]
        if not active_products:
            return []

        # Prioritize products explicitly named in the CURRENT message!
        current_matched = match_products_in_text(customer_message, active_products)
        if current_matched:
            target_products = current_matched
        elif explicit_video_req:
            target_products = [p for p in context_matched_products if p.get("status") == "active" and p.get("videos")]
        else:
            # Customer didn't name a product and didn't ask for video (e.g. just bargaining "bớt đi shop")
            return []

        sent_set = set(already_sent_keys or [])
        selected: List[Dict[str, Any]] = []
        seen_keys = set()

        for p in target_products:
            vids = p.get("videos") or []
            if not vids:
                continue

            # Separate conditional variant videos (e.g. cây giả) vs standard videos
            cond_matches = []
            std_vids = []
            std_specific = []
            for idx, v in enumerate(vids):
                v_path = str(v.get("file_path") or "")
                if not v_path or not os.path.isfile(v_path):
                    continue
                triggers = [_fold_vi(t) for t in (v.get("trigger_keywords") or []) if t]
                hit_trigger = bool(triggers) and any(t in folded_msg for t in triggers)
                item = {
                    "video_key": f"{p['id']}:{idx}",
                    "product_id": p["id"],
                    "video_index": idx,
                    "product_name": p["name"],
                    "label": v.get("label") or os.path.basename(v_path),
                    "file_path": v_path,
                    "pancake_content_id": v.get("pancake_content_id") or "",
                    "size_mb": v.get("size_mb") or round(os.path.getsize(v_path) / (1024 * 1024), 1),
                    "preview_url": f"/api/media/video?product_id={p['id']}&idx={idx}",
                }
                if v.get("conditional"):
                    if hit_trigger:
                        cond_matches.append(item)
                else:
                    std_vids.append(item)
                    if hit_trigger:
                        std_specific.append(item)

            if cond_matches:
                chosen = cond_matches
            elif std_specific:
                chosen = std_specific
            else:
                chosen = std_vids

            for item in chosen:
                vk = item["video_key"]
                if vk in seen_keys:
                    continue
                if vk in sent_set and not explicit_video_req:
                    continue
                seen_keys.add(vk)
                selected.append(item)
                if len(selected) >= 3:
                    return selected

        return selected

    def reply(
        self,
        history: List[Dict[str, str]],
        customer_message: str,
        customer_name: str = "anh/chị",
        conversation_id: str = "sandbox",
        customer_gender: Optional[str] = None,
        pancake_gender: Optional[str] = None,
        already_sent_video_keys: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Generate an AI sales & negotiation response given conversation history + latest customer message."""
        settings = self.db.get_settings()
        kp = self.db.get_knowledge_profile()
        system_prompt = kp.get("system_prompt") or compile_master_system_prompt(self.db)
        products = self.db.list_products()
        templates = self.db.list_reply_templates(only_active=True)

        gender_info = detect_customer_gender(
            customer_name=customer_name,
            pancake_gender=pancake_gender,
            override_gender=customer_gender,
        )
        recommended_tpl = self._pick_recommended_template(
            customer_message, gender_info["gender"], templates
        )

        # Combine recent context to identify which product(s) are currently being discussed
        combined_text = " ".join([m.get("text", "") for m in history[-8:]] + [customer_message])
        matched_products = match_products_in_text(combined_text, products)

        phones = extract_vn_phones(customer_message)
        customer_offers = extract_vnd_prices(customer_message)
        videos_to_send = self._select_videos_to_send(
            customer_message=customer_message,
            all_products=products,
            context_matched_products=matched_products,
            phones_captured=phones,
            already_sent_keys=already_sent_video_keys,
        )

        # Build live pricing/negotiation context injected alongside system prompt
        live_context_lines = [
            f"\n[BỐI CẢNH PHIÊN CHAT HIỆN TẠI]",
            f"- Tên khách hàng: {customer_name}",
            f"- Giới tính nhận diện: {gender_info['gender']} (nguồn: {gender_info['source']}) -> BẮT BUỘC xưng 'em' và gọi khách là '{gender_info['pronoun']}'!",
        ]
        if videos_to_send:
            v_labels = ", ".join(v["label"] for v in videos_to_send)
            live_context_lines.append(
                f"- HỆ THỐNG SẼ TỰ ĐỘNG GỬI KÈM VIDEO THỰC TẾ NGAY BÊN DƯỚI TIN NHẮN NÀY: {v_labels}. "
                f"Hãy nhắc nhẹ khách xem video thực tế mẫu bên dưới để cảm nhận rõ chi tiết nhé!"
            )
        if recommended_tpl:
            vids = ", ".join(recommended_tpl.get("video_labels") or [])
            live_context_lines.append(
                f"- MẪU TRẢ LỜI NHANH PHÙ HỢP NHẤT: `{recommended_tpl['shortcut']}` ({recommended_tpl['name']}). "
                f"Hãy sử dụng sát nội dung mẫu này theo đúng xưng hô '{gender_info['pronoun']}'"
                + (f" và ghi chú kèm video: {vids}" if vids else "")
            )
        if phones:
            live_context_lines.append(
                f"- Khách vừa gửi SĐT: {', '.join(phones)} -> Hãy xác nhận lại đơn hàng, giá chốt và SĐT thật lịch sự!"
            )
        if matched_products:
            live_context_lines.append("- Sản phẩm khách đang hỏi:")
            for p in matched_products:
                if p["status"] == "active":
                    ask_val = int(p.get("ask_price") or 0)
                    tier_policy = "GIỮ GIÁ CỨNG (>3tr5)" if ask_val > 3_500_000 else "Dễ giảm giá hơn (≤3tr5)"
                    live_context_lines.append(
                        f"  * {p['name']} [ĐANG MỞ BÁN | {tier_policy}] | Giá chào: {format_vnd(p['ask_price'])} | "
                        f"Ưu đãi mềm: {format_vnd(p['soft_discount_price'])} | "
                        f"GIÁ SÀN TUYỆT ĐỐI: {format_vnd(p['floor_price'])} | Ghi chú: {p.get('negotiation_notes', '')}"
                    )
                elif p["status"] in ("inactive", "out_of_stock"):
                    live_context_lines.append(
                        f"  * {p['name']} [NGỪNG BÁN / HẾT HÀNG] -> Báo khéo đã hết/ngừng mẫu này và gợi ý sản phẩm đang mở bán khác."
                    )
                else:
                    live_context_lines.append(
                        f"  * {p['name']} [CHỜ CHỦ SHOP CHỐT GIÁ] -> Hỏi nhu cầu & xin SĐT để tư vấn viên kiểm tra giá tốt nhất báo lại."
                    )
        if customer_offers:
            offers_str = ", ".join(format_vnd(a) for a, _ in customer_offers)
            live_context_lines.append(f"- Khách vừa đề cập mức giá: {offers_str}")

        full_system_prompt = system_prompt + "\n" + "\n".join(live_context_lines)

        api_key = settings.get("gemini_api_key", "").strip()
        model = settings.get("gemini_model", "gemini-3.5-flash-lite")
        engine_used = "local_negotiator"
        warning = ""

        if api_key:
            try:
                client = GeminiClient(api_key=api_key, model=model)
                gemini_contents = []
                for turn in history[-14:]:
                    role = "model" if turn.get("role") in ("shop", "bot", "model", "assistant") else "user"
                    txt = (turn.get("text") or "").strip()
                    if txt:
                        gemini_contents.append({"role": role, "parts": [{"text": txt}]})
                gemini_contents.append({"role": "user", "parts": [{"text": customer_message}]})
                raw_reply = client.generate_content(
                    contents=gemini_contents,
                    system_instruction=full_system_prompt,
                    temperature=0.35,
                    max_output_tokens=1536,
                )
                engine_used = f"gemini:{model}"
            except GeminiAPIError as e:
                warning = f"Lỗi Gemini API ({e}), chuyển sang bộ đàm phán dự phòng."
                raw_reply = self._offline_negotiate(
                    history, customer_message, gender_info["pronoun"], matched_products, products, phones, customer_offers, recommended_tpl
                )
        else:
            raw_reply = self._offline_negotiate(
                history, customer_message, gender_info["pronoun"], matched_products, products, phones, customer_offers, recommended_tpl
            )

        final_reply, guardrail_triggered, guardrail_reason = enforce_floor_price_guardrail(
            raw_reply, matched_products
        )

        # Determine active negotiation tier for UI transparency
        tier = self._detect_tier(final_reply, matched_products, phones)

        return {
            "reply": final_reply,
            "engine": engine_used,
            "warning": warning,
            "gender_info": gender_info,
            "recommended_template": (
                {
                    "shortcut": recommended_tpl["shortcut"],
                    "name": recommended_tpl["name"],
                    "video_labels": recommended_tpl.get("video_labels") or [],
                }
                if recommended_tpl
                else None
            ),
            "matched_products": [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "status": p["status"],
                    "ask_price": p["ask_price"],
                    "soft_discount_price": p["soft_discount_price"],
                    "floor_price": p["floor_price"],
                }
                for p in matched_products
            ],
            "phones_captured": phones,
            "videos_to_send": videos_to_send,
            "negotiation_tier": tier,
            "guardrail_triggered": guardrail_triggered,
            "guardrail_reason": guardrail_reason,
        }

    def _detect_tier(
        self,
        reply_text: str,
        matched_products: List[Dict[str, Any]],
        phones: List[str],
    ) -> str:
        if phones:
            return "chot_don_sdt"
        active = [p for p in matched_products if p["status"] == "active"]
        if not active:
            if matched_products and matched_products[0]["status"] in ("inactive", "out_of_stock"):
                return "bao_ngung_ban"
            return "tu_van_chung"
        p = active[0]
        prices = [a for a, _ in extract_vnd_prices(reply_text)]
        if p.get("floor_price") and any(abs(a - p["floor_price"]) <= 10_000 for a in prices):
            return "tang_3_gia_san"
        if p.get("soft_discount_price") and any(abs(a - p["soft_discount_price"]) <= 10_000 for a in prices):
            return "tang_2_uu_dai_mem"
        if p.get("ask_price") and any(abs(a - p["ask_price"]) <= 10_000 for a in prices):
            return "tang_1_gia_chao"
        return "tu_van_gia_tri"

    def _offline_negotiate(
        self,
        history: List[Dict[str, str]],
        customer_message: str,
        customer_name: str,
        matched_products: List[Dict[str, Any]],
        all_products: List[Dict[str, Any]],
        phones: List[str],
        customer_offers: List[Tuple[int, str]],
        recommended_tpl: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Smart deterministic 3-tier negotiation engine for instant testing without an API key."""
        lower = customer_message.lower()
        active_catalog = [p for p in all_products if p["status"] == "active"]

        if recommended_tpl and not phones and not customer_offers:
            vids = recommended_tpl.get("video_labels") or []
            vid_note = f"\n\n[Đính kèm video mẫu: {', '.join(vids)}]" if vids else ""
            return f"[Dùng mẫu {recommended_tpl['shortcut']}]\n{recommended_tpl['content']}{vid_note}"

        # 1. Phone captured -> confirm order warmly!
        if phones:
            prod_str = matched_products[0]["name"] if matched_products else "sản phẩm mình vừa trao đổi"
            return (
                f"Dạ em đã ghi nhận SĐT **{phones[0]}** của {customer_name} cho đơn **{prod_str}** rồi ạ! "
                f"Bên em sẽ kiểm tra kỹ hàng và gọi xác nhận địa chỉ gửi ngay trong hôm nay cho mình nhé. Em cảm ơn {customer_name} nhiều ạ!"
            )

        # 2. Check FAQ match first
        kp = self.db.get_knowledge_profile()
        for item in kp.get("faq") or []:
            q_tokens = [t for t in _fold_vi(item.get("question", "")).split() if len(t) >= 3]
            m_folded = _fold_vi(customer_message)
            if q_tokens and sum(1 for t in q_tokens if t in m_folded) >= max(2, len(q_tokens) // 2):
                return item["answer"]

        # 3. Matched product handling
        if matched_products:
            p = matched_products[0]
            if p["status"] in ("inactive", "out_of_stock"):
                alt_text = ""
                if active_catalog:
                    alts = ", ".join(f"{a['name']} ({format_vnd(a['ask_price'])})" for a in active_catalog[:2])
                    alt_text = f" Hiện bên em đang có sẵn các mẫu rất đẹp như: {alts}. "
                return (
                    f"Dạ em chào {customer_name} ạ! Mẫu **{p['name']}** hiện bên em đã ngừng kinh doanh / tạm hết hàng rồi ạ."
                    f"{alt_text}{customer_name} có muốn em tư vấn chi tiết mẫu đang mở bán không ạ?"
                )

            if p["status"] == "pending_review" or p.get("floor_price") is None:
                return (
                    f"Dạ em chào {customer_name} ạ! Với mẫu **{p['name']}**, để em kiểm tra nhanh kho và xin mức ưu đãi tốt nhất cho mình nhé. "
                    f"{customer_name} cho em xin SĐT để tư vấn viên gọi báo giá chuẩn ngay ạ!"
                )

            ask = int(p.get("ask_price") or p["floor_price"])
            floor = int(p["floor_price"])
            soft = int(p.get("soft_discount_price") or round((ask + floor) / 2 / 10_000) * 10_000)
            soft = max(floor, min(ask, soft))
            note_extra = f" ({p['negotiation_notes']})" if p.get("negotiation_notes") else ""

            # Count prior bargaining rounds in history
            bargain_keywords = ("bớt", "giảm", "cao", "đắt", "căng", "rẻ", "chỗ khác", "mặc cả", "fix", "được không", "được ko")
            prior_bargains = sum(
                1
                for h in history
                if h.get("role") in ("user", "customer")
                and (any(k in h.get("text", "").lower() for k in bargain_keywords) or extract_vnd_prices(h.get("text", "")))
            )
            is_bargaining = any(k in lower for k in bargain_keywords) or bool(customer_offers)

            # Customer gave a specific price offer (ignore repeating the ask price while complaining it's too high!)
            complaint_words = ("cao", "đắt", "mắc", "căng", "bớt", "giảm", "chỗ khác")
            is_complaining_about_ask = (
                bool(customer_offers)
                and customer_offers[0][0] >= ask
                and any(w in lower for w in complaint_words)
            )
            if customer_offers and not is_complaining_about_ask:
                offer = customer_offers[0][0]
                if offer >= ask:
                    return (
                        f"Dạ quá tuyệt vời ạ! **{p['name']}** giá **{format_vnd(ask)}**{note_extra}. "
                        f"{customer_name} gửi giúp em SĐT và địa chỉ nhận hàng để em lên đơn ngay nhé!"
                    )
                if offer >= soft:
                    return (
                        f"Dạ {customer_name} thiện chí quá nên em hỗ trợ chốt đẹp mức **{format_vnd(offer)}** cho **{p['name']}**{note_extra} ạ! "
                        f"{customer_name} nhắn em SĐT và địa chỉ giao hàng để em giữ mẫu đẹp nhất cho mình nhé!"
                    )
                if offer >= floor:
                    if prior_bargains == 0 and soft > offer:
                        return (
                            f"Dạ **{p['name']}** bên em hàng tuyển chọn chất lượng cao nên mức {format_vnd(offer)} hơi sát quá ạ. "
                            f"Em xin phép giảm thiện chí còn **{format_vnd(soft)}**{note_extra}, {customer_name} xem ưng thì chốt giúp em nhé!"
                        )
                    return (
                        f"Dạ thôi quý {customer_name} nhiệt tình chốt nhanh nên em xin sếp hỗ trợ hết nấc mức **{format_vnd(offer)}** cho **{p['name']}**{note_extra} luôn ạ! "
                        f"{customer_name} gửi em SĐT và địa chỉ để em xác nhận đơn ngay nhé!"
                    )
                # Offer strictly below floor price -> HOLD FIRM AT FLOOR PRICE!
                return (
                    f"Dạ mức {format_vnd(offer)} thực sự chưa đủ giá vốn hàng tuyển bên em đâu {customer_name} ơi. "
                    f"Em đã cố gắng xin hỗ trợ hết cỡ cho **{p['name']}** là mức cuối cùng **{format_vnd(floor)}**{note_extra}, "
                    f"thấp hơn mức này bên em không bán được nữa ạ. "
                    f"{customer_name} chốt mức {format_vnd(floor)} thì gửi em SĐT để em ưu tiên chọn mẫu đẹp nhất cho mình nhé!"
                )

            if is_bargaining:
                if prior_bargains == 0 and soft < ask:
                    return (
                        f"Dạ **{p['name']}** bên em cam kết hàng chuẩn chất lượng, chọn lọc kỹ từng chi tiết ạ. "
                        f"Mình thiện chí lấy hôm nay em xin phép giảm riêng còn **{format_vnd(soft)}**{note_extra} ạ! "
                        f"{customer_name} lấy thì cho em xin SĐT nhé!"
                    )
                return (
                    f"Dạ em hỗ trợ hết nấc mức ưu đãi cuối cùng cho **{p['name']}** là **{format_vnd(floor)}**{note_extra} ạ. "
                    f"Đây là mức tốt nhất bên em có thể chốt rồi, {customer_name} gửi em SĐT + địa chỉ để em giữ hàng cho mình nhé!"
                )

            # First inquiry -> Quote ask price
            return (
                f"Dạ em chào {customer_name} ạ! Mẫu **{p['name']}** bên em đang có sẵn, "
                f"giá **{format_vnd(ask)}**{note_extra}. "
                f"{customer_name} đang tìm mua để dùng hay làm quà tặng để em tư vấn chi tiết hơn ạ?"
            )

        # 4. General greeting / catalog overview
        if active_catalog:
            top_list = "\n".join(
                f"• {p['name']}: {format_vnd(p['ask_price'])}" for p in active_catalog[:5]
            )
            return (
                f"Dạ em chào {customer_name} ạ! Hiện bên em đang mở bán các sản phẩm nổi bật sau:\n"
                f"{top_list}\n"
                f"{customer_name} đang quan tâm mẫu nào để em tư vấn chi tiết và báo ưu đãi tốt nhất ạ?"
            )
        return (
            f"Dạ em chào {customer_name} ạ! Em có thể hỗ trợ tư vấn sản phẩm nào cho mình hôm nay ạ?"
        )
