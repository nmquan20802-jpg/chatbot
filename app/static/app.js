/* Pancake AI Sales Analyzer & Negotiation Chatbot Frontend */

const state = {
  settings: {},
  stats: {},
  conversations: [],
  selectedConvId: null,
  products: [],
  knowledge: {},
  sandboxHistory: [],
  sandboxSentVideoKeys: [],
};

const TAB_META = {
  connect: [
    "1. Kết nối Pancake & Google Gemini",
    "Kết nối tài khoản Pancake (pages.fm), cấu hình Gemini AI và nạp hoặc đồng bộ lịch sử hội thoại.",
  ],
  conversations: [
    "2. Quét & Lọc Hội thoại có Số điện thoại",
    "Chọn khoảng thời gian lần cuối trò chuyện, lọc đúng khách đã để lại SĐT và chạy AI phân tích sâu.",
  ],
  pricing: [
    "3. Duyệt Sản phẩm & Chốt Mức Giá Cuối Cùng (Giá Sàn)",
    "AI báo cáo tất cả sản phẩm và biên độ giá giảm tùy hứng, đồng thời hỏi ngược để bạn chốt giá sàn tuyệt đối.",
  ],
  brain: [
    "4. Bộ não AI, FAQ & System Prompt Hoàn Thiện",
    "Văn phong, quy trình bán hàng, xử lý mặc cả và System Prompt tự động cập nhật theo giá bạn đã chốt.",
  ],
  sandbox: [
    "5. Phòng Test Mặc Cả (Sandbox)",
    "Kiểm thử thực tế trước khi đưa bot lên Pancake — kiểm tra đàm phán 3 tầng giá & lớp bảo vệ giá sàn.",
  ],
  webhook: [
    "6. Vận hành Pancake Webhook & Human Handover",
    "Quản lý chế độ Sandbox / Copilot / Tự động 100% và tự động dừng bot khi nhân viên nhảy vào tư vấn.",
  ],
};

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatVnd(val) {
  if (val === null || val === undefined || val === "") return "Chưa chốt";
  const num = Number(val);
  if (Number.isNaN(num)) return String(val);
  return num.toLocaleString("vi-VN") + "đ";
}

function toast(msg, type = "info") {
  const el = $("toast");
  el.textContent = msg;
  el.className = `toast show ${type}`;
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => {
    el.className = "toast";
  }, 4200);
}

async function api(url, method = "GET", body = null) {
  const opts = { method, headers: { Accept: "application/json" } };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function switchTab(tabId) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabId}`);
  });
  const [title, sub] = TAB_META[tabId] || ["", ""];
  $("page-title").textContent = title;
  $("page-subtitle").textContent = sub;

  if (tabId === "conversations") loadConversations();
  if (tabId === "pricing") loadProducts();
  if (tabId === "brain") loadKnowledge();
  if (tabId === "webhook") loadLogs();
}

function initDefaultDates() {
  const today = new Date();
  const past = new Date(today.getTime() - 35 * 86400 * 1000);
  const fmt = (d) => d.toISOString().slice(0, 10);
  $("filter-date-from").value = fmt(past);
  $("filter-date-to").value = fmt(today);
}

async function refreshDashboard() {
  const data = await api("/api/dashboard");
  state.stats = data.stats;
  state.settings = data.settings;
  state.knowledge = data.knowledge;

  $("kpi-phone-convs").textContent = state.stats.phone_conversations;
  $("kpi-total-convs").textContent = `trên tổng ${state.stats.total_conversations} hội thoại`;
  $("kpi-total-prods").textContent = state.stats.total_products;
  $("kpi-active-prods").textContent = `${state.stats.active_products} đang mở bán`;
  $("kpi-pending-prods").textContent = state.stats.pending_price_decisions;
  $("kpi-analyzed").textContent = state.stats.analyzed_conversations;
  $("kpi-paused").textContent = `${state.stats.paused_conversations} hội thoại đang Handover`;

  $("badge-phone-convs").textContent = state.stats.phone_conversations;
  $("badge-pending-price").textContent = state.stats.pending_price_decisions;
  if ($("badge-open-questions")) {
    $("badge-open-questions").textContent = state.stats.open_ai_questions ?? 0;
  }

  const mode = state.settings.bot_mode || "sandbox";
  const modeLabels = {
    sandbox: ["TEST", "Chế độ: Sandbox (Test)", "pill pill-blue"],
    copilot: ["COPILOT", "Chế độ: Copilot (Gợi ý)", "pill pill-amber"],
    auto: ["AUTO", "Chế độ: Tự động 100% (Live)", "pill pill-green"],
  };
  const [shortLbl, longLbl, pillCls] = modeLabels[mode] || modeLabels.sandbox;
  $("badge-bot-mode").textContent = shortLbl;
  $("status-mode-pill").textContent = longLbl;
  $("status-mode-pill").className = pillCls;

  // Populate settings inputs
  $("set-shop-name").value = state.settings.shop_name || "";
  $("set-shop-industry").value = state.settings.shop_industry || "";
  $("set-user-token").value = state.settings.pancake_user_token || "";
  $("set-page-id").value = state.settings.pancake_page_id || "";
  $("set-page-token").value = state.settings.pancake_page_token || "";
  $("set-pos-shop-id").value = state.settings.pancake_pos_shop_id || "";
  $("set-pos-api-key").value = state.settings.pancake_pos_api_key || "";
  $("set-gemini-key").value = state.settings.gemini_api_key || "";
  const savedModel = state.settings.gemini_model || "gemini-3.5-flash-lite";
  const modelSel = $("set-gemini-model");
  if (!Array.from(modelSel.options).some((o) => o.value === savedModel)) {
    const opt = document.createElement("option");
    opt.value = savedModel;
    opt.textContent = savedModel;
    modelSel.appendChild(opt);
  }
  modelSel.value = savedModel;
  $("set-neg-style").value = state.settings.negotiation_style || "linh_hoat_giu_gia";

  $("wh-bot-mode").value = mode;
  $("wh-handover-minutes").value = state.settings.handover_minutes || "60";
  $("wh-pause-on-phone").value = state.settings.handover_on_phone_captured || "1";
  $("webhook-url-display").textContent = `${window.location.origin}/webhook/pancake`;
}

// ---------- Conversations ----------
async function loadConversations() {
  const params = new URLSearchParams({
    only_with_phone: $("filter-only-phone").checked ? "true" : "false",
    date_from: $("filter-date-from").value || "",
    date_to: $("filter-date-to").value || "",
    search: $("filter-search").value.trim(),
  });
  const data = await api(`/api/conversations?${params.toString()}`);
  state.conversations = data.conversations || [];
  const listEl = $("conv-list");
  if (!state.conversations.length) {
    listEl.innerHTML = `<div class="empty-state">Không có hội thoại nào khớp điều kiện lọc hiện tại.</div>`;
    return;
  }
  listEl.innerHTML = state.conversations
    .map((c) => {
      const phonesHtml = (c.phones || [])
        .map((p) => `<span class="pill pill-green">📞 ${escapeHtml(p)}</span>`)
        .join(" ");
      const pausedHtml = c.is_bot_paused
        ? `<span class="pill pill-amber">⏸ Handover</span>`
        : "";
      const activeCls = c.id === state.selectedConvId ? "active" : "";
      return `
        <div class="conv-item ${activeCls}" data-cid="${escapeHtml(c.id)}">
          <div class="row" style="justify-content:space-between; margin-bottom:4px;">
            <b>${escapeHtml(c.customer_name)}</b>
            <span class="muted" style="font-size:11.5px;">${escapeHtml((c.last_message_at || "").slice(0, 10))}</span>
          </div>
          <div class="muted" style="font-size:12.5px; margin-bottom:6px;">${escapeHtml(c.snippet || "")}</div>
          <div class="row" style="gap:6px;">${phonesHtml} ${pausedHtml}</div>
        </div>
      `;
    })
    .join("");

  listEl.querySelectorAll(".conv-item").forEach((el) => {
    el.addEventListener("click", () => selectConversation(el.dataset.cid));
  });
}

async function selectConversation(cid) {
  state.selectedConvId = cid;
  document.querySelectorAll(".conv-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.cid === cid);
  });
  const data = await api(`/api/conversations/${encodeURIComponent(cid)}`);
  const c = data.conversation;
  const phonesStr = (c.phones || []).join(", ") || "Chưa có SĐT";
  const handoverBtn = c.is_bot_paused
    ? `<button class="btn btn-success btn-sm" onclick="toggleHandover('${escapeHtml(c.id)}','resume')">▶ Bật lại Bot</button>`
    : `<button class="btn btn-warning btn-sm" onclick="toggleHandover('${escapeHtml(c.id)}','pause')">⏸ Tạm dừng Bot</button>`;

  $("conv-detail").innerHTML = `
    <div class="card-header" style="margin-bottom:10px; border-bottom:1px solid var(--border); padding-bottom:10px;">
      <div>
        <h3 style="margin:0;">${escapeHtml(c.customer_name)}</h3>
        <div class="muted">SĐT: <b style="color:#4ade80">${escapeHtml(phonesStr)}</b> • Lần cuối: ${escapeHtml(c.last_message_at || "")} • ${c.message_count} tin nhắn</div>
      </div>
      ${handoverBtn}
    </div>
    <div class="msg-stream">
      ${(c.messages || [])
        .map(
          (m) => `
        <div class="bubble ${escapeHtml(m.sender_role)}">
          ${escapeHtml(m.text)}
          <div class="bubble-meta">${escapeHtml(m.sender_name || m.sender_role)} • ${escapeHtml((m.inserted_at || "").replace("T", " ").slice(0, 16))}</div>
        </div>
      `
        )
        .join("")}
    </div>
  `;
}

window.toggleHandover = async function (cid, action) {
  try {
    await api(`/api/conversations/${encodeURIComponent(cid)}/handover`, "POST", { action });
    toast(action === "pause" ? "Đã tạm dừng AI Chatbot cho hội thoại này." : "Đã bật lại AI Chatbot.", "success");
    await selectConversation(cid);
    await loadConversations();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

// ---------- Products & Floor Price Confirmation ----------
async function loadProducts() {
  const data = await api("/api/products");
  state.products = data.products || [];
  const container = $("products-list");
  if (!state.products.length) {
    container.innerHTML = `<div class="empty-state card">Chưa có sản phẩm nào. Hãy vào <b>Tab 2</b> và bấm <b>Chạy AI Phân Tích</b> để AI đọc hội thoại và tìm toàn bộ sản phẩm + mức giá mặc cả.</div>`;
    return;
  }

  container.innerHTML = state.products
    .map((p) => {
      const needsReview = !p.owner_confirmed || (p.status === "active" && !p.floor_price);
      const statusPill = {
        active: `<span class="pill pill-green">✅ Đang mở bán</span>`,
        inactive: `<span class="pill pill-red">⛔ Ngừng bán</span>`,
        out_of_stock: `<span class="pill pill-amber">📦 Tạm hết hàng</span>`,
        pending_review: `<span class="pill pill-amber">⏳ Chờ chủ shop chốt</span>`,
      }[p.status] || "";

      const evidenceHtml = (p.observed_prices || [])
        .map((ev) => {
          const roleLabel =
            ev.role === "gia_chot"
              ? `<span class="pill pill-green">Giá chốt</span>`
              : ev.role === "gia_mac_ca"
              ? `<span class="pill pill-amber">Mặc cả/Giảm</span>`
              : `<span class="pill pill-blue">Giá chào</span>`;
          return `
            <div class="evidence-item">
              <div>${roleLabel} <b>${escapeHtml(ev.customer_name || "")}</b>: ${escapeHtml(ev.note || "")}</div>
              <b style="white-space:nowrap; color:#93c5fd;">${formatVnd(ev.price)}</b>
            </div>
          `;
        })
        .join("");

      return `
        <div class="product-card ${needsReview ? "needs-review" : ""}" id="prod-card-${p.id}">
          <div class="card-header">
            <div>
              <h3 style="margin:0;">${escapeHtml(p.name)}</h3>
              <span class="muted">Nhắc tới ${p.mention_count} lần • Nguồn: ${escapeHtml(p.source)} ${
        p.aliases && p.aliases.length ? `• Tên khác: ${escapeHtml(p.aliases.join(", "))}` : ""
      }</span>
            </div>
            <div class="row">
              ${statusPill}
              <button class="btn btn-secondary btn-sm" onclick="cloneAsVariant(${p.id})">✂️ Tách phiên bản</button>
              <button class="btn btn-secondary btn-sm" onclick="mergeProductPrompt(${p.id})">🔀 Gộp SP</button>
              <button class="btn btn-secondary btn-sm" onclick="deleteProduct(${p.id})">Xóa</button>
            </div>
          </div>

          <div class="price-stats-bar">
            <div class="price-stat-item">
              <span>Giá từng giảm thấp nhất</span>
              <b style="color:#f87171">${formatVnd(p.min_observed_price)}</b>
            </div>
            <div class="price-stat-item">
              <span>Giá trung vị thực tế</span>
              <b style="color:#fbbf24">${formatVnd(p.median_observed_price)}</b>
            </div>
            <div class="price-stat-item">
              <span>Giá chào cao nhất</span>
              <b style="color:#4ade80">${formatVnd(p.max_observed_price)}</b>
            </div>
          </div>

          ${
            evidenceHtml
              ? `<details style="margin-bottom:10px;"><summary style="cursor:pointer; font-size:13px; color:#93c5fd;">Xem ${p.observed_prices.length} bằng chứng báo giá &amp; giảm giá tùy hứng trong chat</summary><div class="evidence-list" style="margin-top:8px;">${evidenceHtml}</div></details>`
              : ""
          }

          ${
            p.videos && p.videos.length
              ? `<div style="background:rgba(15,23,42,0.65); border:1px solid var(--border); border-radius:10px; padding:10px 12px; margin-bottom:12px;">
                  <div class="row" style="justify-content:space-between; margin-bottom:6px;">
                    <b style="font-size:13px; color:#93c5fd;">🎬 Video thực tế tự động gửi khi khách hỏi mẫu này (${p.videos.length} video)</b>
                    <button class="btn btn-secondary btn-sm" onclick="uploadProductVideosToPancake(${p.id})">☁️ Upload sẵn lên Pancake</button>
                  </div>
                  ${p.videos
                    .map(
                      (v, idx) => `
                    <div class="evidence-item" style="align-items:center; margin-bottom:4px;">
                      <div>
                        <b>${escapeHtml(v.label || "Video mẫu")}</b>
                        <span class="muted"> (${escapeHtml(v.size_mb || "?")} MB)</span>
                        ${v.conditional ? `<span class="pill pill-purple">Gửi khi khách hỏi: ${escapeHtml((v.trigger_keywords || []).join(", "))}</span>` : ""}
                        ${v.pancake_content_id ? `<span class="pill pill-green">✓ Đã cache Pancake</span>` : `<span class="pill pill-amber">Tự upload khi gửi</span>`}
                      </div>
                      <a href="/api/media/video?product_id=${p.id}&idx=${idx}" target="_blank" class="btn btn-secondary btn-sm" style="text-decoration:none;">▶ Xem video</a>
                    </div>
                  `
                    )
                    .join("")}
                </div>`
              : `<div class="muted" style="margin-bottom:10px;">🎬 Chưa gắn video thực tế cho sản phẩm này.</div>`
          }

          <div class="ai-question-box">
            <strong>🤖 AI hỏi ngược chủ shop:</strong>
            ${escapeHtml(p.pricing_question || "Bạn có còn mở bán sản phẩm này không và mức giá cuối cùng bạn muốn AI deal với khách là bao nhiêu?")}
          </div>

          <div class="grid-3">
            <div class="field">
              <label>Trạng thái mở bán</label>
              <select id="p-status-${p.id}">
                <option value="active" ${p.status === "active" || p.status === "pending_review" ? "selected" : ""}>✅ Đang mở bán (AI được chốt đơn)</option>
                <option value="inactive" ${p.status === "inactive" ? "selected" : ""}>⛔ Ngừng bán (AI báo hết &amp; hướng sang SP khác)</option>
                <option value="out_of_stock" ${p.status === "out_of_stock" ? "selected" : ""}>📦 Tạm hết hàng</option>
              </select>
            </div>
            <div class="field">
              <label>Tầng 1: Giá chào ban đầu (VNĐ)</label>
              <input type="number" id="p-ask-${p.id}" value="${p.ask_price ?? p.max_observed_price ?? ""}" placeholder="VD: 1500000" />
            </div>
            <div class="field">
              <label>Tầng 2: Giá ưu đãi mềm (VNĐ)</label>
              <input type="number" id="p-soft-${p.id}" value="${p.soft_discount_price ?? p.median_observed_price ?? ""}" placeholder="VD: 1300000" />
            </div>
          </div>

          <div class="grid-2">
            <div class="field">
              <label style="color:#fbbf24;">🔒 Tầng 3: MỨC GIÁ CUỐI CÙNG / GIÁ SÀN TUYỆT ĐỐI (VNĐ)</label>
              <input type="number" id="p-floor-${p.id}" value="${p.floor_price ?? ""}" placeholder="Nhập giá thấp nhất AI được phép deal..." style="border-color:rgba(245,158,11,0.7);" />
            </div>
            <div class="field">
              <label>Ghi chú ưu đãi / Quà tặng / Điều kiện freeship</label>
              <input type="text" id="p-notes-${p.id}" value="${escapeHtml(p.negotiation_notes || "")}" placeholder="VD: Tặng hộp gỗ, miễn ship khi CK trước..." />
            </div>
          </div>

          <div class="row" style="justify-content:flex-end;">
            <button class="btn btn-success" onclick="saveProductDecision(${p.id})">✅ Chốt sản phẩm &amp; Giá sàn này cho AI</button>
          </div>
        </div>
      `;
    })
    .join("");
}

window.saveProductDecision = async function (pid) {
  const status = $(`p-status-${pid}`).value;
  const ask = $(`p-ask-${pid}`).value;
  const soft = $(`p-soft-${pid}`).value;
  const floor = $(`p-floor-${pid}`).value;
  const notes = $(`p-notes-${pid}`).value;

  if (status === "active" && !floor) {
    toast("Vui lòng nhập MỨC GIÁ CUỐI CÙNG (Giá sàn) trước khi chốt mở bán!", "error");
    $(`p-floor-${pid}`).focus();
    return;
  }
  if (ask && floor && Number(floor) > Number(ask)) {
    toast("Giá sàn cuối cùng không nên cao hơn Giá chào ban đầu!", "error");
    return;
  }

  try {
    await api(`/api/products/${pid}`, "PUT", {
      status,
      ask_price: ask ? Number(ask) : null,
      soft_discount_price: soft ? Number(soft) : null,
      floor_price: floor ? Number(floor) : null,
      negotiation_notes: notes,
      owner_confirmed: true,
    });
    toast("Đã chốt giá sàn & tự động cập nhật bộ não AI Chatbot!", "success");
    await loadProducts();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.deleteProduct = async function (pid) {
  if (!confirm("Xóa sản phẩm này khỏi danh mục?")) return;
  try {
    await api(`/api/products/${pid}`, "DELETE");
    toast("Đã xóa sản phẩm.", "success");
    await loadProducts();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.uploadProductVideosToPancake = async function (pid) {
  try {
    toast("Đang upload video lên Pancake CDN (mất vài giây)...", "info");
    const res = await api(`/api/products/${pid}/videos/upload-pancake`, "POST", {});
    toast(`Đã upload & lưu cache ${res.uploaded.length} video lên Pancake thành công!`, "success");
    await loadProducts();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.cloneAsVariant = async function (pid) {
  const orig = state.products.find((x) => x.id === pid);
  if (!orig) return;
  const newName = prompt(`Tạo phiên bản riêng từ "${orig.name}". Nhập tên phiên bản mới:`, `${orig.name} (Phiên bản ...)`);
  if (!newName || !newName.trim()) return;
  const newAsk = prompt("Giá chào ban đầu (VNĐ) của phiên bản mới:", orig.ask_price || "");
  try {
    await api("/api/products", "POST", {
      name: newName.trim(),
      category: orig.category || "",
      description: orig.description || "",
      status: "pending_review",
      ask_price: newAsk ? Number(String(newAsk).replace(/\D/g, "")) : null,
      negotiation_notes: orig.negotiation_notes || "",
    });
    toast(`Đã tách thêm phiên bản "${newName.trim()}" — mời bạn chốt giá sàn cho phiên bản mới!`, "success");
    await loadProducts();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.mergeProductPrompt = async function (sourceId) {
  const src = state.products.find((x) => x.id === sourceId);
  if (!src) return;
  const others = state.products.filter((x) => x.id !== sourceId);
  if (!others.length) return;
  const menu = others.map((o) => `${o.id}: ${o.name}`).join("\n");
  const targetStr = prompt(`Gộp "${src.name}" vào sản phẩm chính nào? Nhập ID sản phẩm đích:\n\n${menu}`);
  if (!targetStr) return;
  const targetId = Number(targetStr.trim());
  if (!others.some((o) => o.id === targetId)) {
    toast("ID sản phẩm đích không hợp lệ.", "error");
    return;
  }
  try {
    await api("/api/products/merge", "POST", { source_id: sourceId, target_id: targetId });
    toast("Đã gộp sản phẩm trùng và cập nhật lại bộ não AI!", "success");
    await loadProducts();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

// ---------- Knowledge, AI Questions, Templates & Prompt ----------
async function loadKnowledge() {
  const data = await api("/api/knowledge");
  const kp = data.knowledge || {};
  state.knowledge = kp;
  state.questions = data.questions || [];
  state.templates = data.templates || [];

  renderAiQuestions();
  renderReplyTemplates();

  $("kp-industry").value = kp.industry_summary || "";
  $("kp-tone").value = kp.tone_and_voice || "";
  $("kp-playbook").value = kp.sales_playbook || "";
  $("kp-system-prompt").value = kp.system_prompt || "";

  const faqs = kp.faq || [];
  $("kp-faq-list").innerHTML = faqs.length
    ? faqs
        .map(
          (f) => `
      <div class="evidence-item" style="flex-direction:column; margin-bottom:6px;">
        <b style="color:#93c5fd;">Hỏi: ${escapeHtml(f.question)}</b>
        <span>Đáp: ${escapeHtml(f.answer)}</span>
      </div>`
        )
        .join("")
    : `<div class="muted">Chưa có FAQ nào. Hãy chạy AI Phân Tích ở Tab 2.</div>`;

  const objs = kp.objection_handling || [];
  $("kp-obj-list").innerHTML = objs.length
    ? objs
        .map(
          (o) => `
      <div class="evidence-item" style="flex-direction:column; margin-bottom:6px;">
        <b style="color:#fbbf24;">Khách: ${escapeHtml(o.objection)}</b>
        <span>Xử lý: ${escapeHtml(o.response)}</span>
      </div>`
        )
        .join("")
    : `<div class="muted">Chưa có kịch bản xử lý từ chối.</div>`;
}

function renderAiQuestions() {
  const el = $("ai-questions-list");
  if (!el) return;
  const qs = state.questions || [];
  if (!qs.length) {
    el.innerHTML = `<div class="muted">Hiện không còn thắc mắc nào. Bạn có thể bấm "+ Thêm quy tắc dạy AI" nếu muốn bổ sung thêm luật riêng.</div>`;
    return;
  }
  el.innerHTML = qs
    .map((q) => {
      const isOpen = q.status === "open";
      const badge = isOpen
        ? `<span class="pill pill-amber">⏳ Chờ bạn giải đáp</span>`
        : `<span class="pill pill-green">✅ Đã nạp vào Bộ não AI</span>`;
      return `
        <div class="product-card ${isOpen ? "needs-review" : ""}" style="padding:14px 16px; margin-bottom:10px;">
          <div class="row" style="justify-content:space-between; margin-bottom:6px;">
            <div class="row" style="gap:8px;">
              <span class="pill pill-blue">${escapeHtml(q.category)}</span>
              ${badge}
            </div>
            <button class="btn btn-secondary btn-sm" onclick="deleteAiQuestion(${q.id})">Xóa</button>
          </div>
          <div style="font-weight:600; font-size:14.5px; margin-bottom:4px;">${escapeHtml(q.question)}</div>
          ${q.evidence ? `<div class="muted" style="margin-bottom:8px;">📌 Bằng chứng từ chat: ${escapeHtml(q.evidence)}</div>` : ""}
          <div class="row" style="align-items:flex-end;">
            <textarea id="ai-q-ans-${q.id}" rows="2" placeholder="Nhập câu trả lời hoặc quy tắc bạn muốn AI tuân thủ..." style="flex:1">${escapeHtml(q.answer || "")}</textarea>
            <button class="btn btn-success btn-sm" onclick="saveAiQuestionAnswer(${q.id})">✅ Lưu &amp; Nạp vào AI</button>
          </div>
        </div>
      `;
    })
    .join("");
}

window.saveAiQuestionAnswer = async function (qid) {
  const ans = $(`ai-q-ans-${qid}`).value.trim();
  try {
    const res = await api(`/api/questions/${qid}`, "PUT", { answer: ans });
    $("kp-system-prompt").value = res.system_prompt || "";
    toast("Đã lưu câu trả lời & tự động nạp vào Master System Prompt!", "success");
    await loadKnowledge();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.deleteAiQuestion = async function (qid) {
  if (!confirm("Xóa mục câu hỏi/quy tắc này?")) return;
  try {
    await api(`/api/questions/${qid}`, "DELETE");
    toast("Đã xóa.", "success");
    await loadKnowledge();
    await refreshDashboard();
  } catch (e) {
    toast(e.message, "error");
  }
};

function renderReplyTemplates() {
  const el = $("reply-templates-list");
  if (!el) return;
  const tpls = state.templates || [];
  if (!tpls.length) {
    el.innerHTML = `<div class="muted">Chưa có mẫu trả lời nhanh nào. Bấm "+ Thêm mẫu mới" để tạo.</div>`;
    return;
  }
  el.innerHTML = tpls
    .map((t) => {
      const gPill =
        t.gender_target === "male"
          ? `<span class="pill pill-blue">♂ Khách NAM (anh)</span>`
          : t.gender_target === "female"
          ? `<span class="pill pill-purple">♀ Khách NỮ (chị)</span>`
          : `<span class="pill pill-green">⚥ Mọi khách</span>`;
      const segLbl = {
        under_3m: "Dưới 3tr",
        under_5m: "Dưới 5tr",
        over_5m: "Trên 5tr / Khổng lồ",
        general: "Chung",
      }[t.price_segment] || t.price_segment;
      const vidsStr = (t.video_labels || []).join(", ");
      return `
        <div class="product-card" style="padding:14px 16px; margin-bottom:10px;">
          <div class="row" style="justify-content:space-between; margin-bottom:8px;">
            <div class="row" style="gap:8px;">
              <code style="font-size:14px; font-weight:700;">${escapeHtml(t.shortcut)}</code>
              <b>${escapeHtml(t.name)}</b>
              ${gPill}
              <span class="pill pill-amber">${escapeHtml(segLbl)}</span>
            </div>
            <button class="btn btn-secondary btn-sm" onclick="deleteTemplate(${t.id})">Xóa</button>
          </div>
          <div class="field" style="margin-bottom:8px;">
            <label>Khi nào AI dùng mẫu này?</label>
            <input type="text" id="tpl-trig-${t.id}" value="${escapeHtml(t.trigger_condition || "")}" />
          </div>
          <div class="field" style="margin-bottom:8px;">
            <label>Nội dung trả lời mẫu</label>
            <textarea id="tpl-content-${t.id}" rows="4">${escapeHtml(t.content || "")}</textarea>
          </div>
          <div class="row" style="align-items:flex-end;">
            <div class="field" style="margin:0; flex:1;">
              <label>Danh sách Video mẫu đi kèm (ngăn cách bởi dấu phẩy)</label>
              <input type="text" id="tpl-vids-${t.id}" value="${escapeHtml(vidsStr)}" />
            </div>
            <button class="btn btn-success btn-sm" onclick="saveTemplate(${t.id})">💾 Lưu mẫu</button>
          </div>
        </div>
      `;
    })
    .join("");
}

window.saveTemplate = async function (tid) {
  const trigger = $(`tpl-trig-${tid}`).value.trim();
  const content = $(`tpl-content-${tid}`).value.trim();
  const vids = $(`tpl-vids-${tid}`).value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  try {
    const res = await api(`/api/templates/${tid}`, "PUT", {
      trigger_condition: trigger,
      content,
      video_labels: vids,
    });
    $("kp-system-prompt").value = res.system_prompt || "";
    toast("Đã cập nhật mẫu trả lời nhanh & đồng bộ vào AI!", "success");
    await loadKnowledge();
  } catch (e) {
    toast(e.message, "error");
  }
};

window.deleteTemplate = async function (tid) {
  if (!confirm("Xóa mẫu trả lời nhanh này?")) return;
  try {
    await api(`/api/templates/${tid}`, "DELETE");
    toast("Đã xóa mẫu.", "success");
    await loadKnowledge();
  } catch (e) {
    toast(e.message, "error");
  }
};

// ---------- Sandbox Chat ----------
function appendSandboxBubble(role, text, metaText = "") {
  const wrap = $("sandbox-messages");
  const div = document.createElement("div");
  div.className = `bubble ${role === "user" ? "customer" : "bot"}`;
  div.innerHTML = `${escapeHtml(text)}${metaText ? `<div class="bubble-meta">${escapeHtml(metaText)}</div>` : ""}`;
  wrap.appendChild(div);
  wrap.scrollTop = wrap.scrollHeight;
}

async function sendSandboxMessage(text) {
  const msg = (text || "").trim();
  if (!msg) return;
  $("sandbox-input").value = "";
  const custName = ($("sandbox-cust-name")?.value || "anh/chị").trim() || "anh/chị";
  const custGender = $("sandbox-cust-gender")?.value || "auto";
  appendSandboxBubble("user", msg, `${custName} (Giả lập)`);

  try {
    const res = await api("/api/sandbox/chat", "POST", {
      message: msg,
      history: state.sandboxHistory,
      customer_name: custName,
      customer_gender: custGender,
      sent_video_keys: state.sandboxSentVideoKeys,
    });

    state.sandboxHistory.push({ role: "user", text: msg });
    state.sandboxHistory.push({ role: "model", text: res.reply });
    const sentVids = res.videos_to_send || [];
    sentVids.forEach((v) => {
      if (v.video_key && !state.sandboxSentVideoKeys.includes(v.video_key)) {
        state.sandboxSentVideoKeys.push(v.video_key);
      }
    });

    const tierMap = {
      tang_1_gia_chao: "Tầng 1 — Giá chào ban đầu",
      tang_2_uu_dai_mem: "Tầng 2 — Giá ưu đãi mềm",
      tang_3_gia_san: "Tầng 3 — Giá sàn cuối cùng",
      chot_don_sdt: "Đã bắt được SĐT chốt đơn!",
      bao_ngung_ban: "Thông báo ngừng bán / chuyển mẫu",
      tu_van_chung: "Tư vấn chung",
      tu_van_gia_tri: "Tư vấn giá trị sản phẩm",
    };

    const gInfo = res.gender_info || {};
    const tplBadge = res.recommended_template ? ` • Mẫu ${res.recommended_template.shortcut}` : "";
    const vidBadge = sentVids.length ? ` • 🎬 +${sentVids.length} video` : "";
    const metaLbl = `${tierMap[res.negotiation_tier] || res.negotiation_tier}${tplBadge}${vidBadge} • Xưng: ${gInfo.pronoun || "anh/chị"} • ${res.engine}`;
    appendSandboxBubble("model", res.reply, metaLbl);

    if (sentVids.length) {
      const wrap = $("sandbox-messages");
      const grid = document.createElement("div");
      grid.className = "video-attachment-grid";
      grid.innerHTML = sentVids
        .map(
          (v) => `
          <div class="video-card">
            <video controls muted playsinline preload="metadata" src="${escapeHtml(v.preview_url)}"></video>
            <div class="video-card-label">🎬 ${escapeHtml(v.label)} (${escapeHtml(v.size_mb)} MB)</div>
          </div>
        `
        )
        .join("");
      wrap.appendChild(grid);
      wrap.scrollTop = wrap.scrollHeight;
    }

    const prodsHtml = (res.matched_products || [])
      .map(
        (p) => `
      <div class="evidence-item" style="flex-direction:column;">
        <b>${escapeHtml(p.name)} (${escapeHtml(p.status)})</b>
        <span class="muted">Chào: ${formatVnd(p.ask_price)} | Mềm: ${formatVnd(p.soft_discount_price)} | Sàn: <b style="color:#fbbf24">${formatVnd(p.floor_price)}</b></span>
      </div>`
      )
      .join("");

    const tplHtml = res.recommended_template
      ? `<div class="field"><label>Mẫu trả lời nhanh &amp; Video được chọn</label>
          <div class="evidence-item" style="flex-direction:column;">
            <b><code>${escapeHtml(res.recommended_template.shortcut)}</code> — ${escapeHtml(res.recommended_template.name)}</b>
            <span class="muted">🎬 Video: ${escapeHtml((res.recommended_template.video_labels || []).join(", ") || "Không có")}</span>
          </div>
         </div>`
      : "";

    $("sandbox-inspector").innerHTML = `
      <div class="field">
        <label>Giới tính &amp; Xưng hô tự động</label>
        <div><span class="pill pill-blue">${escapeHtml(gInfo.gender || "unknown")} → gọi "${escapeHtml(gInfo.pronoun || "anh/chị")}" (${escapeHtml(gInfo.source || "")})</span></div>
      </div>
      ${tplHtml}
      <div class="field">
        <label>Tầng đàm phán AI đang áp dụng</label>
        <div><span class="pill pill-purple">${escapeHtml(tierMap[res.negotiation_tier] || res.negotiation_tier)}</span></div>
      </div>
      <div class="field">
        <label>Lớp bảo vệ Giá Sàn (Floor Guardrail)</label>
        <div>${
          res.guardrail_triggered
            ? `<span class="pill pill-red">🛡 ĐÃ CHẶN BÁN PHÁ GIÁ: ${escapeHtml(res.guardrail_reason)}</span>`
            : `<span class="pill pill-green">✅ An toàn — Đúng khung giá chủ shop chốt</span>`
        }</div>
      </div>
      ${
        res.phones_captured && res.phones_captured.length
          ? `<div class="field"><label>Bắt được SĐT chốt đơn</label><span class="pill pill-green">📞 ${escapeHtml(res.phones_captured.join(", "))}</span></div>`
          : ""
      }
      <div class="field">
        <label>🎬 Video thực tế tự động gửi kèm lượt này</label>
        ${
          sentVids.length
            ? sentVids
                .map(
                  (v) => `<div class="evidence-item"><span><b>${escapeHtml(v.label)}</b> (${escapeHtml(v.size_mb)} MB)</span><span class="pill pill-green">Sẽ gửi</span></div>`
                )
                .join("")
            : `<span class="muted">Không gửi thêm video (chưa nhắc tên mẫu mới hoặc đã gửi video mẫu này ở lượt trước)</span>`
        }
      </div>
      <div class="field">
        <label>Sản phẩm AI nhận diện trong ngữ cảnh</label>
        ${prodsHtml || `<span class="muted">Chưa nhận diện sản phẩm cụ thể</span>`}
      </div>
      ${res.warning ? `<div class="pill pill-amber">${escapeHtml(res.warning)}</div>` : ""}
    `;
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---------- Logs ----------
async function loadLogs() {
  const data = await api("/api/logs");
  const logs = data.logs || [];
  const el = $("logs-list");
  if (!logs.length) {
    el.innerHTML = `<div class="empty-state">Chưa có nhật ký hoạt động nào.</div>`;
    return;
  }
  el.innerHTML = logs
    .map((l) => {
      const pillCls =
        l.source === "handover"
          ? "pill-amber"
          : l.source === "webhook_auto"
          ? "pill-green"
          : "pill-blue";
      return `
        <div class="evidence-item" style="flex-direction:column; margin-bottom:8px;">
          <div class="row" style="justify-content:space-between;">
            <span class="pill ${pillCls}">${escapeHtml(l.source)}</span>
            <span class="muted">${escapeHtml(l.conversation_id)} • ${escapeHtml((l.created_at || "").replace("T", " ").slice(0, 19))}</span>
          </div>
          <div style="margin-top:4px;"><b>Khách/Sự kiện:</b> ${escapeHtml(l.customer_message)}</div>
          <div style="color:#93c5fd;"><b>Bot:</b> ${escapeHtml(l.bot_reply)}</div>
        </div>
      `;
    })
    .join("");
}

// ---------- Wire up events ----------
function bindEvents() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("btn-save-settings").addEventListener("click", async () => {
    try {
      await api("/api/settings", "POST", {
        shop_name: $("set-shop-name").value.trim(),
        shop_industry: $("set-shop-industry").value.trim(),
        pancake_user_token: $("set-user-token").value.trim(),
        pancake_page_id: $("set-page-id").value.trim(),
        pancake_page_token: $("set-page-token").value.trim(),
        pancake_pos_shop_id: $("set-pos-shop-id").value.trim(),
        pancake_pos_api_key: $("set-pos-api-key").value.trim(),
        gemini_api_key: $("set-gemini-key").value.trim(),
        gemini_model: $("set-gemini-model").value,
        negotiation_style: $("set-neg-style").value,
      });
      toast("Đã lưu cấu hình thành công!", "success");
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-fetch-pages").addEventListener("click", async () => {
    try {
      const res = await api("/api/pancake/pages", "POST", {
        user_access_token: $("set-user-token").value.trim(),
      });
      const pages = res.pages || [];
      if (!pages.length) {
        toast("Không tìm thấy Fanpage nào từ User Token này.", "error");
        return;
      }
      $("select-pancake-page").innerHTML = pages
        .map((p) => `<option value="${escapeHtml(p.id)}" data-name="${escapeHtml(p.name)}">${escapeHtml(p.name)} (${escapeHtml(p.platform)} — ${escapeHtml(p.id)})</option>`)
        .join("");
      $("pages-picker-wrap").style.display = "block";
      toast(`Đã tải ${pages.length} Fanpage từ Pancake!`, "success");
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-gen-page-token").addEventListener("click", async () => {
    try {
      const sel = $("select-pancake-page");
      const pageId = sel.value;
      const pageName = sel.options[sel.selectedIndex]?.dataset?.name || "";
      const res = await api("/api/pancake/generate-page-token", "POST", {
        user_access_token: $("set-user-token").value.trim(),
        page_id: pageId,
        page_name: pageName,
      });
      $("set-page-id").value = res.page_id;
      $("set-page-token").value = res.page_access_token;
      toast("Đã tạo & lưu Page Access Token thành công!", "success");
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-fetch-gemini-models").addEventListener("click", async () => {
    try {
      const res = await api("/api/gemini/models", "POST", {
        gemini_api_key: $("set-gemini-key").value.trim(),
      });
      const models = res.models || [];
      if (!models.length) {
        toast("Không tìm thấy model Gemini khả dụng cho API Key này.", "error");
        return;
      }
      const sel = $("set-gemini-model");
      const prev = sel.value;
      sel.innerHTML = models
        .map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.id)} (${escapeHtml(m.display_name)})</option>`)
        .join("");
      if (models.some((m) => m.id === prev)) sel.value = prev;
      else if (models.some((m) => m.id === "gemini-3.5-flash-lite")) sel.value = "gemini-3.5-flash-lite";
      toast(`Đã tải ${models.length} model Gemini khả dụng cho Key của bạn!`, "success");
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-test-gemini").addEventListener("click", async () => {
    try {
      const res = await api("/api/gemini/test", "POST", {
        gemini_api_key: $("set-gemini-key").value.trim(),
        gemini_model: $("set-gemini-model").value,
      });
      toast(`Gemini kết nối OK (${res.model}): "${res.reply}"`, "success");
    } catch (e) {
      toast(e.message, "error");
    }
  });

  async function runDemoWorkflow(alsoAnalyze = false) {
    try {
      const res = await api("/api/demo/load", "POST", {});
      toast(`Đã nạp ${res.loaded_conversations} hội thoại mẫu (${res.phone_conversations} hội thoại có SĐT)!`, "success");
      await refreshDashboard();
      if (alsoAnalyze) {
        const an = await api("/api/analyze", "POST", {
          date_from: $("filter-date-from").value,
          date_to: $("filter-date-to").value,
          only_with_phone: true,
        });
        toast(`AI đã phân tích ${an.analyzed_conversations} hội thoại có SĐT & tìm thấy ${an.products_discovered} sản phẩm cần bạn chốt giá!`, "success");
        await refreshDashboard();
        switchTab("pricing");
      } else {
        switchTab("conversations");
      }
    } catch (e) {
      toast(e.message, "error");
    }
  }

  $("btn-load-demo").addEventListener("click", () => runDemoWorkflow(false));
  $("btn-quick-demo-run").addEventListener("click", () => runDemoWorkflow(true));

  $("btn-clear-data").addEventListener("click", async () => {
    if (!confirm("Xóa toàn bộ hội thoại, sản phẩm và dữ liệu phân tích hiện tại?")) return;
    await api("/api/data/clear", "POST", {});
    toast("Đã làm sạch dữ liệu đồng bộ.", "success");
    await refreshDashboard();
    await loadConversations();
    await loadProducts();
  });

  $("btn-filter-convs").addEventListener("click", loadConversations);

  $("btn-sync-pancake").addEventListener("click", async () => {
    const btn = $("btn-sync-pancake");
    btn.disabled = true;
    btn.textContent = "⏳ Đang đồng bộ từ Pancake...";
    try {
      const res = await api("/api/sync", "POST", {
        date_from: $("filter-date-from").value,
        date_to: $("filter-date-to").value,
        only_with_phone: $("filter-only-phone").checked,
        max_conversations: 150,
      });
      toast(`Đồng bộ xong: ${res.synced_conversations} hội thoại (${res.phone_conversations} có SĐT, ${res.synced_messages} tin nhắn).`, "success");
      await refreshDashboard();
      await loadConversations();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "☁️ Đồng bộ từ Pancake API";
    }
  });

  $("btn-run-analyze").addEventListener("click", async () => {
    const btn = $("btn-run-analyze");
    btn.disabled = true;
    btn.textContent = "⏳ AI đang đọc hội thoại & phân tích giá...";
    try {
      const res = await api("/api/analyze", "POST", {
        date_from: $("filter-date-from").value,
        date_to: $("filter-date-to").value,
        only_with_phone: $("filter-only-phone").checked,
      });
      const warn = res.warning ? ` (${res.warning})` : "";
      $("analyze-status-msg").textContent = `Đã phân tích ${res.analyzed_conversations} hội thoại (${res.analysis_mode}), phát hiện ${res.products_discovered} sản phẩm!${warn}`;
      toast(`Hoàn tất phân tích ${res.analyzed_conversations} hội thoại → tìm thấy ${res.products_discovered} sản phẩm cần chốt giá!`, "success");
      await refreshDashboard();
      switchTab("pricing");
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "🧠 Chạy AI Phân Tích (Học kịch bản + Tìm SP + Lọc giá)";
    }
  });

  $("btn-toggle-add-prod").addEventListener("click", () => {
    const f = $("add-prod-form");
    f.style.display = f.style.display === "none" ? "block" : "none";
  });

  $("btn-create-prod").addEventListener("click", async () => {
    try {
      await api("/api/products", "POST", {
        name: $("new-prod-name").value.trim(),
        ask_price: Number($("new-prod-ask").value) || null,
        floor_price: Number($("new-prod-floor").value) || null,
        status: "active",
      });
      $("new-prod-name").value = "";
      $("new-prod-ask").value = "";
      $("new-prod-floor").value = "";
      $("add-prod-form").style.display = "none";
      toast("Đã thêm sản phẩm mới vào danh mục mở bán!", "success");
      await loadProducts();
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-save-knowledge").addEventListener("click", async () => {
    try {
      await api("/api/knowledge", "PUT", {
        industry_summary: $("kp-industry").value,
        tone_and_voice: $("kp-tone").value,
        sales_playbook: $("kp-playbook").value,
        system_prompt: $("kp-system-prompt").value,
      });
      toast("Đã lưu tinh chỉnh bộ não AI!", "success");
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-rebuild-prompt").addEventListener("click", async () => {
    const res = await api("/api/knowledge/rebuild-prompt", "POST", {});
    $("kp-system-prompt").value = res.system_prompt;
    toast("Đã biên dịch lại System Prompt theo bảng giá mới nhất!", "success");
  });

  $("btn-copy-prompt").addEventListener("click", () => {
    navigator.clipboard?.writeText($("kp-system-prompt").value);
    toast("Đã copy System Prompt vào bộ nhớ tạm!", "success");
  });

  // Tab 4: Add Rule & Add Template
  $("btn-toggle-add-rule")?.addEventListener("click", () => {
    const f = $("add-rule-form");
    f.style.display = f.style.display === "none" ? "block" : "none";
  });
  $("btn-create-rule")?.addEventListener("click", async () => {
    const q = $("new-rule-q").value.trim();
    const a = $("new-rule-a").value.trim();
    if (!q || !a) {
      toast("Vui lòng điền cả Tình huống và Cách trả lời chuẩn!", "error");
      return;
    }
    try {
      await api("/api/questions", "POST", { category: "Quy tắc chủ shop", question: q, answer: a });
      $("new-rule-q").value = "";
      $("new-rule-a").value = "";
      $("add-rule-form").style.display = "none";
      toast("Đã thêm quy tắc mới & cập nhật ngay vào Bộ não AI!", "success");
      await loadKnowledge();
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-toggle-add-tpl")?.addEventListener("click", () => {
    const f = $("add-tpl-form");
    f.style.display = f.style.display === "none" ? "block" : "none";
  });
  $("btn-create-tpl")?.addEventListener("click", async () => {
    const shortcut = $("new-tpl-shortcut").value.trim();
    const name = $("new-tpl-name").value.trim();
    const content = $("new-tpl-content").value.trim();
    if (!shortcut || !content) {
      toast("Vui lòng nhập Mã mẫu (vd /abc) và Nội dung mẫu!", "error");
      return;
    }
    const vids = $("new-tpl-videos").value.split(",").map((s) => s.trim()).filter(Boolean);
    try {
      await api("/api/templates", "POST", {
        shortcut,
        name: name || shortcut,
        gender_target: $("new-tpl-gender").value,
        price_segment: $("new-tpl-segment").value,
        trigger_condition: $("new-tpl-trigger").value.trim(),
        content,
        video_labels: vids,
      });
      $("new-tpl-shortcut").value = "";
      $("new-tpl-name").value = "";
      $("new-tpl-trigger").value = "";
      $("new-tpl-content").value = "";
      $("new-tpl-videos").value = "";
      $("add-tpl-form").style.display = "none";
      toast("Đã lưu mẫu trả lời nhanh mới vào Bộ não AI!", "success");
      await loadKnowledge();
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  // Tab 5: Live Coaching right from Sandbox
  $("btn-coach-save")?.addEventListener("click", async () => {
    const topic = $("coach-topic").value.trim();
    const rule = $("coach-rule").value.trim();
    if (!topic || !rule) {
      toast("Vui lòng nhập cả Tình huống chưa ưng và Cách bạn muốn AI trả lời!", "error");
      return;
    }
    try {
      await api("/api/questions", "POST", {
        category: "Dạy trực tiếp tại Phòng Test",
        question: topic,
        answer: rule,
      });
      $("coach-topic").value = "";
      $("coach-rule").value = "";
      toast("✨ AI đã học xong quy tắc mới! Bạn hãy nhắn thử lại ngay bên khung chat nhé!", "success");
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  // Sandbox events
  $("btn-sandbox-send").addEventListener("click", () => sendSandboxMessage($("sandbox-input").value));
  $("sandbox-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendSandboxMessage($("sandbox-input").value);
  });
  document.querySelectorAll(".chip").forEach((ch) => {
    ch.addEventListener("click", () => sendSandboxMessage(ch.dataset.msg));
  });
  $("btn-reset-sandbox").addEventListener("click", () => {
    state.sandboxHistory = [];
    state.sandboxSentVideoKeys = [];
    $("sandbox-messages").innerHTML = `<div class="bubble bot">Đã làm mới phiên test! Mời bạn đóng vai khách hàng hỏi bất kỳ mẫu nào để xem AI báo giá và tự động gửi kèm video thực tế nhé.</div>`;
    $("sandbox-inspector").innerHTML = `<div class="guide-box">Gửi tin nhắn để xem phân tích tầng giá &amp; Guardrail.</div>`;
  });

  // Webhook & Handover events
  $("btn-save-wh-mode").addEventListener("click", async () => {
    try {
      await api("/api/settings", "POST", {
        bot_mode: $("wh-bot-mode").value,
        handover_minutes: $("wh-handover-minutes").value,
        handover_on_phone_captured: $("wh-pause-on-phone").value,
      });
      toast("Đã cập nhật chế độ vận hành Webhook!", "success");
      await refreshDashboard();
    } catch (e) {
      toast(e.message, "error");
    }
  });

  $("btn-sim-customer").addEventListener("click", async () => {
    const cid = $("sim-conv-id").value.trim() || "live_test_conv_01";
    const text = $("sim-msg-text").value.trim();
    const res = await api("/api/webhook/simulate", "POST", {
      event_type: "messaging",
      page_id: state.settings.pancake_page_id || "demo_page_1001",
      data: {
        conversation: { id: cid, type: "INBOX", from: { id: "cust_sim_1", name: "Khách Test Webhook" } },
        message: { id: `sim_cust_${Date.now()}`, message: text, from: { id: "cust_sim_1", name: "Khách Test Webhook" } },
      },
    });
    $("sim-output").textContent = JSON.stringify(res, null, 2);
    await loadLogs();
    await refreshDashboard();
  });

  $("btn-sim-staff").addEventListener("click", async () => {
    const cid = $("sim-conv-id").value.trim() || "live_test_conv_01";
    const pageId = state.settings.pancake_page_id || "demo_page_1001";
    const res = await api("/api/webhook/simulate", "POST", {
      event_type: "messaging",
      page_id: pageId,
      data: {
        conversation: { id: cid, type: "INBOX", from: { id: "cust_sim_1", name: "Khách Test Webhook" } },
        message: {
          id: `sim_staff_${Date.now()}`,
          message: "Chào anh, em là nhân viên shop vào hỗ trợ trực tiếp cho mình ạ!",
          from: { id: pageId, name: "Nhân viên Trực Page", admin_id: "staff_01" },
          is_page: true,
        },
      },
    });
    $("sim-output").textContent = JSON.stringify(res, null, 2);
    toast("Đã kích hoạt Human Handover — Bot tạm dừng cho hội thoại này!", "success");
    await loadLogs();
    await refreshDashboard();
  });

  $("btn-sim-resume").addEventListener("click", async () => {
    const cid = $("sim-conv-id").value.trim() || "live_test_conv_01";
    const res = await api(`/api/conversations/${encodeURIComponent(cid)}/handover`, "POST", { action: "resume" });
    $("sim-output").textContent = JSON.stringify(res, null, 2);
    toast("Đã bật lại AI Chatbot cho hội thoại này!", "success");
    await refreshDashboard();
  });

  $("btn-refresh-logs").addEventListener("click", loadLogs);
}

// Bootstrap
(async function init() {
  initDefaultDates();
  bindEvents();
  await refreshDashboard();
})();
