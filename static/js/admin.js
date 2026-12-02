/* Admin Dashboard: Chart.js Analytics, Reports, Categories, Staff, Settings */

(() => {
  const loginView = document.getElementById("admin-login-view");
  const appView = document.getElementById("admin-app-view");
  const loginForm = document.getElementById("admin-login-form");
  const loginErr = document.getElementById("admin-login-error");

  const charts = {};
  let activeReportPeriod = "daily";

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    loginErr.textContent = "";
    const res = await fetch("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: document.getElementById("admin-username").value.trim(),
        password: document.getElementById("admin-password").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      loginErr.textContent = data.error || "Invalid credentials.";
      return;
    }
    loginView.style.display = "none";
    appView.style.display = "block";
    document.getElementById("admin-welcome-text").textContent = `Signed in as ${data.user.full_name} • Live SQLite Reports`;
    loadAnalytics();
  });

  document.getElementById("admin-logout-btn").addEventListener("click", async () => {
    await fetch("/api/admin/logout", { method: "POST" });
    appView.style.display = "none";
    loginView.style.display = "block";
  });

  document.getElementById("admin-refresh-btn").addEventListener("click", loadAnalytics);

  // Tab switching
  document.querySelectorAll("#admin-tabs .filter-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#admin-tabs .filter-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.querySelectorAll(".admin-tab-pane").forEach((p) => (p.style.display = "none"));
      const tab = btn.dataset.tab;
      document.getElementById(`adm-tab-${tab}`).style.display = "block";

      if (tab === "analytics") loadAnalytics();
      if (tab === "orders") loadAdminOrders();
      if (tab === "reports") loadSalesReports();
      if (tab === "payments") loadPaymentReports();
      if (tab === "categories") loadCategories();
      if (tab === "staff") loadStaff();
      if (tab === "feedback") loadFeedback();
      if (tab === "settings") loadSettings();
    });
  });

  function upsertChart(id, config) {
    if (charts[id]) charts[id].destroy();
    const ctx = document.getElementById(id).getContext("2d");
    charts[id] = new Chart(ctx, config);
  }

  async function loadAnalytics() {
    const res = await fetch("/api/admin/analytics");
    if (!res.ok) return;
    const data = await res.json();
    const k = data.kpis;

    document.getElementById("adm-total-orders").textContent = k.total_orders;
    document.getElementById("adm-today-orders").textContent = k.todays_orders;
    document.getElementById("adm-total-rev").textContent = SmartCanteen.formatINR(k.total_revenue);
    document.getElementById("adm-today-rev").textContent = SmartCanteen.formatINR(k.todays_revenue);
    document.getElementById("adm-pending").textContent = k.pending_orders;
    document.getElementById("adm-completed").textContent = k.completed_orders;
    document.getElementById("adm-cancelled").textContent = k.cancelled_orders;
    document.getElementById("adm-rating").textContent = `${k.avg_rating || "0"} ★`;

    const axisTick = { color: "#94a3b8" };
    const gridColor = "rgba(148, 163, 184, 0.12)";

    // Daily Sales Chart
    upsertChart("chart-daily", {
      type: "bar",
      data: {
        labels: data.daily_series.map((d) => d.label),
        datasets: [
          {
            label: "Revenue (₹)",
            data: data.daily_series.map((d) => d.revenue),
            backgroundColor: "rgba(34, 211, 238, 0.65)",
            borderColor: "#22d3ee",
            borderWidth: 1,
            borderRadius: 6,
          },
          {
            label: "Orders",
            data: data.daily_series.map((d) => d.order_count),
            type: "line",
            borderColor: "#3b82f6",
            backgroundColor: "#3b82f6",
            tension: 0.35,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        plugins: { legend: { labels: { color: "#cbd5e1" } } },
        scales: {
          x: { ticks: axisTick, grid: { color: gridColor } },
          y: { ticks: axisTick, grid: { color: gridColor }, beginAtZero: true },
          y1: { position: "right", ticks: axisTick, grid: { drawOnChartArea: false }, beginAtZero: true },
        },
      },
    });

    // Category Breakdown
    upsertChart("chart-categories", {
      type: "doughnut",
      data: {
        labels: data.category_breakdown.map((c) => c.category_name),
        datasets: [
          {
            data: data.category_breakdown.map((c) => c.revenue),
            backgroundColor: ["#22d3ee", "#2563eb", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#38bdf8", "#f97316"],
            borderWidth: 0,
          },
        ],
      },
      options: {
        plugins: { legend: { position: "bottom", labels: { color: "#cbd5e1" } } },
      },
    });

    // Slot Demand
    upsertChart("chart-slots", {
      type: "bar",
      data: {
        labels: data.slot_demand.map((s) => s.pickup_slot_label),
        datasets: [
          {
            label: "Orders in Slot",
            data: data.slot_demand.map((s) => s.total_orders),
            backgroundColor: "rgba(37, 99, 235, 0.75)",
            borderRadius: 6,
          },
        ],
      },
      options: {
        plugins: { legend: { labels: { color: "#cbd5e1" } } },
        scales: {
          x: { ticks: axisTick, grid: { color: gridColor } },
          y: { ticks: axisTick, grid: { color: gridColor }, beginAtZero: true },
        },
      },
    });

    // Top Items
    upsertChart("chart-top-items", {
      type: "bar",
      data: {
        labels: data.top_items.map((t) => t.item_name),
        datasets: [
          {
            label: "Quantity Sold",
            data: data.top_items.map((t) => t.total_qty),
            backgroundColor: "rgba(16, 185, 129, 0.72)",
            borderRadius: 6,
          },
        ],
      },
      options: {
        indexAxis: "y",
        plugins: { legend: { labels: { color: "#cbd5e1" } } },
        scales: {
          x: { ticks: axisTick, grid: { color: gridColor }, beginAtZero: true },
          y: { ticks: axisTick, grid: { color: gridColor } },
        },
      },
    });

    document.getElementById("slot-demand-tbody").innerHTML = (data.slot_demand || [])
      .map(
        (s) => `<tr>
          <td><strong>${SmartCanteen.esc(s.pickup_slot_label)}</strong></td>
          <td>${s.total_orders}</td>
          <td>${SmartCanteen.formatINR(s.revenue)}</td>
          <td style="color:var(--cyan-glow);">${SmartCanteen.esc(s.top_item || "—")}</td>
        </tr>`
      )
      .join("");
  }

  async function loadAdminOrders() {
    const q = document.getElementById("adm-order-search").value.trim();
    const st = document.getElementById("adm-order-status").value;
    const res = await fetch(`/api/admin/orders?search=${encodeURIComponent(q)}&status=${encodeURIComponent(st)}`);
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-orders-tbody").innerHTML = (data.orders || [])
      .map(
        (o) => `<tr>
          <td><strong>${SmartCanteen.esc(o.order_uid)}</strong><br/><small style="color:var(--cyan-glow);">${SmartCanteen.esc(o.token_number)}</small></td>
          <td>${SmartCanteen.esc(o.student_name)}<br/><small style="color:var(--text-muted);">${SmartCanteen.esc(o.roll_number)}</small></td>
          <td>${SmartCanteen.esc(o.department)} (${SmartCanteen.esc(o.class_section)})</td>
          <td>${SmartCanteen.esc(o.pickup_slot_label)}<br/><small style="color:var(--text-muted);">${SmartCanteen.esc(o.pickup_date)}</small></td>
          <td style="font-size:0.8rem;">${(o.items || []).map((i) => `${SmartCanteen.esc(i.item_name)} ×${i.quantity}`).join(", ")}</td>
          <td><strong>${SmartCanteen.formatINR(o.total_amount)}</strong></td>
          <td>${SmartCanteen.esc(o.payment_method)}<br/><small>${SmartCanteen.esc(o.payment_status)}</small></td>
          <td><span class="status-badge ${SmartCanteen.statusBadgeClass(o.order_status)}">${SmartCanteen.esc(o.order_status)}</span></td>
        </tr>`
      )
      .join("");
  }

  document.getElementById("adm-order-search").addEventListener("input", loadAdminOrders);
  document.getElementById("adm-order-status").addEventListener("change", loadAdminOrders);

  document.querySelectorAll("#report-period-chips .filter-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#report-period-chips .filter-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeReportPeriod = btn.dataset.period;
      loadSalesReports();
    });
  });

  async function loadSalesReports() {
    const res = await fetch(`/api/admin/reports?period=${encodeURIComponent(activeReportPeriod)}`);
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-reports-tbody").innerHTML = (data.rows || [])
      .map(
        (r) => `<tr>
          <td><strong>${SmartCanteen.esc(r.period_label)}</strong></td>
          <td>${r.total_orders}</td>
          <td style="color:#34d399;">${r.collected_orders}</td>
          <td style="color:#fca5a5;">${r.cancelled_orders}</td>
          <td>${SmartCanteen.formatINR(r.upi_sales)}</td>
          <td>${SmartCanteen.formatINR(r.cash_sales)}</td>
          <td><strong style="color:var(--cyan-glow);">${SmartCanteen.formatINR(r.total_revenue)}</strong></td>
        </tr>`
      )
      .join("");
  }

  async function loadPaymentReports() {
    const res = await fetch("/api/admin/payments");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-payments-tbody").innerHTML = (data.payments || [])
      .map(
        (p) => `<tr>
          <td><strong>${SmartCanteen.esc(p.order_uid)}</strong></td>
          <td>${SmartCanteen.esc(p.student_name)} (${SmartCanteen.esc(p.roll_number)})</td>
          <td>${SmartCanteen.esc(p.payment_method)}</td>
          <td><strong>${SmartCanteen.formatINR(p.amount)}</strong></td>
          <td><small>${SmartCanteen.esc(p.gateway_order_id || "")}<br/>${SmartCanteen.esc(p.transaction_ref || "—")}</small></td>
          <td><strong>${SmartCanteen.esc(p.status)}</strong></td>
          <td><small>${SmartCanteen.esc(p.verified_at || p.created_at)}</small></td>
        </tr>`
      )
      .join("");
  }

  async function loadCategories() {
    const res = await fetch("/api/admin/categories");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-categories-list").innerHTML = (data.categories || [])
      .map(
        (c) => `<div style="display:flex; justify-content:space-between; align-items:center; padding:10px 12px; border-radius:12px; background:rgba(6,19,39,0.78); border:1px solid rgba(56,189,248,0.2);">
          <div>
            <strong>${SmartCanteen.esc(c.icon)} ${SmartCanteen.esc(c.name)}</strong>
            <div style="font-size:0.78rem; color:var(--text-muted);">${c.item_count} items • ${SmartCanteen.esc(c.description)}</div>
          </div>
          <button class="btn btn-danger btn-sm" onclick="window._delCategory(${c.id})">Delete</button>
        </div>`
      )
      .join("");
  }

  window._delCategory = async (id) => {
    const res = await fetch(`/api/admin/categories/${id}`, { method: "DELETE" });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast("Category removed.", "info");
      loadCategories();
    } else {
      SmartCanteen.showToast(data.error || "Cannot delete category.", "error");
    }
  };

  document.getElementById("adm-cat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/admin/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: document.getElementById("cat-name").value.trim(),
        icon: document.getElementById("cat-icon").value.trim(),
        display_order: Number(document.getElementById("cat-order").value),
        description: document.getElementById("cat-desc").value.trim(),
      }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Category added.", "success");
      document.getElementById("adm-cat-form").reset();
      loadCategories();
    } else {
      SmartCanteen.showToast(data.error || "Failed.", "error");
    }
  });

  async function loadStaff() {
    const res = await fetch("/api/admin/staff");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-staff-list").innerHTML = (data.staff || [])
      .map(
        (s) => `<div style="display:flex; justify-content:space-between; align-items:center; gap:8px; padding:10px 12px; border-radius:12px; background:rgba(6,19,39,0.78); border:1px solid rgba(56,189,248,0.2);">
          <div>
            <strong>${SmartCanteen.esc(s.full_name)}</strong> (<code>${SmartCanteen.esc(s.username)}</code>)
            <div style="font-size:0.78rem; color:var(--text-muted);">Role: ${SmartCanteen.esc(s.role)} • Status: ${s.is_active ? "Active" : "Disabled"}</div>
          </div>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-outline btn-sm" onclick="window._toggleStaff(${s.id}, ${s.is_active ? 0 : 1})">${s.is_active ? "Disable" : "Enable"}</button>
            <button class="btn btn-danger btn-sm" onclick="window._delStaff(${s.id})">Remove</button>
          </div>
        </div>`
      )
      .join("");
  }

  window._toggleStaff = async (id, active) => {
    const res = await fetch(`/api/admin/staff/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_active: Boolean(active) }),
    });
    if (res.ok) {
      SmartCanteen.showToast("Staff account updated.", "success");
      loadStaff();
    }
  };

  window._delStaff = async (id) => {
    if (!confirm("Remove this staff account?")) return;
    const res = await fetch(`/api/admin/staff/${id}`, { method: "DELETE" });
    if (res.ok) {
      SmartCanteen.showToast("Staff removed.", "info");
      loadStaff();
    }
  };

  document.getElementById("adm-staff-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/admin/staff", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: document.getElementById("st-username").value.trim(),
        full_name: document.getElementById("st-name").value.trim(),
        role: document.getElementById("st-role").value,
        phone: document.getElementById("st-phone").value.trim(),
        password: document.getElementById("st-pass").value,
      }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Staff created.", "success");
      document.getElementById("adm-staff-form").reset();
      loadStaff();
    } else {
      SmartCanteen.showToast(data.error || "Failed.", "error");
    }
  });

  async function loadFeedback() {
    const res = await fetch("/api/admin/feedback");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-feedback-list").innerHTML = (data.feedback || []).length
      ? data.feedback
          .map(
            (f) => `<div style="padding:12px; border-radius:12px; background:rgba(6,19,39,0.78); border:1px solid rgba(56,189,248,0.2);">
              <div style="display:flex; justify-content:space-between;">
                <strong>${SmartCanteen.esc(f.student_name)} (${SmartCanteen.esc(f.roll_number)}) • ${SmartCanteen.esc(f.order_uid)}</strong>
                <span style="color:#fbbf24;">${"★".repeat(f.rating)}${"☆".repeat(5 - f.rating)}</span>
              </div>
              <div style="color:var(--text-secondary); margin-top:4px; font-size:0.88rem;">${SmartCanteen.esc(f.comment || "No comment")}</div>
              <div style="color:var(--text-muted); font-size:0.75rem; margin-top:4px;">Food: ${f.food_rating}/5 • Speed: ${f.speed_rating}/5 • ${SmartCanteen.esc(f.created_at)}</div>
            </div>`
          )
          .join("")
      : `<div style="color:var(--text-muted);">No feedback submitted yet.</div>`;
  }

  async function loadSettings() {
    const res = await fetch("/api/admin/settings");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("adm-settings-fields").innerHTML = (data.settings || [])
      .map(
        (s) => `<div class="form-group" style="margin-bottom:0;">
          <label class="form-label" for="set-${SmartCanteen.esc(s.setting_key)}">${SmartCanteen.esc(s.setting_key)} <small style="color:var(--text-muted);">(${SmartCanteen.esc(s.description)})</small></label>
          <input id="set-${SmartCanteen.esc(s.setting_key)}" data-setting-key="${SmartCanteen.esc(s.setting_key)}" type="text" class="form-control" value="${SmartCanteen.esc(s.setting_value)}" />
        </div>`
      )
      .join("");
  }

  document.getElementById("adm-settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const updates = {};
    document.querySelectorAll("[data-setting-key]").forEach((inp) => {
      updates[inp.dataset.settingKey] = inp.value;
    });
    const res = await fetch("/api/admin/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings: updates }),
    });
    const data = await res.json();
    if (res.ok) {
      SmartCanteen.showToast(data.message || "Settings saved.", "success");
    } else {
      SmartCanteen.showToast(data.error || "Failed to save.", "error");
    }
  });

  if (appView.style.display !== "none") {
    loadAnalytics();
  }
})();
