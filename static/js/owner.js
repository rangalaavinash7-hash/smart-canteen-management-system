/* Canteen Owner Dashboard: Real-time orders, workflow buttons, QR scanner, menu & slots */

(() => {
  const loginView = document.getElementById("owner-login-view");
  const appView = document.getElementById("owner-app-view");
  const loginForm = document.getElementById("owner-login-form");
  const loginErr = document.getElementById("owner-login-error");
  const dateFilter = document.getElementById("owner-date-filter");

  let activeStatusFilter = "All";
  let currentOrders = [];
  let pollInterval = null;
  let camStream = null;

  dateFilter.value = new Date().toISOString().slice(0, 10);

  // Login / Logout
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    loginErr.textContent = "";
    const res = await fetch("/api/owner/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: document.getElementById("owner-username").value.trim(),
        password: document.getElementById("owner-password").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      loginErr.textContent = data.error || "Login failed.";
      return;
    }
    loginView.style.display = "none";
    appView.style.display = "block";
    document.getElementById("owner-welcome-text").textContent = `Signed in as ${data.user.full_name} (${data.user.role})`;
    bootDashboard();
  });

  document.getElementById("owner-logout-btn").addEventListener("click", async () => {
    await fetch("/api/owner/logout", { method: "POST" });
    if (pollInterval) clearInterval(pollInterval);
    appView.style.display = "none";
    loginView.style.display = "block";
  });

  // Tabs
  document.querySelectorAll("#owner-tabs .filter-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#owner-tabs .filter-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.querySelectorAll(".owner-tab-pane").forEach((p) => (p.style.display = "none"));
      document.getElementById(`tab-${btn.dataset.tab}`).style.display = "block";
      if (btn.dataset.tab === "menu") loadMenuManagement();
      if (btn.dataset.tab === "slots") loadSlotsManagement();
    });
  });

  // Status filter chips
  document.querySelectorAll("#owner-status-chips .filter-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#owner-status-chips .filter-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeStatusFilter = btn.dataset.st;
      renderOrdersList();
    });
  });

  document.getElementById("owner-order-search").addEventListener("input", renderOrdersList);
  document.getElementById("owner-refresh-btn").addEventListener("click", loadDashboard);
  dateFilter.addEventListener("change", () => {
    loadDashboard();
    loadSlotsManagement();
  });

  async function loadDashboard() {
    const res = await fetch(`/api/owner/dashboard?date=${encodeURIComponent(dateFilter.value)}`);
    if (res.status === 401) return;
    const data = await res.json();
    if (!data.ok) return;

    const s = data.summary;
    document.getElementById("kpi-daily-orders").textContent = s.daily_orders;
    document.getElementById("kpi-daily-sales").textContent = SmartCanteen.formatINR(s.daily_sales);
    document.getElementById("kpi-new").textContent = s.new_orders;
    document.getElementById("kpi-accepted").textContent = s.accepted_orders;
    document.getElementById("kpi-preparing").textContent = s.preparing_orders;
    document.getElementById("kpi-ready").textContent = s.ready_orders;
    document.getElementById("kpi-completed").textContent = s.completed_orders;
    document.getElementById("kpi-cancelled").textContent = s.cancelled_orders;

    currentOrders = data.orders || [];
    renderSpotlight();
    renderOrdersList();
  }

  function renderSpotlight() {
    const spot = document.getElementById("new-orders-spotlight");
    const newOrders = currentOrders.filter((o) => o.order_status === "Order Placed");
    if (!newOrders.length) {
      spot.innerHTML = `<div style="color:var(--text-muted); font-size:0.9rem;">No pending new orders right now. All caught up!</div>`;
      return;
    }
    spot.innerHTML = newOrders.map((o) => buildOrderCard(o, true)).join("");
  }

  function renderOrdersList() {
    const list = document.getElementById("owner-orders-list");
    const q = document.getElementById("owner-order-search").value.trim().toLowerCase();
    const filtered = currentOrders.filter((o) => {
      if (activeStatusFilter !== "All" && o.order_status !== activeStatusFilter) return false;
      if (q) {
        const hay = `${o.order_uid} ${o.token_number} ${o.roll_number} ${o.student_name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!filtered.length) {
      list.innerHTML = `<div class="glass-card" style="padding:26px; text-align:center; color:var(--text-muted);">No orders match the selected filter.</div>`;
      return;
    }
    list.innerHTML = filtered.map((o) => buildOrderCard(o, false)).join("");
  }

  function buildOrderCard(o, compact) {
    const itemsHtml = (o.items || [])
      .map(
        (it) => `<span style="display:inline-block; padding:4px 9px; border-radius:8px; background:rgba(14,165,233,0.12); border:1px solid rgba(56,189,248,0.22); font-size:0.8rem; margin:2px 4px 2px 0;">
          ${SmartCanteen.esc(it.item_name)} × ${it.quantity}
        </span>`
      )
      .join("");

    let actions = "";
    if (o.order_status === "Order Placed") {
      actions += `<button class="btn btn-primary btn-sm" onclick="window._setOrderStatus('${o.order_uid}', 'Order Accepted')">✓ Accept Order</button> `;
      actions += `<button class="btn btn-danger btn-sm" onclick="window._rejectOrder('${o.order_uid}')">✕ Reject Order</button> `;
    } else if (o.order_status === "Order Accepted") {
      actions += `<button class="btn btn-warning btn-sm" onclick="window._setOrderStatus('${o.order_uid}', 'Preparing')">🔥 Start Preparing</button> `;
      actions += `<button class="btn btn-danger btn-sm" onclick="window._rejectOrder('${o.order_uid}')">✕ Reject Order</button> `;
    } else if (o.order_status === "Preparing") {
      actions += `<button class="btn btn-success btn-sm" onclick="window._setOrderStatus('${o.order_uid}', 'Ready for Pickup')">🔔 Mark as Ready</button> `;
    } else if (o.order_status === "Ready for Pickup") {
      actions += `<button class="btn btn-primary btn-sm" onclick="window._setOrderStatus('${o.order_uid}', 'Collected')">✅ Confirm Pickup</button> `;
    }

    if (o.payment_method === "Cash" && o.payment_status !== "Paid" && o.order_status !== "Cancelled") {
      actions += `<button class="btn btn-outline btn-sm" onclick="window._confirmCash('${o.order_uid}')">💵 Confirm Cash (${SmartCanteen.formatINR(o.total_amount)})</button>`;
    }
    if (o.payment_method === "UPI" && o.payment_status !== "Paid" && o.order_status !== "Cancelled") {
      actions += `<button class="btn btn-outline btn-sm" onclick="window._confirmUpi('${o.order_uid}')">📱 Confirm UPI (${SmartCanteen.formatINR(o.total_amount)})</button>`;
    }

    return `
    <div class="glass-card" style="padding:18px; ${compact ? "background:rgba(10,30,62,0.86);" : ""}">
      <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
        <div>
          <span style="font-weight:800; color:var(--cyan-glow); font-size:1.05rem;">${SmartCanteen.esc(o.token_number)}</span>
          <strong style="margin-left:8px;">${SmartCanteen.esc(o.order_uid)}</strong>
          ${o.is_group_order ? `<span class="tag-pill" style="margin-left:6px;">👥 Group</span>` : ""}
          <div style="font-size:0.84rem; color:var(--text-secondary); margin-top:3px;">
            ${SmartCanteen.esc(o.student_name)} • ${SmartCanteen.esc(o.roll_number)} • ${SmartCanteen.esc(o.department)} (${SmartCanteen.esc(o.class_section)}) • 📞 ${SmartCanteen.esc(o.contact_number)}
          </div>
          <div style="font-size:0.8rem; color:var(--text-muted); margin-top:2px;">
            Pickup: <strong>${SmartCanteen.esc(o.pickup_slot_label)}</strong> (${SmartCanteen.esc(o.pickup_date)}) • Payment: <strong>${SmartCanteen.esc(o.payment_method)} (${SmartCanteen.esc(o.payment_status)})</strong>
          </div>
        </div>
        <div style="text-align:right;">
          <span class="status-badge ${SmartCanteen.statusBadgeClass(o.order_status)}">${SmartCanteen.esc(o.order_status)}</span>
          <div style="font-size:1.15rem; font-weight:800; margin-top:4px;">${SmartCanteen.formatINR(o.total_amount)}</div>
        </div>
      </div>
      <div style="margin:10px 0;">${itemsHtml}</div>
      ${o.special_instructions ? `<div style="font-size:0.8rem; color:#fde68a; margin-bottom:8px;">📝 Note: ${SmartCanteen.esc(o.special_instructions)}</div>` : ""}
      <div style="display:flex; gap:8px; flex-wrap:wrap;">${actions}</div>
    </div>`;
  }

  window._setOrderStatus = async (uid, status) => {
    const res = await fetch(`/api/owner/orders/${encodeURIComponent(uid)}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(`Order ${uid} -> ${status}`, "success");
      loadDashboard();
    } else {
      SmartCanteen.showToast(data.error || "Failed to update status.", "error");
    }
  };

  window._rejectOrder = async (uid) => {
    const reason = prompt("Reason for rejecting/cancelling order:", "Item unavailable at the moment");
    if (reason === null) return;
    const res = await fetch(`/api/owner/orders/${encodeURIComponent(uid)}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: "Cancelled", reason }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(`Order ${uid} rejected.`, "info");
      loadDashboard();
    } else {
      SmartCanteen.showToast(data.error || "Failed to reject.", "error");
    }
  };

  window._confirmCash = async (uid) => {
    const res = await fetch(`/api/owner/orders/${encodeURIComponent(uid)}/confirm-cash`, {
      method: "POST",
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(`Cash confirmed for ${uid}`, "success");
      loadDashboard();
    } else {
      SmartCanteen.showToast(data.error || "Failed.", "error");
    }
  };

  window._confirmUpi = async (uid) => {
    if (!confirm(`Confirm UPI payment for ${uid} only after checking that the transfer was received?`)) return;
    const res = await fetch(`/api/owner/orders/${encodeURIComponent(uid)}/confirm-upi`, {
      method: "POST",
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(`UPI payment confirmed for ${uid}`, "success");
      loadDashboard();
    } else {
      SmartCanteen.showToast(data.error || "Failed to confirm UPI payment.", "error");
    }
  };

  // QR Verification
  async function verifyQrPayload(payload, confirmCash = false) {
    const box = document.getElementById("qr-verify-result");
    const res = await fetch("/api/owner/verify-qr", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ qr_payload: payload, confirm_cash: confirmCash }),
    });
    const data = await res.json();
    if (res.status === 402 && data.needs_cash_confirmation) {
      box.innerHTML = `<div style="padding:14px; border-radius:12px; background:rgba(245,158,11,0.16); border:1px solid rgba(245,158,11,0.45);">
        <strong style="color:#fde68a;">💵 Cash Collection Needed</strong>
        <p>${SmartCanteen.esc(data.error)}</p>
        <button class="btn btn-success btn-sm" onclick="window._verifyCashAndQr('${SmartCanteen.esc(payload)}')">✓ Cash Collected – Complete Pickup</button>
      </div>`;
      return;
    }
    if (!res.ok) {
      box.innerHTML = `<div style="padding:14px; border-radius:12px; background:rgba(239,68,68,0.16); border:1px solid rgba(239,68,68,0.45); color:#fca5a5;">
        ✕ ${SmartCanteen.esc(data.error || "Verification failed")}
      </div>`;
      return;
    }
    const o = data.order;
    box.innerHTML = `<div style="padding:16px; border-radius:12px; background:rgba(16,185,129,0.15); border:1px solid rgba(16,185,129,0.45);">
      <strong style="color:#34d399; font-size:1.05rem;">✓ ${SmartCanteen.esc(data.message)}</strong>
      <div style="margin-top:8px; color:#fff;">
        Student: <strong>${SmartCanteen.esc(o.student_name)}</strong> (${SmartCanteen.esc(o.roll_number)})<br/>
        Total: <strong>${SmartCanteen.formatINR(o.total_amount)}</strong> (${SmartCanteen.esc(o.payment_status)})
      </div>
      <div style="margin-top:8px; font-size:0.85rem; color:var(--text-secondary);">
        Items: ${(data.items || []).map((i) => `${SmartCanteen.esc(i.item_name)} × ${i.quantity}`).join(", ")}
      </div>
    </div>`;
    loadDashboard();
  }

  window._verifyCashAndQr = (payload) => verifyQrPayload(payload, true);

  document.getElementById("qr-verify-form").addEventListener("submit", (e) => {
    e.preventDefault();
    verifyQrPayload(document.getElementById("qr-input").value.trim(), false);
  });

  document.getElementById("start-cam-qr-btn").addEventListener("click", async () => {
    if (!("BarcodeDetector" in window)) {
      SmartCanteen.showToast("Camera BarcodeDetector not supported in this browser; paste/enter the Token or QR payload.", "info");
      return;
    }
    try {
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      const video = document.getElementById("qr-video");
      video.srcObject = camStream;
      document.getElementById("qr-cam-box").style.display = "block";
      const detector = new BarcodeDetector({ formats: ["qr_code"] });
      const scanLoop = async () => {
        if (!camStream) return;
        try {
          const codes = await detector.detect(video);
          if (codes.length > 0) {
            const raw = codes[0].rawValue;
            document.getElementById("qr-input").value = raw;
            stopCam();
            verifyQrPayload(raw, false);
            return;
          }
        } catch {}
        requestAnimationFrame(scanLoop);
      };
      requestAnimationFrame(scanLoop);
    } catch {
      SmartCanteen.showToast("Camera permission denied or unavailable.", "error");
    }
  });

  function stopCam() {
    if (camStream) {
      camStream.getTracks().forEach((t) => t.stop());
      camStream = null;
    }
    document.getElementById("qr-cam-box").style.display = "none";
  }
  document.getElementById("stop-cam-qr-btn").addEventListener("click", stopCam);

  // Menu Management
  let menuItemsCache = [];
  async function loadMenuManagement() {
    const res = await fetch("/api/owner/menu");
    if (!res.ok) return;
    const data = await res.json();
    menuItemsCache = data.items || [];

    const catSel = document.getElementById("m-category");
    catSel.innerHTML = (data.categories || [])
      .map((c) => `<option value="${c.id}">${SmartCanteen.esc(c.name)}</option>`)
      .join("");

    document.getElementById("owner-menu-tbody").innerHTML = menuItemsCache
      .map(
        (it) => `<tr>
          <td><strong>${SmartCanteen.esc(it.name)}</strong></td>
          <td>${SmartCanteen.esc(it.category_name)}</td>
          <td>${SmartCanteen.esc(it.food_type)}</td>
          <td>${SmartCanteen.formatINR(it.price)}</td>
          <td>
            <select class="form-select" style="padding:5px 8px; font-size:0.8rem;" onchange="window._quickAvail(${it.id}, this.value)">
              <option value="Available" ${it.availability_status === "Available" ? "selected" : ""}>Available</option>
              <option value="Sold Out" ${it.availability_status === "Sold Out" ? "selected" : ""}>Sold Out</option>
              <option value="Temporarily Unavailable" ${it.availability_status === "Temporarily Unavailable" ? "selected" : ""}>Temporarily Unavailable</option>
            </select>
          </td>
          <td>
            <button class="btn btn-outline btn-sm" onclick="window._editItem(${it.id})">Edit</button>
            <button class="btn btn-danger btn-sm" onclick="window._deleteItem(${it.id})">Delete</button>
          </td>
        </tr>`
      )
      .join("");
  }

  window._quickAvail = async (id, status) => {
    const res = await fetch(`/api/owner/menu/${id}/availability`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ availability_status: status }),
    });
    if (res.ok) SmartCanteen.showToast(`Updated availability to ${status}`, "success");
  };

  window._editItem = (id) => {
    const it = menuItemsCache.find((x) => x.id === id);
    if (!it) return;
    document.getElementById("edit-item-id").value = it.id;
    document.getElementById("menu-form-title").textContent = `Edit Food Item: ${it.name}`;
    document.getElementById("m-name").value = it.name;
    document.getElementById("m-category").value = it.category_id;
    document.getElementById("m-price").value = it.price;
    document.getElementById("m-type").value = it.food_type;
    document.getElementById("m-avail").value = it.availability_status;
    document.getElementById("m-prep").value = it.prep_time_mins;
    document.getElementById("m-desc").value = it.description;
    document.getElementById("m-img").value = it.image_url;
    document.getElementById("m-special").checked = Boolean(it.is_special);
    document.getElementById("m-popular").checked = Boolean(it.is_popular);
    document.getElementById("m-cancel-edit").style.display = "inline-flex";
    window.scrollTo({ top: 300, behavior: "smooth" });
  };

  window._deleteItem = async (id) => {
    if (!confirm("Delete this food item?")) return;
    const res = await fetch(`/api/owner/menu/${id}`, { method: "DELETE" });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Deleted.", "info");
      loadMenuManagement();
    }
  };

  function resetMenuForm() {
    document.getElementById("edit-item-id").value = "";
    document.getElementById("menu-form-title").textContent = "+ Add New Food Item";
    document.getElementById("owner-menu-form").reset();
    document.getElementById("m-img").value = "/static/images/food/chicken_biryani.png";
    document.getElementById("m-cancel-edit").style.display = "none";
  }

  document.getElementById("m-cancel-edit").addEventListener("click", resetMenuForm);

  const imgFileEl = document.getElementById("m-img-file");
  if (imgFileEl) {
    imgFileEl.addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("image", file);
      const res = await fetch("/api/owner/upload-food-image", { method: "POST", body: fd });
      const data = await res.json();
      if (res.ok && data.image_url) {
        document.getElementById("m-img").value = data.image_url;
        SmartCanteen.showToast("Food photograph uploaded!", "success");
      } else {
        SmartCanteen.showToast(data.error || "Image upload failed.", "error");
      }
      e.target.value = "";
    });
  }

  document.getElementById("owner-menu-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = document.getElementById("edit-item-id").value;
    const payload = {
      name: document.getElementById("m-name").value.trim(),
      category_id: Number(document.getElementById("m-category").value),
      price: Number(document.getElementById("m-price").value),
      food_type: document.getElementById("m-type").value,
      availability_status: document.getElementById("m-avail").value,
      prep_time_mins: Number(document.getElementById("m-prep").value),
      description: document.getElementById("m-desc").value.trim(),
      image_url: document.getElementById("m-img").value.trim(),
      is_special: document.getElementById("m-special").checked,
      is_popular: document.getElementById("m-popular").checked,
    };

    const url = editId ? `/api/owner/menu/${editId}` : "/api/owner/menu";
    const method = editId ? "PUT" : "POST";
    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Menu updated!", "success");
      resetMenuForm();
      loadMenuManagement();
    } else {
      SmartCanteen.showToast(data.error || "Failed to save item.", "error");
    }
  });

  // Slots Management
  async function loadSlotsManagement() {
    const res = await fetch(`/api/owner/slots?date=${encodeURIComponent(dateFilter.value)}`);
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("owner-slots-list").innerHTML = (data.slots || [])
      .map(
        (s) => `<div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; padding:12px; border-radius:12px; background:rgba(6,19,39,0.78); border:1px solid rgba(56,189,248,0.2);">
          <div>
            <strong>${SmartCanteen.esc(s.slot_label)}</strong>
            <div style="font-size:0.8rem; color:var(--text-muted);">Booked on ${SmartCanteen.esc(data.date)}: ${s.booked_count} / ${s.max_capacity}</div>
          </div>
          <div style="display:flex; gap:8px; align-items:center;">
            <input id="slot-cap-${s.id}" type="number" min="1" value="${s.max_capacity}" class="form-control" style="width:76px; padding:6px 8px;" />
            <label style="font-size:0.8rem;"><input id="slot-act-${s.id}" type="checkbox" ${s.is_active ? "checked" : ""} /> Active</label>
            <button class="btn btn-primary btn-sm" onclick="window._saveSlot(${s.id})">Save</button>
          </div>
        </div>`
      )
      .join("");
  }

  window._saveSlot = async (id) => {
    const cap = Number(document.getElementById(`slot-cap-${id}`).value);
    const act = document.getElementById(`slot-act-${id}`).checked;
    const res = await fetch(`/api/owner/slots/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_capacity: cap, is_active: act }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast("Pickup slot updated.", "success");
      loadSlotsManagement();
    } else {
      SmartCanteen.showToast(data.error || "Failed.", "error");
    }
  };

  document.getElementById("new-slot-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/owner/slots", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slot_label: document.getElementById("slot-label").value.trim(),
        start_time: document.getElementById("slot-start").value,
        end_time: document.getElementById("slot-end").value,
        max_capacity: Number(document.getElementById("slot-cap").value),
      }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Slot added!", "success");
      document.getElementById("new-slot-form").reset();
      loadSlotsManagement();
    } else {
      SmartCanteen.showToast(data.error || "Failed to add slot.", "error");
    }
  });

  function bootDashboard() {
    loadDashboard();
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(loadDashboard, 5000);
  }

  if (appView.style.display !== "none") {
    bootDashboard();
  }
})();
