/* IntelliVendor — Client UI utilities & offline-safe Canvas/SVG charts */

(function () {
  // Mobile sidebar toggle
  const toggle = document.getElementById("menuToggle");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  if (toggle && sidebar && backdrop) {
    toggle.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      backdrop.classList.toggle("open");
    });
    backdrop.addEventListener("click", () => {
      sidebar.classList.remove("open");
      backdrop.classList.remove("open");
    });
  }

  // Modal helpers
  window.openModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
  };
  window.closeModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  };
  document.querySelectorAll(".modal-backdrop").forEach((m) => {
    m.addEventListener("click", (e) => {
      if (e.target === m) m.classList.remove("open");
    });
  });

  // Shared floating tooltip for interactive charts
  let tooltip = document.getElementById("ivChartTooltip");
  if (!tooltip) {
    tooltip = document.createElement("div");
    tooltip.id = "ivChartTooltip";
    tooltip.className = "chart-tooltip";
    document.body.appendChild(tooltip);
  }
  function showTip(x, y, html) {
    tooltip.innerHTML = html;
    tooltip.style.opacity = "1";
    const pad = 14;
    const rect = tooltip.getBoundingClientRect();
    let left = x + pad;
    let top = y - rect.height - 10;
    if (left + rect.width > window.innerWidth - 10) left = x - rect.width - pad;
    if (top < 10) top = y + pad;
    tooltip.style.left = left + "px";
    tooltip.style.top = top + "px";
  }
  function hideTip() {
    tooltip.style.opacity = "0";
  }

  function setupCanvas(canvas, heightPx) {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.parentElement ? canvas.parentElement.clientWidth : 520;
    const h = heightPx || 250;
    canvas.width = Math.max(260, w) * dpr;
    canvas.height = h * dpr;
    canvas.style.width = Math.max(260, w) + "px";
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w: Math.max(260, w), h };
  }

  // Horizontal or vertical bar chart for vendor KPIs
  window.drawBarChart = function (canvasId, labels, values, opts = {}) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || !labels.length) return;
    const { ctx, w, h } = setupCanvas(canvas, opts.height || 260);
    const padL = 44, padR = 16, padT = 22, padB = 56;
    const maxVal = opts.maxVal || Math.max(100, ...values, 10);
    const chartW = w - padL - padR;
    const chartH = h - padT - padB;
    const bars = [];

    ctx.clearRect(0, 0, w, h);
    ctx.font = "11px Inter, Segoe UI, Arial, sans-serif";

    // Gridlines
    const steps = 4;
    for (let i = 0; i <= steps; i++) {
      const val = (maxVal / steps) * i;
      const y = padT + chartH - (chartH * i) / steps;
      ctx.strokeStyle = "#e2e8f0";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(w - padR, y);
      ctx.stroke();
      ctx.fillStyle = "#64748b";
      ctx.textAlign = "right";
      ctx.fillText(Math.round(val) + (opts.suffix || ""), padL - 8, y + 4);
    }

    const slotW = chartW / labels.length;
    const barW = Math.min(44, Math.max(16, slotW * 0.55));

    labels.forEach((lbl, idx) => {
      const v = Number(values[idx] || 0);
      const bh = (Math.max(0, v) / maxVal) * chartH;
      const x = padL + idx * slotW + (slotW - barW) / 2;
      const y = padT + chartH - bh;
      const color = Array.isArray(opts.colors) ? opts.colors[idx] : (opts.color || "#1d4ed8");

      ctx.fillStyle = color;
      ctx.beginPath();
      const r = Math.min(6, barW / 2, bh);
      ctx.moveTo(x, y + r);
      ctx.quadraticCurveTo(x, y, x + r, y);
      ctx.lineTo(x + barW - r, y);
      ctx.quadraticCurveTo(x + barW, y, x + barW, y + r);
      ctx.lineTo(x + barW, padT + chartH);
      ctx.lineTo(x, padT + chartH);
      ctx.closePath();
      ctx.fill();

      // Value label
      ctx.fillStyle = "#0f172a";
      ctx.textAlign = "center";
      ctx.font = "600 11px Inter, Segoe UI, Arial, sans-serif";
      ctx.fillText(v.toFixed(0) + (opts.suffix || ""), x + barW / 2, y - 6);

      // X label (shortened cleanly)
      const short = lbl.length > 12 ? lbl.slice(0, 11) + "…" : lbl;
      ctx.fillStyle = "#475569";
      ctx.font = "11px Inter, Segoe UI, Arial, sans-serif";
      ctx.fillText(short, x + barW / 2, padT + chartH + 18);

      bars.push({ x, y, w: barW, h: bh, label: lbl, value: v });
    });

    canvas.onmousemove = (e) => {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const hit = bars.find((b) => mx >= b.x && mx <= b.x + b.w && my >= b.y && my <= b.y + b.h + 10);
      if (hit) {
        showTip(e.clientX, e.clientY, `<strong>${hit.label}</strong><br>${opts.metricLabel || "Value"}: ${hit.value}${opts.suffix || ""}`);
      } else {
        hideTip();
      }
    };
    canvas.onmouseleave = hideTip;
  };

  // Clean Donut Chart
  window.drawDonutChart = function (canvasId, segments, centerText, centerSub) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const { ctx, w, h } = setupCanvas(canvas, 220);
    const total = segments.reduce((a, s) => a + Number(s.value || 0), 0);
    const cx = w / 2;
    const cy = h / 2;
    const radius = Math.min(w, h) * 0.37;
    const thick = 22;

    ctx.clearRect(0, 0, w, h);
    if (total === 0) {
      ctx.strokeStyle = "#e2e8f0";
      ctx.lineWidth = thick;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.stroke();
    } else {
      let start = -Math.PI / 2;
      segments.forEach((seg) => {
        if (!seg.value) return;
        const slice = (seg.value / total) * Math.PI * 2;
        ctx.strokeStyle = seg.color;
        ctx.lineWidth = thick;
        ctx.lineCap = "butt";
        ctx.beginPath();
        ctx.arc(cx, cy, radius, start, start + slice - 0.02);
        ctx.stroke();
        start += slice;
      });
    }

    ctx.textAlign = "center";
    ctx.fillStyle = "#0f172a";
    ctx.font = "800 22px Inter, Segoe UI, Arial, sans-serif";
    ctx.fillText(centerText, cx, cy + 4);
    ctx.fillStyle = "#64748b";
    ctx.font = "600 11px Inter, Segoe UI, Arial, sans-serif";
    ctx.fillText(centerSub || "", cx, cy + 22);
  };

  // K-Means Vendor Cluster Scatter Plot
  window.drawClusterScatter = function (canvasId, vendors) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const { ctx, w, h } = setupCanvas(canvas, 285);
    const padL = 54, padR = 24, padT = 20, padB = 44;
    const chartW = w - padL - padR;
    const chartH = h - padT - padB;
    ctx.clearRect(0, 0, w, h);

    const xMin = 0, xMax = 105; // On-Time Delivery Rate %
    const yMin = 75, yMax = 102; // Acceptance Rate %

    // Grid
    ctx.font = "11px Inter, Segoe UI, Arial, sans-serif";
    for (let i = 0; i <= 5; i++) {
      const gx = padL + (chartW * i) / 5;
      ctx.strokeStyle = "#f1f5f9";
      ctx.beginPath();
      ctx.moveTo(gx, padT);
      ctx.lineTo(gx, padT + chartH);
      ctx.stroke();
      ctx.fillStyle = "#64748b";
      ctx.textAlign = "center";
      ctx.fillText(Math.round(xMin + ((xMax - xMin) * i) / 5) + "%", gx, padT + chartH + 17);
    }
    for (let j = 0; j <= 4; j++) {
      const gy = padT + chartH - (chartH * j) / 4;
      ctx.strokeStyle = "#e2e8f0";
      ctx.beginPath();
      ctx.moveTo(padL, gy);
      ctx.lineTo(padL + chartW, gy);
      ctx.stroke();
      ctx.fillStyle = "#64748b";
      ctx.textAlign = "right";
      ctx.fillText(Math.round(yMin + ((yMax - yMin) * j) / 4) + "%", padL - 8, gy + 4);
    }

    // Axes titles
    ctx.fillStyle = "#334155";
    ctx.font = "600 11.5px Inter, Segoe UI, Arial, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("On-Time Delivery Rate (%)", padL + chartW / 2, h - 8);
    ctx.save();
    ctx.translate(15, padT + chartH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText("Quality Acceptance Rate (%)", 0, 0);
    ctx.restore();

    const colorMap = {
      "Reliable Partner": "#059669",
      "Standard / Monitor": "#d97706",
      "Needs Attention": "#dc2626",
    };

    const points = [];
    vendors.forEach((v) => {
      if (v.on_time_rate == null || v.accept_rate == null) return;
      const xVal = Math.max(xMin, Math.min(xMax, v.on_time_rate));
      const yVal = Math.max(yMin, Math.min(yMax, v.accept_rate));
      const px = padL + ((xVal - xMin) / (xMax - xMin)) * chartW;
      const py = padT + chartH - ((yVal - yMin) / (yMax - yMin)) * chartH;
      const col = colorMap[v.cluster] || "#64748b";

      // Soft halo
      ctx.fillStyle = col + "28";
      ctx.beginPath();
      ctx.arc(px, py, 14, 0, Math.PI * 2);
      ctx.fill();

      // Core dot
      ctx.fillStyle = col;
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(px, py, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      // Short vendor label
      const short = v.vendor_name.split(" ")[0];
      ctx.fillStyle = "#0f172a";
      ctx.font = "600 10.5px Inter, Segoe UI, Arial, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(short, px, py - 12);

      points.push({ px, py, v });
    });

    canvas.onmousemove = (e) => {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const hit = points.find((p) => Math.hypot(mx - p.px, my - p.py) <= 15);
      if (hit) {
        const d = hit.v;
        showTip(
          e.clientX,
          e.clientY,
          `<strong>${d.vendor_name}</strong><br>Cluster: ${d.cluster}<br>On-Time: ${d.on_time_rate}%<br>Acceptance: ${d.accept_rate}%<br>Avg Delay: ${d.avg_delay} days`
        );
      } else {
        hideTip();
      }
    };
    canvas.onmouseleave = hideTip;
  };
})();
