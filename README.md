# Pancake AI Sales Analyzer & Negotiation Chatbot

Hệ thống AI trọn gói cho shop bán hàng trên **Pancake (`pages.fm`)** có đặc thù **sản phẩm thương lượng / mặc cả giá**:

1. **Kết nối & Lọc hội thoại có SĐT theo mốc thời gian lần cuối trò chuyện**: Tự động đồng bộ từ Pancake Public API (`v1`/`v2`), kết hợp metadata `has_phone` và bộ tách SĐT Việt Nam trong tin nhắn.
2. **Khai phá toàn bộ sản phẩm & Lọc lịch sử báo giá / giảm giá tùy hứng**: Tự động tìm tất cả sản phẩm shop từng tư vấn (và đồng bộ thêm từ Pancake POS nếu có), thống kê Min – Trung vị – Max cùng toàn bộ bằng chứng giá chào / giá mặc cả / giá chốt.
3. **AI Hỏi ngược chủ shop chốt mở bán & Mức giá cuối cùng (Giá sàn)**: Sinh câu hỏi riêng cho từng sản phẩm để bạn duyệt sản phẩm đang mở bán và khóa 3 tầng giá: **Giá chào ban đầu → Giá ưu đãi mềm → Giá sàn cuối cùng (Floor Price)**.
4. **Học văn phong, FAQ & Kịch bản bán hàng hoàn thiện nhất**: Dùng Google Gemini API (kèm bộ dự phòng nội bộ để test ngay) tổng hợp từ các ca đã chốt được SĐT thành **Master System Prompt** tự động cập nhật mỗi khi bạn đổi giá.
5. **AI Chatbot đàm phán 3 tầng giá + Màng bảo vệ giá sàn (Guardrail)**: Hậu kiểm toán học mọi con số giá trong câu trả lời của AI để đảm bảo tuyệt đối không bán thấp hơn giá sàn đã chốt.
6. **Chế độ kép & Human Handover**: Test mặc cả trong Phòng Sandbox → Chế độ Copilot gợi ý → Tự động trả lời 100% qua Pancake Webhook (`reply_inbox`), tự động tạm dừng bot ngay khi phát hiện nhân viên shop nhắn tay.

---

## Khởi chạy nhanh (Không cần cài thêm thư viện ngoài!)

Yêu cầu duy nhất: **Python 3.9+** (đã có sẵn trên macOS/Linux).

```bash
cd /Users/quan/.gemini/antigravity/scratch/pancake-ai-chatbot
python3 run.py
```

Mở trình duyệt tại: **http://127.0.0.1:8787**

> 💡 **Trải nghiệm ngay trong 10 giây:** Bấm nút **"⚡ Chạy thử ngay với dữ liệu mẫu"** ở Tab 1 để xem toàn bộ luồng lọc hội thoại có SĐT → AI khai phá sản phẩm & giá giảm tùy hứng → AI hỏi ngược chốt giá sàn → Test mặc cả & Guardrail!

---

## Hướng dẫn kết nối dữ liệu thật

### 1. Lấy Pancake API Token (`pages.fm`)
- **Cách 1 (Nhanh nhất — Page Access Token):**
  1. Đăng nhập [pages.fm](https://pages.fm) và mở Fanpage cần kết nối.
  2. Vào **Cài đặt (Settings)** → **Công cụ (Tools)** → **Public API access token**.
  3. Sao chép **Page ID** và **Page Access Token**, dán vào **Tab 1** rồi bấm **Lưu toàn bộ cấu hình**.
- **Cách 2 (Dùng User Access Token để tự chọn Page):**
  1. Vào **Tài khoản** → **Cài đặt cá nhân** → Sao chép **API Access Token**.
  2. Dán vào ô **Pancake User Access Token** ở Tab 1 → bấm **Lấy DS Page** → chọn Fanpage → bấm **Tạo Page Token**.

### 2. Lấy Google Gemini API Key
1. Truy cập [aistudio.google.com/apikey](https://aistudio.google.com/apikey) và tạo API Key.
2. Dán vào ô **Google Gemini API Key** ở Tab 1 → bấm **Kiểm tra Key** → **Lưu**.

### 3. Bật Webhook tự động trả lời trên Pancake
1. Khi chạy trên máy cá nhân, mở một đường hầm HTTPS công khai bằng Cloudflare Tunnel hoặc ngrok:
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8787
   ```
   (Hoặc triển khai lên VPS / Render / Railway bằng `Dockerfile` đính kèm.)
2. Dán đường dẫn `https://<domain-cua-ban>/webhook/pancake` vào mục **Cài đặt → Webhook** trên Pancake (bật sự kiện tin nhắn `messaging`).
3. Vào **Tab 6 (Webhook & Handover)**, chọn chế độ **Auto 100%** (hoặc **Copilot** nếu muốn nhân viên duyệt trước).

---

## Chạy bộ kiểm thử tự động

```bash
python3 -m unittest discover -s tests -v
```
