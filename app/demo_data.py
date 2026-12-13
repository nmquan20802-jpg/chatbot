"""Realistic Vietnamese Pancake conversation dataset for instant offline testing."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from .db import Database
from .phone_utils import extract_vn_phones


def _ts(days_ago: int, hour: int, minute: int) -> tuple:
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    dt = dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), int(dt.timestamp())


def load_demo_dataset(db: Database) -> Dict[str, Any]:
    """Seed realistic Vietnamese negotiation conversations (with and without phone numbers)."""
    page_id = "demo_page_1001"
    conversations: List[Dict[str, Any]] = [
        {
            "id": "demo_conv_01",
            "customer_id": "cust_01",
            "customer_name": "Anh Minh Tuấn",
            "tags": ["Đã chốt", "Có SĐT"],
            "days_ago": 2,
            "messages": [
                ("customer", "Shop ơi vòng trầm hương 108 hạt 6ly giá sao ạ?"),
                ("shop", "Dạ em chào anh Tuấn ạ! Vòng Trầm Hương 108 Hạt 6ly chuẩn trầm tự nhiên thơm dịu bên em đang báo giá 1.500.000đ, tặng kèm hộp gỗ sang trọng và miễn phí vận chuyển anh nhé."),
                ("customer", "1tr5 hơi cao shop ơi, chỗ khác bán có 1tr1 thôi. Shop bớt mạnh chút em lấy luôn"),
                ("shop", "Dạ hàng bên em là trầm tốc vườn già dầu tự nhiên, không ép dầu hóa chất nên đeo càng lâu càng thơm ạ. Anh thiện chí lấy hôm nay em xin phép giảm riêng cho anh còn 1.250.000đ nhé!"),
                ("customer", "1tr150 đi shop, em chuyển khoản luôn cho nhanh"),
                ("shop", "Dạ anh chuyển khoản trước em tri ân hết cỡ để anh 1.150.000đ và freeship luôn ạ. Anh cho em xin SĐT và địa chỉ để em giữ vòng đẹp nhất cho mình nhé!"),
                ("customer", "Ok chốt nha em, sdt anh 0912.345.678, giao về 45 Lê Lợi Q1"),
                ("shop", "Dạ em đã nhận SĐT 0912345678 của anh Tuấn ạ. Bên em kiểm vòng và gọi xác nhận gửi ngay trong hôm nay ạ!"),
            ],
        },
        {
            "id": "demo_conv_02",
            "customer_id": "cust_02",
            "customer_name": "Chị Thanh Hương",
            "tags": ["Đã chốt", "Khách quen"],
            "days_ago": 5,
            "messages": [
                ("customer", "Em ơi chị muốn hỏi Vòng Trầm Hương 108 Hạt 6ly với Nụ Trầm Hương Cao Cấp hộp 50 nụ"),
                ("shop", "Dạ em chào chị Hương ạ! Vòng Trầm Hương 108 Hạt 6ly giá 1.450.000đ, còn Nụ Trầm Hương Cao Cấp hộp 50 nụ giá 450.000đ chị nhé."),
                ("customer", "Chị lấy cả 2 món có giảm không em? Trước chị mua bên em 1 lần rồi đó"),
                ("shop", "Dạ khách quen mua combo em giảm đẹp luôn ạ! Vòng 108 hạt em để chị 1.050.000đ (giá cực ưu đãi khách cũ), Nụ trầm em để 350.000đ. Tổng 2 món 1.400.000đ em tặng thêm lư xông mini luôn ạ!"),
                ("customer", "Nghe ưng quá, chốt chị nha. Gọi số 0987 654 321 giúp chị"),
                ("shop", "Dạ em cảm ơn chị Hương nhiều ạ, em lưu đơn số 0987654321 và đóng gói gửi chị ngay nhé!"),
            ],
        },
        {
            "id": "demo_conv_03",
            "customer_id": "cust_03",
            "customer_name": "Anh Hoàng Nam",
            "tags": ["Đã chốt"],
            "days_ago": 9,
            "messages": [
                ("customer", "Mẫu Vòng Trầm Hương 108 Hạt 6ly có đeo đi tắm được không shop? Giá bao nhiêu?"),
                ("shop", "Dạ em chào anh Nam ạ! Trầm tự nhiên mình nên tháo ra khi tắm hoặc dính xà phòng để giữ mùi thơm bền nhất anh nhé, còn dính nước mưa nhẹ thì lau khô là bình thường ạ. Mẫu này giá 1.500.000đ ạ."),
                ("customer", "Bớt chút đi shop, 1tr3 được không?"),
                ("shop", "Dạ anh mở hàng sáng nay em chốt nhanh cho anh 1.300.000đ miễn ship ạ. Anh gửi em SĐT với địa chỉ nhé!"),
                ("customer", "0903112233, ship Quận 7 giúp mình"),
                ("shop", "Dạ em nhận đơn anh Nam 0903112233 rồi ạ!"),
            ],
        },
        {
            "id": "demo_conv_04",
            "customer_id": "cust_04",
            "customer_name": "Chị Ngọc Lan",
            "tags": ["Đã chốt", "Có SĐT"],
            "days_ago": 12,
            "messages": [
                ("customer", "Shop ơi Tượng Phật Di Lặc Gỗ Bách Xanh cao 25cm còn không? Báo giá giúp mình"),
                ("shop", "Dạ em chào chị Lan ạ! Tượng Phật Di Lặc Gỗ Bách Xanh 25cm đục tay nguyên khối bên em đang sẵn 2 pho rất đẹp, giá 3.200.000đ ạ."),
                ("customer", "Ui 3tr2 hơi căng quá, 2tr5 bán không shop? Mình mua tặng tân gia"),
                ("shop", "Dạ pho này gỗ Bách Xanh Mộc Châu thơm nức nguyên khối nên 2tr5 chưa đủ công thợ chị ơi. Chị mua làm quà tân gia em hỗ trợ nhiệt tình bớt còn 2.750.000đ và tặng hộp nhung đỏ đi biếu rất sang ạ."),
                ("customer", "2tr6 đi em, ok chị gửi sdt luôn"),
                ("shop", "Dạ thôi em quý chị lắm nên chốt nhanh 2.650.000đ hết nấc luôn chị nhé, thấp hơn nữa em không xin được sếp đâu ạ!"),
                ("customer", "Rồi chốt 2tr650 nhé, số chị 0938-445-566"),
                ("shop", "Dạ em cảm ơn chị Lan, em chốt Tượng Phật Di Lặc Gỗ Bách Xanh 25cm giá 2.650.000đ qua số 0938445566 ạ!"),
            ],
        },
        {
            "id": "demo_conv_05",
            "customer_id": "cust_05",
            "customer_name": "Anh Đức Huy",
            "tags": ["Đã chốt"],
            "days_ago": 15,
            "messages": [
                ("customer", "Tượng Phật Di Lặc Gỗ Bách Xanh 25cm và Lư Xông Trầm Đồng Hun giá sao bạn?"),
                ("shop", "Dạ chào anh Huy ạ! Tượng Di Lặc Gỗ Bách Xanh 25cm giá 3.000.000đ, còn Lư Xông Trầm Đồng Hun giá 680.000đ anh nhé."),
                ("customer", "Mình lấy Lư Xông Trầm Đồng Hun trước thôi, 550k được ko?"),
                ("shop", "Dạ lư đồng hun đúc dày nặng tay lắm anh ạ, em giảm anh còn 580.000đ và tặng thêm 10 nụ trầm dùng thử nhé!"),
                ("customer", "Ok gửi mình 1 cái, 0369887766"),
                ("shop", "Dạ em cảm ơn anh Huy, em đã lưu SĐT 0369887766 ạ!"),
            ],
        },
        {
            "id": "demo_conv_06",
            "customer_id": "cust_06",
            "customer_name": "Chị Mai Phương",
            "tags": ["Đã chốt"],
            "days_ago": 20,
            "messages": [
                ("customer", "Nụ Trầm Hương Cao Cấp hộp 50 nụ cháy được bao lâu shop? Có cay mắt không?"),
                ("shop", "Dạ em chào chị Phương! Mỗi nụ cháy khoảng 18-20 phút, làm từ 100% bột trầm nguyên chất và keo bời lời tự nhiên nên khói êm, thơm ngọt hậu, tuyệt đối không cay mắt đâu ạ. Giá 450.000đ/hộp 50 nụ ạ."),
                ("customer", "Mình mua 2 hộp thì tính sao?"),
                ("shop", "Dạ chị lấy 2 hộp em tính giá ưu đãi 380.000đ/hộp (tổng 760.000đ) và miễn ship toàn quốc ạ!"),
                ("customer", "Ok giao mình 2 hộp nhé, sdt 0868123999"),
                ("shop", "Dạ em đã ghi nhận đơn 2 hộp Nụ Trầm Hương Cao Cấp của chị Phương - SĐT 0868123999 ạ!"),
            ],
        },
        {
            "id": "demo_conv_07",
            "customer_id": "cust_07",
            "customer_name": "Anh Quốc Bảo",
            "tags": ["Hàng cũ"],
            "days_ago": 28,
            "messages": [
                ("customer", "Shop còn Chuỗi Hạt Huyết Long 12ly bản Tết không?"),
                ("shop", "Dạ em chào anh Bảo, Chuỗi Hạt Huyết Long 12ly bản Tết hiện bên em còn đúng 1 sợi xả kho 520.000đ (giá cũ 750.000đ) ạ, bán xong đợt này là bên em ngừng làm mẫu này luôn."),
                ("customer", "Để anh 450k anh lấy nốt cho"),
                ("shop", "Dạ xả nốt sợi cuối em để anh 450.000đ luôn ạ. Anh nhắn em SĐT nhận hàng nhé!"),
                ("customer", "0777223344 nhé shop"),
                ("shop", "Dạ em chốt cho anh Bảo SĐT 0777223344 ạ!"),
            ],
        },
        {
            "id": "demo_conv_08",
            "customer_id": "cust_08",
            "customer_name": "Khách hỏi dạo (Chưa có SĐT)",
            "tags": ["Chưa chốt"],
            "days_ago": 3,
            "messages": [
                ("customer", "Vòng trầm bao nhiêu tiền vậy shop?"),
                ("shop", "Dạ em chào anh/chị ạ! Bên em có Vòng Trầm Hương 108 Hạt 6ly giá 1.500.000đ, tặng hộp gỗ và miễn ship. Anh/chị đang tìm cho nam hay nữ đeo ạ?"),
                ("customer", "Ok để mình tham khảo thêm nhé"),
            ],
        },
        {
            "id": "demo_conv_09",
            "customer_id": "cust_09",
            "customer_name": "Anh Thành Đạt (Quá cũ - 95 ngày trước)",
            "tags": ["Đã chốt"],
            "days_ago": 95,
            "messages": [
                ("customer", "Lư Xông Trầm Đồng Hun còn hàng không shop?"),
                ("shop", "Dạ Lư Xông Trầm Đồng Hun giá 650.000đ anh nhé."),
                ("customer", "Để anh 600k nha, sdt 0911000222"),
                ("shop", "Dạ em chốt 600k gửi anh Đạt qua số 0911000222 ạ!"),
            ],
        },
    ]

    total_msgs = 0
    phone_count = 0
    for c in conversations:
        msgs = []
        all_phones: List[str] = []
        base_hour = 9
        for idx, (role, text) in enumerate(c["messages"]):
            iso, ts = _ts(c["days_ago"], base_hour, 10 + idx * 3)
            for p in extract_vn_phones(text):
                if p not in all_phones:
                    all_phones.append(p)
            msgs.append(
                {
                    "id": f"{c['id']}_m{idx+1}",
                    "sender_role": role,
                    "sender_id": page_id if role == "shop" else c["customer_id"],
                    "sender_name": "Tư vấn viên Shop" if role == "shop" else c["customer_name"],
                    "text": text,
                    "attachments": [],
                    "inserted_at": iso,
                    "inserted_ts": ts,
                }
            )
        has_phone = bool(all_phones)
        if has_phone:
            phone_count += 1
        db.upsert_conversation(
            {
                "id": c["id"],
                "page_id": page_id,
                "customer_id": c["customer_id"],
                "customer_name": c["customer_name"],
                "type": "INBOX",
                "has_phone": has_phone,
                "phones": all_phones,
                "tags": c["tags"],
                "snippet": msgs[-1]["text"][:140],
                "last_message_at": msgs[-1]["inserted_at"],
                "last_message_ts": msgs[-1]["inserted_ts"],
                "message_count": len(msgs),
                "raw": {"demo": True},
            }
        )
        db.upsert_messages(c["id"], msgs)
        total_msgs += len(msgs)

    db.update_settings(
        {
            "shop_name": "Trầm Hương & Đồ Phong Thủy An Nhiên (Demo)",
            "shop_industry": "Trầm hương, vòng phong thủy & đồ gỗ mỹ nghệ",
            "pancake_page_id": page_id,
            "pancake_page_name": "Trầm Hương An Nhiên (Demo Page)",
        }
    )

    return {
        "loaded_conversations": len(conversations),
        "phone_conversations": phone_count,
        "loaded_messages": total_msgs,
    }
