/* Cart page rendering and quantity/group-member management */

(() => {
  const emptyBox = document.getElementById("cart-empty");
  const filledBox = document.getElementById("cart-filled");
  const listEl = document.getElementById("cart-items-list");
  const billLinesEl = document.getElementById("cart-bill-lines");
  const countEl = document.getElementById("summary-count");
  const subEl = document.getElementById("summary-subtotal");
  const totEl = document.getElementById("summary-total");
  const clearBtn = document.getElementById("clear-cart-btn");

  function renderCart() {
    const cart = SmartCanteen.getCart();
    if (!cart.length) {
      emptyBox.style.display = "block";
      filledBox.style.display = "none";
      clearBtn.style.display = "none";
      return;
    }

    emptyBox.style.display = "none";
    filledBox.style.display = "grid";
    clearBtn.style.display = "inline-flex";

    listEl.innerHTML = cart
      .map((item) => {
        const lineTotal = Number(item.price) * Number(item.quantity);
        return `
        <div style="display:flex; gap:14px; flex-wrap:wrap; align-items:center; padding:14px; border-radius:14px; background:rgba(6,19,39,0.78); border:1px solid rgba(56,189,248,0.18);">
          <img src="${SmartCanteen.esc(item.image_url)}" alt="${SmartCanteen.esc(item.name)}" style="width:86px; height:64px; object-fit:cover; border-radius:10px;" />
          <div style="flex:1; min-width:180px;">
            <div style="display:flex; align-items:center; gap:8px;">
              <span class="veg-dot ${item.food_type === "Veg" ? "veg" : "nonveg"}"></span>
              <strong style="font-size:1rem;">${SmartCanteen.esc(item.name)}</strong>
            </div>
            <div style="color:var(--text-muted); font-size:0.83rem; margin-top:2px;">
              Unit Price: ${SmartCanteen.formatINR(item.price)}
            </div>
            <input
              type="text"
              class="form-control"
              style="margin-top:8px; padding:6px 10px; font-size:0.8rem;"
              placeholder="Optional: For classmate (Group Order tag)"
              value="${SmartCanteen.esc(item.member_label || "")}"
              onchange="SmartCanteen.setCartMemberLabel(${item.id}, this.value)"
            />
          </div>
          <div style="display:flex; align-items:center; gap:14px;">
            <div class="qty-stepper">
              <button class="qty-btn" onclick="SmartCanteen.updateCartQty(${item.id}, -1)">−</button>
              <span style="min-width:22px; text-align:center; font-weight:700;">${item.quantity}</span>
              <button class="qty-btn" onclick="SmartCanteen.updateCartQty(${item.id}, 1)">+</button>
            </div>
            <div style="min-width:74px; text-align:right; font-weight:800; font-size:1.05rem;">
              ${SmartCanteen.formatINR(lineTotal)}
            </div>
            <button class="btn btn-danger btn-sm" onclick="SmartCanteen.removeFromCart(${item.id})" title="Remove">✕</button>
          </div>
        </div>`;
      })
      .join("");

    billLinesEl.innerHTML = cart
      .map(
        (item) => `
        <div style="display:flex; justify-content:space-between; gap:8px;">
          <span>${SmartCanteen.esc(item.name)} × ${item.quantity}</span>
          <span>${SmartCanteen.formatINR(Number(item.price) * Number(item.quantity))}</span>
        </div>`
      )
      .join("");

    const total = SmartCanteen.getCartTotal();
    countEl.textContent = SmartCanteen.getCartCount();
    subEl.textContent = SmartCanteen.formatINR(total);
    totEl.textContent = SmartCanteen.formatINR(total);
  }

  clearBtn.addEventListener("click", () => {
    SmartCanteen.clearCart();
    SmartCanteen.showToast("Cart cleared.", "info");
  });

  window.addEventListener("smartcanteen:cart-updated", renderCart);
  renderCart();
})();
