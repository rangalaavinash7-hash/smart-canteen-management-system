/* Checkout: Slot Capacity Picker, Classroom Group Orders & Backend-Verified Test UPI */

(() => {
  const form = document.getElementById("checkout-form");
  const emptyBox = document.getElementById("checkout-empty");
  const slotsGrid = document.getElementById("pickup-slots-grid");
  const dateInput = document.getElementById("pickup_date");
  const suggestionBanner = document.getElementById("slot-suggestion-banner");
  const summarySlotLabel = document.getElementById("summary-slot-label");
  const checkoutItemsEl = document.getElementById("checkout-items");
  const checkoutTotalEl = document.getElementById("checkout-total");
  const errorBox = document.getElementById("checkout-error");
  const placeBtn = document.getElementById("place-order-btn");

  const groupToggle = document.getElementById("is_group_order");
  const groupFields = document.getElementById("group-fields");

  // UPI Modal nodes
  const upiModal = document.getElementById("upi-modal");
  let currentUpiSession = null;
  let currentOrderUid = null;
  let selectedSlotId = null;
  let slotsCache = [];

  function renderCartSummary() {
    const cart = SmartCanteen.getCart();
    if (!cart.length) {
      form.style.display = "none";
      emptyBox.style.display = "block";
      return false;
    }
    form.style.display = "grid";
    emptyBox.style.display = "none";

    checkoutItemsEl.innerHTML = cart
      .map(
        (it) => `
      <div style="display:flex; justify-content:space-between; gap:8px;">
        <span>
          ${SmartCanteen.esc(it.name)} × ${it.quantity}
          ${it.member_label ? `<small style="color:var(--cyan-glow);">(${SmartCanteen.esc(it.member_label)})</small>` : ""}
        </span>
        <strong>${SmartCanteen.formatINR(Number(it.price) * Number(it.quantity))}</strong>
      </div>`
      )
      .join("");
    checkoutTotalEl.textContent = SmartCanteen.formatINR(SmartCanteen.getCartTotal());
    return true;
  }

  async function loadSlots() {
    const dateVal = dateInput.value;
    const res = await fetch(`/api/slots?date=${encodeURIComponent(dateVal)}`);
    const data = await res.json();
    slotsCache = data.slots || [];

    // Default pick first available slot if none chosen
    if (!selectedSlotId || !slotsCache.some((s) => s.id === selectedSlotId && !s.is_full)) {
      const rec = data.recommended_slot || slotsCache.find((s) => !s.is_full);
      selectedSlotId = rec ? rec.id : null;
    }
    renderSlots(data.recommended_slot);
  }

  function renderSlots(recommended) {
    if (!slotsCache.length) {
      slotsGrid.innerHTML = `<div style="color:var(--text-muted);">No active pickup slots configured.</div>`;
      return;
    }

    const fullSlots = slotsCache.filter((s) => s.is_full);
    if (fullSlots.length > 0 && recommended) {
      suggestionBanner.style.display = "block";
      suggestionBanner.innerHTML = `⚠️ Some peak slots are full and automatically disabled. Recommended available slot: <strong>${SmartCanteen.esc(recommended.slot_label)}</strong>`;
    } else {
      suggestionBanner.style.display = "none";
    }

    slotsGrid.innerHTML = slotsCache
      .map((s) => {
        const isSel = Number(selectedSlotId) === Number(s.id) && !s.is_full;
        return `
        <button type="button"
          class="slot-card ${isSel ? "selected" : ""} ${s.is_full ? "full" : ""}"
          ${s.is_full ? "disabled" : ""}
          onclick="window._selectSlot(${s.id})">
          <div style="font-weight:700; font-size:0.9rem;">${SmartCanteen.esc(s.slot_label)}</div>
          <div style="font-size:0.78rem; margin-top:4px; color:${s.is_full ? "#fca5a5" : "#67e8f9"};">
            ${s.is_full ? `Full (${s.booked_count}/${s.max_capacity})` : `${s.remaining_capacity} / ${s.max_capacity} spots left`}
          </div>
        </button>`;
      })
      .join("");

    const active = slotsCache.find((s) => s.id === selectedSlotId);
    summarySlotLabel.textContent = active ? active.slot_label : "No open slot";
  }

  window._selectSlot = (id) => {
    selectedSlotId = id;
    renderSlots(slotsCache.find((s) => !s.is_full));
  };

  groupToggle.addEventListener("change", () => {
    groupFields.style.display = groupToggle.checked ? "block" : "none";
  });

  document.querySelectorAll('input[name="payment_method"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      document.getElementById("pay-card-upi").classList.toggle("selected", radio.value === "UPI" && radio.checked);
      document.getElementById("pay-card-cash").classList.toggle("selected", radio.value === "Cash" && radio.checked);
    });
  });

  dateInput.addEventListener("change", loadSlots);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.textContent = "";

    const cart = SmartCanteen.getCart();
    if (!cart.length) {
      errorBox.textContent = "Your cart is empty.";
      return;
    }
    if (!selectedSlotId) {
      errorBox.textContent = "Please choose an available pickup time slot.";
      return;
    }

    const paymentMethod = document.querySelector('input[name="payment_method"]:checked')?.value || "UPI";
    const groupMembersRaw = document.getElementById("group_members_text").value || "";
    const groupMembers = groupMembersRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    const payload = {
      student_name: document.getElementById("student_name").value.trim(),
      roll_number: document.getElementById("roll_number").value.trim().toUpperCase(),
      department: document.getElementById("department").value,
      class_section: document.getElementById("class_section").value.trim(),
      contact_number: document.getElementById("contact_number").value.trim(),
      pickup_date: dateInput.value,
      slot_id: selectedSlotId,
      payment_method: paymentMethod,
      special_instructions: document.getElementById("special_instructions").value.trim(),
      is_group_order: groupToggle.checked,
      group_name: document.getElementById("group_name").value.trim(),
      group_members: groupMembers,
      items: cart.map((c) => ({
        food_item_id: c.id,
        quantity: c.quantity,
        member_label: c.member_label || "",
      })),
    };

    placeBtn.disabled = true;
    placeBtn.textContent = "Placing Order...";

    try {
      const res = await fetch("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();

      if (!res.ok) {
        if (res.status === 409 && data.code === "SLOT_FULL") {
          slotsCache = data.slots || slotsCache;
          if (data.suggested_slot) {
            selectedSlotId = data.suggested_slot.id;
          }
          renderSlots(data.suggested_slot);
        }
        errorBox.textContent = data.error || "Could not place order.";
        placeBtn.disabled = false;
        placeBtn.textContent = "Confirm & Place Order →";
        return;
      }

      SmartCanteen.saveRecentOrder(data.order_uid, data.token_number, payload.student_name);
      SmartCanteen.clearCart();

      if (paymentMethod === "Cash") {
        SmartCanteen.showToast(`Order ${data.order_uid} placed! Token: ${data.token_number}`, "success");
        window.location.href = `/order-tracking/${encodeURIComponent(data.order_uid)}`;
        return;
      }

      // Open Backend-Verified UPI Modal
      currentOrderUid = data.order_uid;
      currentUpiSession = data.upi_session;
      openUpiModal(data.order_uid, data.upi_session);
    } catch (err) {
      errorBox.textContent = "Network error while placing order. Please try again.";
      placeBtn.disabled = false;
      placeBtn.textContent = "Confirm & Place Order →";
    }
  });

  function openUpiModal(orderUid, session) {
    document.getElementById("upi-order-uid").textContent = orderUid;
    document.getElementById("upi-amount-pill").textContent = SmartCanteen.formatINR(session.amount);
    document.getElementById("upi-qr-img").src = session.upi_qr_base64;
    document.getElementById("upi-merchant-vpa").textContent = session.merchant_vpa;
    document.getElementById("upi-gw-id").textContent = session.gateway_order_id;
    document.getElementById("upi-modal-msg").textContent = "";
    upiModal.classList.add("open");
  }

  async function submitUpiVerification(outcome) {
    if (!currentOrderUid || !currentUpiSession) return;
    const msgEl = document.getElementById("upi-modal-msg");
    msgEl.style.color = "#cbd5e1";
    msgEl.textContent = "Verifying with backend payment gateway...";

    const res = await fetch("/api/payment/upi/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        order_uid: currentOrderUid,
        gateway_order_id: currentUpiSession.gateway_order_id,
        test_auth_token: currentUpiSession.test_auth_token,
        amount: currentUpiSession.amount,
        payer_vpa: document.getElementById("payer-vpa-input").value.trim(),
        outcome,
      }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      msgEl.style.color = "#34d399";
      msgEl.textContent = `✓ Payment Verified! Ref: ${data.transaction_ref}. Redirecting to live tracking...`;
      setTimeout(() => {
        window.location.href = `/order-tracking/${encodeURIComponent(currentOrderUid)}`;
      }, 900);
    } else {
      msgEl.style.color = "#fca5a5";
      msgEl.textContent = data.error || "Payment verification failed.";
    }
  }

  document.getElementById("upi-verify-success-btn").addEventListener("click", () => submitUpiVerification("success"));
  document.getElementById("upi-verify-fail-btn").addEventListener("click", () => submitUpiVerification("fail"));
  document.getElementById("upi-pay-later-btn").addEventListener("click", () => {
    if (currentOrderUid) {
      window.location.href = `/order-tracking/${encodeURIComponent(currentOrderUid)}`;
    }
  });

  if (renderCartSummary()) {
    loadSlots();
  }
})();
