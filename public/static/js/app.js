/**
 * Shared client utilities for CSRF headers, HTML escaping, and toast alerts.
 */
window.SSMS = (function () {
  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, type = "success") {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const bgMap = {
      success: "text-bg-success",
      danger: "text-bg-danger",
      warning: "text-bg-warning",
      info: "text-bg-primary",
    };
    const cls = bgMap[type] || "text-bg-primary";

    const toastEl = document.createElement("div");
    toastEl.className = `toast align-items-center ${cls} border-0 shadow`;
    toastEl.setAttribute("role", "alert");
    toastEl.innerHTML = `
      <div class="d-flex">
        <div class="toast-body">${escapeHtml(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
      </div>
    `;
    container.appendChild(toastEl);
    const toast = new bootstrap.Toast(toastEl, { delay: 3800 });
    toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
    toast.show();
  }

  async function apiFetch(url, options = {}) {
    const opts = { ...options };
    const headers = new Headers(opts.headers || {});
    const method = (opts.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      headers.set("X-CSRFToken", getCsrfToken());
    }
    opts.headers = headers;

    const response = await fetch(url, opts);
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      data = {};
    }

    if (!response.ok) {
      const msg = data.error || `Request failed (${response.status}).`;
      throw new Error(msg);
    }
    return data;
  }

  function statusBadgeHtml(status) {
    if (status === "Approved") {
      return '<span class="status-badge status-approved"><i class="bi bi-check-circle-fill"></i> Approved</span>';
    }
    if (status === "Rejected") {
      return '<span class="status-badge status-rejected"><i class="bi bi-x-circle-fill"></i> Rejected</span>';
    }
    if (status === "Correction Required") {
      return '<span class="status-badge status-pending"><i class="bi bi-exclamation-circle-fill"></i> Correction Required</span>';
    }
    return '<span class="status-badge status-pending"><i class="bi bi-clock-fill"></i> Pending</span>';
  }

  function formatCurrency(amount) {
    if (amount === null || amount === undefined || amount === "") return "Not Applicable";
    const num = Number(amount);
    if (Number.isNaN(num)) return escapeHtml(amount);
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
      maximumFractionDigits: 2,
    }).format(num);
  }

  return {
    getCsrfToken,
    escapeHtml,
    showToast,
    apiFetch,
    statusBadgeHtml,
    formatCurrency,
  };
})();
