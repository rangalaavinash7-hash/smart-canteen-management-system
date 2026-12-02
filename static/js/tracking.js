/* Real-time Order Tracking, Browser + In-App Notifications, Cancel & Feedback */

(() => {
  const STEPS = [
    "Order Placed",
    "Order Accepted",
    "Preparing",
    "Ready for Pickup",
    "Collected",
  ];

  const queryInput = document.getElementById("lookup-query");
  const lookupForm = document.getElementById("lookup-form");
  const lookupResults = document.getElementById("lookup-results");
  const recentChips = document.getElementById("recent-orders-chips");
  const detailPanel = document.getElementById("order-detail-panel");

  let activeOrderUid = queryInput.value.trim();
  let lastKnownStatus = null;
  let pollHandle = null;
  let retryUpiSession = null;

  function renderRecentChips() {
    const recents = SmartCanteen.getRecentOrders();
    const demoChips = [
      { order_uid: "SC-DEMO-1001", token_number: "BVC-101" },
      { order_uid: "SC-DEMO-1002", token_number: "BVC-102" },
    ];
    const combined = recents.length ? recents : demoChips;
    recentChips.innerHTML = `<span style="font-size:0.8rem; color:var(--text-muted); align-self:center;">Quick Load:</span>` +
      combined
        .map(
          (o) => `<button type="button" class="filter-chip" onclick="window._loadOrder('${SmartCanteen.esc(o.order_uid)}')">
            ${SmartCanteen.esc(o.order_uid)} ${o.token_number ? `(${SmartCanteen.esc(o.token_number)})` : ""}
          </button>`
        )
        .join("");
  }

  window._loadOrder = (uid) => {
    activeOrderUid = uid;
    queryInput.value = uid;
    lastKnownStatus = null;
    lookupResults.innerHTML = "";
    fetchOrderDetail(true);
    if (pollHandle) clearInterval(pollHandle);
    pollHandle = setInterval(() => fetchOrderDetail(false), 4000);
  };

  lookupForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = queryInput.value.trim();
    if (!q) return;

    const res = await fetch(`/api/orders/lookup?query=${encodeURIComponent(q)}`);
    const data = await res.json();
    const orders = data.orders || [];

    if (!orders.length) {
      lookupResults.innerHTML = `<div style="color:#fca5a5; font-size:0.9rem;">No order found for '${SmartCanteen.esc(q)}'.</div>`;
      detailPanel.style.display = "none";
      return;
    }

    if (orders.length === 1) {
      window._loadOrder(orders[0].order_uid);
      return;
    }

    lookupResults.innerHTML = `
      <div style="font-size:0.85rem; color:var(--cyan-glow); margin-bottom:8px;">Multiple orders found — select one to track:</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        ${orders
          .map(
            (o) => `<button type="button" class="btn btn-outline btn-sm" onclick="window._loadOrder('${SmartCanteen.esc(o.order_uid)}')">
              ${SmartCanteen.esc(o.order_uid)} • ${SmartCanteen.esc(o.token_number)} (${SmartCanteen.esc(o.order_status)})
            </button>`
          )
          .join("")}
      </div>`;
  });

  async function fetchOrderDetail(isInitial) {
    if (!activeOrderUid) return;
    const res = await fetch(`/api/orders/${encodeURIComponent(activeOrderUid)}`);
    if (!res.ok) {
      if (isInitial) {
        detailPanel.style.display = "none";
        lookupResults.innerHTML = `<div style="color:#fca5a5;">Order '${SmartCanteen.esc(activeOrderUid)}' not found.</div>`;
      }
      return;
    }

    const data = await res.json();
    const o = data.order;
    detailPanel.style.display = "block";

    // Detect real-time status transition for browser + in-app notification
    if (lastKnownStatus && lastKnownStatus !== o.order_status) {
      const msg = `Order ${o.order_uid} (${o.token_number}) is now: ${o.order_status}`;
      SmartCanteen.showToast(msg, o.order_status === "Cancelled" ? "error" : "success");
      SmartCanteen.sendBrowserNotification("SmartCanteen BVC Update", msg);
    }
    lastKnownStatus = o.order_status;

    document.getElementById("trk-order-uid").textContent = o.order_uid;
    document.getElementById("trk-student-meta").textContent =
      `${o.student_name} • ${o.roll_number} • ${o.department} (${o.class_section})`;

    const badge = document.getElementById("trk-status-badge");
    badge.className = `status-badge ${SmartCanteen.statusBadgeClass(o.order_status)}`;
    badge.textContent = o.order_status;

    document.getElementById("trk-pickup-slot").textContent = `${o.pickup_date} • ${o.pickup_slot_label}`;
    document.getElementById("trk-payment-info").textContent = `${o.payment_method} (${o.payment_status})`;
    document.getElementById("trk-total").textContent = SmartCanteen.formatINR(o.total_amount);
    document.getElementById("trk-token").textContent = o.token_number;
    document.getElementById("trk-qr-img").src = data.qr_image;

    const cancelBanner = document.getElementById("trk-cancelled-banner");
    if (o.order_status === "Cancelled") {
      cancelBanner.style.display = "block";
      cancelBanner.textContent = `This order was cancelled. Reason: ${o.cancel_reason || "Cancelled"}`;
    } else {
      cancelBanner.style.display = "none";
    }

    // Timeline
    const curIdx = STEPS.indexOf(o.order_status);
    document.getElementById("trk-timeline").innerHTML = STEPS.map((st, idx) => {
      let cls = "";
      if (o.order_status !== "Cancelled") {
        if (idx < curIdx) cls = "done";
        else if (idx === curIdx) cls = "current";
      }
      return `<div class="step-node ${cls}">
        <div style="font-weight:700;">${idx + 1}. ${st}</div>
      </div>`;
    }).join("");

    // Group order box
    const groupBox = document.getElementById("trk-group-box");
    if (o.is_group_order) {
      groupBox.style.display = "block";
      const mems = (o.group_members || []).join(", ") || "Classroom group members";
      groupBox.innerHTML = `👥 <strong>Group Order (${SmartCanteen.esc(o.group_name || "Classroom Group")}):</strong> ${SmartCanteen.esc(mems)}`;
    } else {
      groupBox.style.display = "none";
    }

    // Cancel & Retry UPI buttons
    const cancelBtn = document.getElementById("trk-cancel-btn");
    const cancelNote = document.getElementById("trk-cancel-note");
    if (data.can_cancel) {
      cancelBtn.style.display = "inline-flex";
      cancelNote.textContent = "Allowed only before food preparation begins.";
    } else {
      cancelBtn.style.display = "none";
      cancelNote.textContent = o.order_status === "Cancelled" || o.order_status === "Collected"
        ? ""
        : "Cancellation closed once kitchen starts preparing.";
    }

    const retryBtn = document.getElementById("trk-retry-upi-btn");
    retryBtn.style.display =
      o.payment_method === "UPI" && ["Pending", "Failed"].includes(o.payment_status) && o.order_status !== "Cancelled"
        ? "inline-flex"
        : "none";

    // Items
    document.getElementById("trk-items-list").innerHTML = (data.items || [])
      .map(
        (it) => `<div style="display:flex; justify-content:space-between; padding:10px 12px; border-radius:10px; background:rgba(6,19,39,0.75);">
          <div>
            <strong>${SmartCanteen.esc(it.item_name)}</strong> × ${it.quantity}
            ${it.member_label ? `<span style="color:var(--cyan-glow); font-size:0.8rem;"> (${SmartCanteen.esc(it.member_label)})</span>` : ""}
          </div>
          <strong>${SmartCanteen.formatINR(it.line_total)}</strong>
        </div>`
      )
      .join("");

    // Notifications
    document.getElementById("trk-notif-list").innerHTML = (data.notifications || []).length
      ? data.notifications
          .map(
            (n) => `<div style="padding:10px 12px; border-radius:10px; background:rgba(6,19,39,0.78); border-left:3px solid var(--cyan-glow);">
              <div style="font-weight:700; font-size:0.85rem;">${SmartCanteen.esc(n.title)}</div>
              <div style="font-size:0.8rem; color:var(--text-muted); margin-top:2px;">${SmartCanteen.esc(n.message)}</div>
              <div style="font-size:0.7rem; color:#64748b; margin-top:4px;">${SmartCanteen.esc(n.created_at)}</div>
            </div>`
          )
          .join("")
      : `<div style="color:var(--text-muted); font-size:0.85rem;">No alerts yet.</div>`;

    // Feedback
    const fbCard = document.getElementById("trk-feedback-card");
    const fbDone = document.getElementById("trk-feedback-done");
    if (data.can_feedback) {
      fbCard.style.display = "block";
      fbDone.style.display = "none";
    } else if (data.feedback) {
      fbCard.style.display = "none";
      fbDone.style.display = "block";
      fbDone.innerHTML = `<strong style="color:var(--cyan-glow);">✓ Your Submitted Rating: ${"★".repeat(data.feedback.rating)}</strong>
        <p style="margin:6px 0 0; color:var(--text-secondary); font-size:0.9rem;">"${SmartCanteen.esc(data.feedback.comment || "Thanks for your feedback!")}"</p>`;
    } else {
      fbCard.style.display = "none";
      fbDone.style.display = "none";
    }
  }

  document.getElementById("trk-cancel-btn").addEventListener("click", async () => {
    if (!activeOrderUid) return;
    if (!confirm(`Cancel order ${activeOrderUid}?`)) return;
    const res = await fetch(`/api/orders/${encodeURIComponent(activeOrderUid)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: "Cancelled by student before preparation" }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast("Order cancelled successfully.", "info");
      fetchOrderDetail(false);
    } else {
      SmartCanteen.showToast(data.error || "Cannot cancel order.", "error");
    }
  });

  document.getElementById("feedback-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeOrderUid) return;
    const res = await fetch(`/api/orders/${encodeURIComponent(activeOrderUid)}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        rating: Number(document.getElementById("fb-rating").value),
        food_rating: Number(document.getElementById("fb-food").value),
        speed_rating: Number(document.getElementById("fb-speed").value),
        comment: document.getElementById("fb-comment").value.trim(),
      }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast("Feedback submitted! Thank you!", "success");
      fetchOrderDetail(false);
    } else {
      SmartCanteen.showToast(data.error || "Failed to submit feedback.", "error");
    }
  });

  // Retry UPI modal flow
  const trkUpiModal = document.getElementById("trk-upi-modal");
  document.getElementById("trk-retry-upi-btn").addEventListener("click", async () => {
    const res = await fetch("/api/payment/upi/initiate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_uid: activeOrderUid }),
    });
    const data = await res.json();
    if (!res.ok) {
      SmartCanteen.showToast(data.error || "Unable to initiate UPI payment.", "error");
      return;
    }
    retryUpiSession = data.upi_session;
    document.getElementById("trk-upi-qr").src = retryUpiSession.upi_qr_base64;
    document.getElementById("trk-upi-vpa").textContent = `${retryUpiSession.merchant_vpa} • ${SmartCanteen.formatINR(retryUpiSession.amount)}`;
    document.getElementById("trk-upi-msg").textContent = "";
    trkUpiModal.classList.add("open");
  });

  document.getElementById("trk-upi-ok").addEventListener("click", async () => {
    if (!retryUpiSession) return;
    const res = await fetch("/api/payment/upi/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        order_uid: activeOrderUid,
        gateway_order_id: retryUpiSession.gateway_order_id,
        test_auth_token: retryUpiSession.test_auth_token,
        amount: retryUpiSession.amount,
        outcome: "success",
      }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      trkUpiModal.classList.remove("open");
      SmartCanteen.showToast("UPI payment verified!", "success");
      fetchOrderDetail(false);
    } else {
      document.getElementById("trk-upi-msg").textContent = data.error || "Verification failed.";
    }
  });

  document.getElementById("trk-upi-close").addEventListener("click", () => trkUpiModal.classList.remove("open"));
  document.getElementById("enable-notif-btn").addEventListener("click", () => SmartCanteen.requestBrowserNotifications());

  renderRecentChips();
  if (activeOrderUid) {
    window._loadOrder(activeOrderUid);
  }
})();
