/* Shared client-side utilities: Cart state, Toasts, Browser Notifications & Helpers */

const SmartCanteen = (() => {
  const CART_KEY = "smartcanteen_bvc_cart_v1";
  const RECENT_ORDERS_KEY = "smartcanteen_bvc_recent_orders_v1";

  function getCart() {
    try {
      const raw = localStorage.getItem(CART_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveCart(cart) {
    localStorage.setItem(CART_KEY, JSON.stringify(cart));
    updateCartBadge();
    window.dispatchEvent(new CustomEvent("smartcanteen:cart-updated", { detail: cart }));
  }

  function addToCart(item, qty = 1) {
    if (!item || !item.id) return;
    if (item.availability_status && item.availability_status !== "Available") {
      showToast(`'${item.name}' is currently ${item.availability_status}.`, "error");
      return;
    }
    const cart = getCart();
    const existing = cart.find((c) => Number(c.id) === Number(item.id));
    if (existing) {
      existing.quantity = Math.min(30, existing.quantity + qty);
    } else {
      cart.push({
        id: Number(item.id),
        name: item.name,
        price: Number(item.price),
        food_type: item.food_type || "Veg",
        image_url: item.image_url || "/static/images/food/veg-meals.jpg",
        category_name: item.category_name || "",
        quantity: qty,
        member_label: "",
      });
    }
    saveCart(cart);
    showToast(`Added ${item.name} to your cart!`, "success");
  }

  function updateCartQty(itemId, deltaOrExact, exact = false) {
    let cart = getCart();
    const target = cart.find((c) => Number(c.id) === Number(itemId));
    if (!target) return;
    const nextQty = exact ? Number(deltaOrExact) : target.quantity + Number(deltaOrExact);
    if (nextQty <= 0) {
      cart = cart.filter((c) => Number(c.id) !== Number(itemId));
    } else {
      target.quantity = Math.min(30, nextQty);
    }
    saveCart(cart);
  }

  function setCartMemberLabel(itemId, memberLabel) {
    const cart = getCart();
    const target = cart.find((c) => Number(c.id) === Number(itemId));
    if (target) {
      target.member_label = (memberLabel || "").slice(0, 50);
      saveCart(cart);
    }
  }

  function removeFromCart(itemId) {
    const cart = getCart().filter((c) => Number(c.id) !== Number(itemId));
    saveCart(cart);
  }

  function clearCart() {
    saveCart([]);
  }

  function getCartCount() {
    return getCart().reduce((acc, item) => acc + Number(item.quantity || 0), 0);
  }

  function getCartTotal() {
    return getCart().reduce((acc, item) => acc + Number(item.price) * Number(item.quantity), 0);
  }

  function updateCartBadge() {
    const count = getCartCount();
    document.querySelectorAll("[data-cart-count]").forEach((el) => {
      el.textContent = count;
    });
  }

  function saveRecentOrder(orderUid, tokenNumber, studentName) {
    try {
      const list = getRecentOrders().filter((o) => o.order_uid !== orderUid);
      list.unshift({
        order_uid: orderUid,
        token_number: tokenNumber || "",
        student_name: studentName || "",
        saved_at: new Date().toISOString(),
      });
      localStorage.setItem(RECENT_ORDERS_KEY, JSON.stringify(list.slice(0, 10)));
    } catch {
      // ignore storage errors
    }
  }

  function getRecentOrders() {
    try {
      const raw = localStorage.getItem(RECENT_ORDERS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function showToast(message, type = "info") {
    const stack = document.getElementById("toast-stack");
    if (!stack) return;
    const node = document.createElement("div");
    node.className = `toast-item ${type}`;
    node.textContent = message;
    stack.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transform = "translateY(8px)";
      setTimeout(() => node.remove(), 240);
    }, 3800);
  }

  async function requestBrowserNotifications() {
    if (!("Notification" in window)) {
      showToast("Browser notifications are not supported on this device; using in-app alerts.", "info");
      return "unsupported";
    }
    if (Notification.permission === "granted") {
      return "granted";
    }
    const perm = await Notification.requestPermission();
    if (perm === "granted") {
      showToast("Browser order alerts enabled!", "success");
    }
    return perm;
  }

  function sendBrowserNotification(title, body) {
    if ("Notification" in window && Notification.permission === "granted") {
      try {
        new Notification(title, {
          body,
          icon: "/static/images/logo.svg",
        });
      } catch {
        // Fallback already handled by in-app toast
      }
    }
  }

  function formatINR(val) {
    return `₹${Number(val || 0).toFixed(2).replace(/\.00$/, "")}`;
  }

  function statusBadgeClass(status) {
    const map = {
      "Order Placed": "st-placed",
      "Order Accepted": "st-accepted",
      "Preparing": "st-preparing",
      "Ready for Pickup": "st-ready",
      "Collected": "st-collected",
      "Cancelled": "st-cancelled",
    };
    return map[status] || "st-placed";
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  document.addEventListener("DOMContentLoaded", () => {
    updateCartBadge();
    const menuBtn = document.getElementById("mobile-menu-toggle");
    const navLinks = document.getElementById("main-nav-links");
    if (menuBtn && navLinks) {
      menuBtn.addEventListener("click", () => navLinks.classList.toggle("open"));
    }
  });

  return {
    getCart,
    saveCart,
    addToCart,
    updateCartQty,
    setCartMemberLabel,
    removeFromCart,
    clearCart,
    getCartCount,
    getCartTotal,
    updateCartBadge,
    saveRecentOrder,
    getRecentOrders,
    showToast,
    requestBrowserNotifications,
    sendBrowserNotification,
    formatINR,
    statusBadgeClass,
    esc,
  };
})();
