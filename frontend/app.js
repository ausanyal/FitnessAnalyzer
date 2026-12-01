// PulseCoach — Pixel Watch Health Tracker & Gemini AI Coach frontend

const state = {
  days: 30,
  chartMode: "readiness_sleep",
  dashboard: null,
  chatMessages: [],
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function showToast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.style.borderColor = isError ? "var(--rose)" : "var(--accent)";
  el.hidden = false;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    el.hidden = true;
  }, 4200);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

// Safe lightweight Markdown -> DOM renderer (no unsanitized innerHTML)
function renderMarkdown(container, md) {
  container.textContent = "";
  const lines = (md || "").split("\n");
  let ul = null;

  const appendInline = (parent, text) => {
    const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
    let last = 0;
    let match;
    while ((match = tokenRe.exec(text)) !== null) {
      if (match.index > last) {
        parent.appendChild(document.createTextNode(text.slice(last, match.index)));
      }
      const tok = match[0];
      if (tok.startsWith("**")) {
        const strong = document.createElement("strong");
        strong.textContent = tok.slice(2, -2);
        parent.appendChild(strong);
      } else if (tok.startsWith("`")) {
        const code = document.createElement("code");
        code.textContent = tok.slice(1, -1);
        parent.appendChild(code);
      } else if (tok.startsWith("*")) {
        const em = document.createElement("em");
        em.textContent = tok.slice(1, -1);
        parent.appendChild(em);
      }
      last = match.index + tok.length;
    }
    if (last < text.length) {
      parent.appendChild(document.createTextNode(text.slice(last)));
    }
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      ul = null;
      continue;
    }
    if (line.startsWith("### ")) {
      ul = null;
      const h = document.createElement("h3");
      appendInline(h, line.slice(4));
      container.appendChild(h);
    } else if (line.startsWith("#### ")) {
      ul = null;
      const h = document.createElement("h4");
      appendInline(h, line.slice(5));
      container.appendChild(h);
    } else if (line.startsWith("> ")) {
      ul = null;
      const bq = document.createElement("blockquote");
      appendInline(bq, line.slice(2));
      container.appendChild(bq);
    } else if (line.startsWith("- ") || line.startsWith("* ")) {
      if (!ul) {
        ul = document.createElement("ul");
        container.appendChild(ul);
      }
      const li = document.createElement("li");
      appendInline(li, line.slice(2));
      ul.appendChild(li);
    } else {
      ul = null;
      const p = document.createElement("p");
      appendInline(p, line);
      container.appendChild(p);
    }
  }
}

function formatDuration(min) {
  if (min == null) return "—";
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return `${h}h ${m}m`;
}

function renderKpis(data) {
  const grid = $("#kpi-grid");
  grid.textContent = "";
  const metrics = data.metrics || [];
  const latest = metrics[metrics.length - 1];
  const b = data.baselines || {};
  if (!latest) return;

  const cards = [
    {
      label: "Readiness",
      value: latest.readiness_score ?? "—",
      unit: "/100",
      sub: `30d avg ${b.readiness_score?.mean ?? "—"} · 7d ${b.readiness_score?.avg_7d ?? "—"}`,
      status: b.readiness_score?.status || "normal",
    },
    {
      label: "Sleep Score",
      value: latest.sleep_score ?? "—",
      unit: "/100",
      sub: `${formatDuration(latest.sleep_duration_min)} (${latest.bedtime || "—"} → ${latest.wake_time || "—"})`,
      status: b.sleep_score?.status || "normal",
    },
    {
      label: "HRV (RMSSD)",
      value: latest.hrv_rmssd ?? "—",
      unit: "ms",
      sub: `Baseline ${b.hrv_rmssd?.range_low ?? "—"}–${b.hrv_rmssd?.range_high ?? "—"} ms`,
      status: b.hrv_rmssd?.status || "normal",
    },
    {
      label: "Resting HR",
      value: latest.resting_hr ?? "—",
      unit: "bpm",
      sub: `Baseline ${b.resting_hr?.mean ?? "—"} bpm (${b.resting_hr?.delta >= 0 ? "+" : ""}${b.resting_hr?.delta ?? 0})`,
      status: b.resting_hr?.status || "normal",
    },
    {
      label: "Skin Temp & Breathing",
      value: latest.skin_temp_delta != null ? `${latest.skin_temp_delta >= 0 ? "+" : ""}${latest.skin_temp_delta.toFixed(2)}` : "—",
      unit: "°C",
      sub: `Breathing ${latest.breathing_rate ?? "—"} brpm (avg ${b.breathing_rate?.mean ?? "—"})`,
      status: b.skin_temp_delta?.status || "normal",
    },
    {
      label: "Steps & Active Zone",
      value: latest.steps != null ? latest.steps.toLocaleString() : "—",
      unit: "steps",
      sub: `${latest.active_zone_min ?? 0} Active Zone Min · ${latest.calories ?? "—"} kcal`,
      status: b.steps?.status || "normal",
    },
  ];

  for (const c of cards) {
    const el = document.createElement("article");
    el.className = "kpi-card";

    const top = document.createElement("div");
    top.className = "kpi-top";
    const lbl = document.createElement("span");
    lbl.textContent = c.label;
    const badge = document.createElement("span");
    badge.className = `badge badge-${c.status}`;
    badge.textContent = c.status;
    top.append(lbl, badge);

    const val = document.createElement("div");
    val.className = "kpi-value";
    val.textContent = String(c.value);
    const unit = document.createElement("span");
    unit.className = "kpi-unit";
    unit.textContent = c.unit;
    val.appendChild(unit);

    const sub = document.createElement("div");
    sub.className = "kpi-sub";
    sub.textContent = c.sub;

    el.append(top, val, sub);
    grid.appendChild(el);
  }
}

function createSvgEl(tag, attrs = {}) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

function renderChart(data) {
  const svg = $("#trend-svg");
  const legend = $("#chart-legend");
  const tooltip = $("#chart-tooltip");
  svg.textContent = "";
  legend.textContent = "";
  tooltip.hidden = true;

  const rows = data.metrics || [];
  if (!rows.length) return;

  const W = 760;
  const H = 270;
  const pad = { top: 20, right: 20, bottom: 32, left: 44 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const xAt = (i) => pad.left + (rows.length === 1 ? plotW / 2 : (i / (rows.length - 1)) * plotW);

  const addLegend = (items) => {
    for (const item of items) {
      const span = document.createElement("span");
      span.className = "legend-item";
      const dot = document.createElement("span");
      dot.className = "legend-dot";
      dot.style.background = item.color;
      span.append(dot, document.createTextNode(item.label));
      legend.appendChild(span);
    }
  };

  // X-axis date ticks
  const tickStep = Math.max(1, Math.floor(rows.length / 6));
  rows.forEach((r, i) => {
    if (i % tickStep === 0 || i === rows.length - 1) {
      const txt = createSvgEl("text", {
        x: xAt(i),
        y: H - 8,
        fill: "var(--text-muted)",
        "font-size": 11,
        "text-anchor": "middle",
      });
      txt.textContent = r.date.slice(5);
      svg.appendChild(txt);
    }
  });

  if (state.chartMode === "sleep_stages") {
    $("#chart-subtitle").textContent = "Nightly Deep, REM, and Light sleep duration (minutes)";
    const maxMin = Math.max(540, ...rows.map((r) => r.sleep_duration_min || 0));
    const barW = Math.max(6, (plotW / rows.length) * 0.64);
    const yAt = (v) => pad.top + plotH - (v / maxMin) * plotH;

    for (let t = 0; t <= 4; t++) {
      const val = Math.round((maxMin / 4) * t);
      const y = yAt(val);
      svg.appendChild(createSvgEl("line", { x1: pad.left, x2: W - pad.right, y1: y, y2: y, stroke: "var(--border)" }));
      const lbl = createSvgEl("text", { x: pad.left - 8, y: y + 4, fill: "var(--text-muted)", "font-size": 11, "text-anchor": "end" });
      lbl.textContent = `${(val / 60).toFixed(1)}h`;
      svg.appendChild(lbl);
    }

    rows.forEach((r, i) => {
      const x = xAt(i) - barW / 2;
      const deep = r.deep_sleep_min || 0;
      const rem = r.rem_sleep_min || 0;
      const light = r.light_sleep_min || 0;

      let cursor = 0;
      const segs = [
        { v: deep, color: "#6366f1" },
        { v: rem, color: "#38bdf8" },
        { v: light, color: "#10b981" },
      ];
      for (const s of segs) {
        const yTop = yAt(cursor + s.v);
        const yBot = yAt(cursor);
        svg.appendChild(
          createSvgEl("rect", {
            x,
            y: yTop,
            width: barW,
            height: Math.max(1, yBot - yTop),
            fill: s.color,
            rx: 2,
          })
        );
        cursor += s.v;
      }
    });

    addLegend([
      { color: "#6366f1", label: "Deep Sleep" },
      { color: "#38bdf8", label: "REM Sleep" },
      { color: "#10b981", label: "Light Sleep" },
    ]);
  } else {
    let series = [];
    let bandKey = null;
    if (state.chartMode === "readiness_sleep") {
      $("#chart-subtitle").textContent = "Readiness & Sleep Score (0–100) with Readiness ±1 SD baseline band";
      series = [
        { key: "readiness_score", label: "Readiness Score", color: "#10b981" },
        { key: "sleep_score", label: "Sleep Score", color: "#6366f1" },
      ];
      bandKey = "readiness_score";
    } else if (state.chartMode === "hrv_rhr") {
      $("#chart-subtitle").textContent = "Heart Rate Variability (ms) & Resting Heart Rate (bpm) with HRV baseline band";
      series = [
        { key: "hrv_rmssd", label: "HRV (ms)", color: "#38bdf8" },
        { key: "resting_hr", label: "Resting HR (bpm)", color: "#f43f5e" },
      ];
      bandKey = "hrv_rmssd";
    } else {
      $("#chart-subtitle").textContent = "Daily Steps (÷100) & Active Zone Minutes";
      series = [
        { key: "steps", label: "Steps (×100)", color: "#10b981", scale: 0.01 },
        { key: "active_zone_min", label: "Active Zone Min", color: "#f59e0b", scale: 1 },
      ];
      bandKey = null;
    }

    const allVals = [];
    for (const s of series) {
      for (const r of rows) {
        if (r[s.key] != null) allVals.push(r[s.key] * (s.scale || 1));
      }
    }
    const minV = Math.floor(Math.min(...allVals) * 0.88);
    const maxV = Math.ceil(Math.max(...allVals) * 1.08);
    const yAt = (v) => pad.top + plotH - ((v - minV) / Math.max(1, maxV - minV)) * plotH;

    // Horizontal gridlines
    for (let t = 0; t <= 4; t++) {
      const val = minV + ((maxV - minV) / 4) * t;
      const y = yAt(val);
      svg.appendChild(createSvgEl("line", { x1: pad.left, x2: W - pad.right, y1: y, y2: y, stroke: "var(--border)" }));
      const lbl = createSvgEl("text", { x: pad.left - 8, y: y + 4, fill: "var(--text-muted)", "font-size": 11, "text-anchor": "end" });
      lbl.textContent = Math.round(val);
      svg.appendChild(lbl);
    }

    // Personal baseline shaded band
    if (bandKey && data.baselines?.[bandKey]) {
      const b = data.baselines[bandKey];
      const yHigh = yAt(Math.min(maxV, b.range_high));
      const yLow = yAt(Math.max(minV, b.range_low));
      svg.appendChild(
        createSvgEl("rect", {
          x: pad.left,
          y: yHigh,
          width: plotW,
          height: Math.max(2, yLow - yHigh),
          fill: "rgba(16, 185, 129, 0.10)",
        })
      );
    }

    // Lines & points
    for (const s of series) {
      const pts = rows
        .map((r, i) => (r[s.key] != null ? `${xAt(i)},${yAt(r[s.key] * (s.scale || 1))}` : null))
        .filter(Boolean);
      if (pts.length) {
        svg.appendChild(
          createSvgEl("polyline", {
            points: pts.join(" "),
            fill: "none",
            stroke: s.color,
            "stroke-width": 2.4,
            "stroke-linejoin": "round",
            "stroke-linecap": "round",
          })
        );
      }
      rows.forEach((r, i) => {
        if (r[s.key] == null) return;
        svg.appendChild(
          createSvgEl("circle", {
            cx: xAt(i),
            cy: yAt(r[s.key] * (s.scale || 1)),
            r: 3.3,
            fill: s.color,
          })
        );
      });
    }

    addLegend(series);
  }

  // Invisible hover columns for crisp tooltip
  const colW = plotW / Math.max(1, rows.length);
  rows.forEach((r, i) => {
    const hit = createSvgEl("rect", {
      x: xAt(i) - colW / 2,
      y: pad.top,
      width: colW,
      height: plotH,
      fill: "transparent",
      style: "cursor: crosshair;",
    });
    hit.addEventListener("mouseenter", () => {
      tooltip.textContent = "";
      const title = document.createElement("strong");
      title.textContent = r.date;
      tooltip.appendChild(title);

      const lines = [
        `Readiness: ${r.readiness_score ?? "—"} · Sleep: ${r.sleep_score ?? "—"}`,
        `Sleep: ${formatDuration(r.sleep_duration_min)} (${r.bedtime || "—"}–${r.wake_time || "—"})`,
        `HRV: ${r.hrv_rmssd ?? "—"} ms · RHR: ${r.resting_hr ?? "—"} bpm`,
        `Temp Δ: ${r.skin_temp_delta != null ? `${r.skin_temp_delta >= 0 ? "+" : ""}${r.skin_temp_delta}°C` : "—"} · Steps: ${r.steps?.toLocaleString() ?? "—"}`,
      ];
      if (r.notes) lines.push(`Note: ${r.notes}`);
      for (const l of lines) {
        const div = document.createElement("div");
        div.textContent = l;
        tooltip.appendChild(div);
      }

      const pct = xAt(i) / W;
      tooltip.style.left = pct > 0.65 ? `${Math.max(8, pct * 100 - 28)}%` : `${Math.min(72, pct * 100 + 2)}%`;
      tooltip.style.top = "14px";
      tooltip.hidden = false;
    });
    hit.addEventListener("mouseleave", () => {
      tooltip.hidden = true;
    });
    svg.appendChild(hit);
  });
}

function renderAnomalies(anomalies) {
  const list = $("#anomalies-list");
  list.textContent = "";
  if (!anomalies || !anomalies.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "All vitals and sleep timing are within your normal personal baseline.";
    list.appendChild(p);
    return;
  }
  for (const a of anomalies) {
    const item = document.createElement("div");
    item.className = "list-item";

    const head = document.createElement("div");
    head.className = "list-item-head";
    const title = document.createElement("span");
    title.className = "list-item-title";
    title.textContent = a.title;
    const badge = document.createElement("span");
    badge.className = `badge badge-${a.severity}`;
    badge.textContent = a.date;
    head.append(title, badge);

    const body = document.createElement("p");
    body.className = "list-item-body";
    body.textContent = a.detail;

    item.append(head, body);
    list.appendChild(item);
  }
}

function renderCorrelations(corr) {
  const box = $("#calendar-correlations");
  box.textContent = "";
  if (!corr) return;

  const addItem = (title, tag, detail, severity = "normal") => {
    const item = document.createElement("div");
    item.className = "list-item";
    const head = document.createElement("div");
    head.className = "list-item-head";
    const t = document.createElement("span");
    t.className = "list-item-title";
    t.textContent = title;
    const b = document.createElement("span");
    b.className = `badge badge-${severity}`;
    b.textContent = tag;
    head.append(t, b);
    const p = document.createElement("p");
    p.className = "list-item-body";
    p.textContent = detail;
    item.append(head, p);
    box.appendChild(item);
  };

  for (const lw of corr.late_evening_impacts || []) {
    addItem(
      `Late evening event: ${lw.event}`,
      lw.date,
      `Ended at ${lw.ended_at} → bedtime shifted to ${lw.bedtime} (Sleep Score: ${lw.sleep_score}).`,
      "watch"
    );
  }
  for (const mw of corr.missed_workouts || []) {
    addItem(
      `Missed workout: ${mw.event}`,
      mw.date,
      `Scheduled at ${mw.scheduled_time}, but only ${mw.active_zone_min} Active Zone Min logged.`,
      "watch"
    );
  }
  if ((corr.tomorrow_events || []).length) {
    const first = corr.tomorrow_events[0];
    addItem(
      `Tomorrow (${corr.tomorrow_date}): ${corr.tomorrow_events.length} events`,
      first.start_time,
      `First up: ${first.title} (${first.start_time}–${first.end_time}).`,
      "optimal"
    );
  }
  if (!box.childNodes.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No calendar conflicts detected against your sleep or workout goals.";
    box.appendChild(p);
  }
}

function renderExperiments(exps) {
  const list = $("#experiments-list");
  list.textContent = "";
  if (!exps || !exps.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No habit experiments yet. Start one to measure how a routine change affects your baseline.";
    list.appendChild(p);
    return;
  }
  for (const e of exps) {
    const item = document.createElement("div");
    item.className = "list-item";
    const head = document.createElement("div");
    head.className = "list-item-head";

    const title = document.createElement("span");
    title.className = "list-item-title";
    title.textContent = e.name;

    const metricLabel = (e.target_metric || "metric").replace(/_/g, " ");
    const deltaText =
      e.delta != null
        ? `${e.delta >= 0 ? "+" : ""}${e.delta} ${metricLabel}`
        : `${e.days_tracked}d tracked`;
    const badge = document.createElement("span");
    badge.className = `badge ${e.delta != null && e.delta >= 0 ? "badge-optimal" : "badge-watch"}`;
    badge.textContent = deltaText;
    head.append(title, badge);

    const body = document.createElement("p");
    body.className = "list-item-body";
    body.textContent = `${e.hypothesis} · Started ${e.start_date} (Before: ${e.before_avg ?? "—"} → During: ${e.during_avg ?? "—"})`;

    item.append(head, body);
    list.appendChild(item);
  }
}

function renderBriefing(briefings) {
  const box = $("#briefing-body");
  if (!briefings || !briefings.length) return;
  renderMarkdown(box, briefings[0].content);
}

function renderChat(messages) {
  const container = $("#chat-messages");
  container.textContent = "";
  if (!messages.length) {
    const welcome = document.createElement("div");
    welcome.className = "chat-bubble chat-assistant markdown-body";
    renderMarkdown(
      welcome,
      "Hi! I'm **PulseCoach**, connected to your Pixel Watch metrics and Google Calendar. Ask me about your sleep, HRV dips, illness/travel signals, or tomorrow's schedule."
    );
    container.appendChild(welcome);
    return;
  }
  for (const m of messages) {
    const div = document.createElement("div");
    div.className = `chat-bubble ${m.role === "user" ? "chat-user" : "chat-assistant markdown-body"}`;
    if (m.role === "user") {
      div.textContent = m.content;
    } else {
      renderMarkdown(div, m.content);
    }
    container.appendChild(div);
  }
  container.scrollTop = container.scrollHeight;
}

function updateConnectionUi(data) {
  const pill = $("#connection-pill");
  const conn = data.connection || {};
  const cfg = data.config || {};
  if (conn.health_connected && conn.calendar_connected) {
    pill.textContent = "Health + Calendar Live";
    pill.className = "pill pill-live";
    $("#disconnect-google-btn").hidden = false;
  } else if (conn.health_connected) {
    pill.textContent = "Google Health Live";
    pill.className = "pill pill-live";
    $("#disconnect-google-btn").hidden = false;
  } else if (conn.calendar_connected) {
    pill.textContent = "Calendar Live (Connect Health)";
    pill.className = "pill pill-demo";
    $("#disconnect-google-btn").hidden = false;
  } else {
    pill.textContent = `Demo ${state.days}d`;
    pill.className = "pill pill-demo";
    $("#disconnect-google-btn").hidden = true;
  }
  $("#connect-health-btn").textContent = conn.health_connected
    ? "✓ Pixel Watch Connected (Reconnect)"
    : "Connect Pixel Watch (Google Health)";
  $("#connect-calendar-btn").textContent = conn.calendar_connected
    ? "✓ Calendar Connected (Reconnect)"
    : "Connect Google Calendar";

  $("#coach-model-label").textContent = cfg.has_gemini_api_key
    ? `Live · ${cfg.gemini_model}`
    : `Preview mode (add Gemini API key in Settings)`;

  // Populate settings dialog fields
  $("#set-google-id").value = cfg.google_client_id || "";
  $("#set-gemini-model").value = cfg.gemini_model || "gemini-4-hydrogen";
  $("#set-bedtime").value = cfg.target_bedtime || "23:00";
  $("#set-sleep-hrs").value = cfg.target_sleep_hours ?? 7.5;
  $("#set-steps").value = cfg.target_steps ?? 9000;
  $("#redirect-uri-display").textContent = cfg.google_redirect_uri || "http://127.0.0.1:8765/auth/google/callback";
}

async function loadDashboard() {
  const data = await api(`/api/dashboard?days=${state.days}`);
  state.dashboard = data;
  renderKpis(data);
  renderChart(data);
  renderAnomalies(data.anomalies);
  renderCorrelations(data.correlations);
  renderExperiments(data.experiments);
  renderBriefing(data.briefings);
  updateConnectionUi(data);
}

async function loadChat() {
  const data = await api("/api/chat");
  state.chatMessages = data.messages || [];
  renderChat(state.chatMessages);
}

async function triggerBriefing(kind) {
  const btn = kind === "morning" ? $("#btn-morning-briefing") : $("#btn-evening-briefing");
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await api("/api/briefing", {
      method: "POST",
      body: JSON.stringify({ kind }),
    });
    renderMarkdown($("#briefing-body"), res.briefing.content);
    showToast(`${kind === "morning" ? "Morning" : "Evening"} briefing ready (${res.briefing.model}).`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function sendChat(text) {
  const input = $("#chat-input");
  const sendBtn = $("#chat-send-btn");
  const message = text.trim();
  if (!message) return;

  state.chatMessages.push({ role: "user", content: message });
  renderChat(state.chatMessages);
  input.value = "";
  sendBtn.disabled = true;
  sendBtn.textContent = "...";

  try {
    const res = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
    });
    state.chatMessages.push(res.reply);
    renderChat(state.chatMessages);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = "Send";
    input.focus();
  }
}

function wireEvents() {
  // Date range switcher
  $$(".topbar-actions .seg-btn[data-days]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      $$(".topbar-actions .seg-btn[data-days]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.days = Number(btn.dataset.days);
      await loadDashboard();
    });
  });

  // Chart tabs
  $$("#chart-tabs .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$("#chart-tabs .seg-btn").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      state.chartMode = btn.dataset.chart;
      if (state.dashboard) renderChart(state.dashboard);
    });
  });

  // Theme toggle
  $("#theme-toggle").addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("pulsecoach-theme", next);
    $("#theme-toggle").textContent = next === "dark" ? "☀" : "☾";
  });

  // Briefings
  $("#btn-morning-briefing").addEventListener("click", () => triggerBriefing("morning"));
  $("#btn-evening-briefing").addEventListener("click", () => triggerBriefing("evening"));

  // Chat
  $("#chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendChat($("#chat-input").value);
  });
  $$(".quick-prompts .chip").forEach((chip) => {
    chip.addEventListener("click", () => sendChat(chip.dataset.prompt));
  });
  $("#clear-chat-btn").addEventListener("click", async () => {
    await api("/api/chat/clear", { method: "POST" });
    state.chatMessages = [];
    renderChat([]);
  });

  // Sync Google
  $("#sync-btn").addEventListener("click", async () => {
    const btn = $("#sync-btn");
    btn.disabled = true;
    btn.textContent = "Syncing...";
    try {
      const res = await api("/api/sync", { method: "POST", body: JSON.stringify({ days: state.days }) });
      state.dashboard = res.dashboard;
      renderKpis(res.dashboard);
      renderChart(res.dashboard);
      renderAnomalies(res.dashboard.anomalies);
      renderCorrelations(res.dashboard.correlations);
      updateConnectionUi(res.dashboard);
      const warnCount = (res.sync.warnings || []).length;
      if (res.sync.synced_days === 0 && warnCount > 0) {
        showToast(`Calendar synced (${res.sync.synced_events} events), but Health API returned: ${res.sync.warnings[0]}`, true);
      } else if (warnCount > 0) {
        showToast(`Synced ${res.sync.synced_days} health days & ${res.sync.synced_events} calendar events (${warnCount} partial warnings).`);
      } else {
        showToast(`Synced ${res.sync.synced_days} Pixel Watch days & ${res.sync.synced_events} calendar events!`);
      }
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Sync Google";
    }
  });

  // Settings Modal
  const settingsDialog = $("#settings-dialog");
  $("#settings-btn").addEventListener("click", () => settingsDialog.showModal());
  $("#close-settings-btn").addEventListener("click", () => settingsDialog.close());
  $("#cancel-settings-btn").addEventListener("click", () => settingsDialog.close());

  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {
      google_client_id: $("#set-google-id").value.trim(),
      gemini_model: $("#set-gemini-model").value,
      target_bedtime: $("#set-bedtime").value,
      target_sleep_hours: Number($("#set-sleep-hrs").value),
      target_steps: Number($("#set-steps").value),
    };
    const secret = $("#set-google-secret").value.trim();
    if (secret) body.google_client_secret = secret;
    const apiKey = $("#set-gemini-key").value.trim();
    if (apiKey) body.gemini_api_key = apiKey;

    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify(body) });
      $("#set-google-secret").value = "";
      $("#set-gemini-key").value = "";
      settingsDialog.close();
      await loadDashboard();
      showToast("Settings saved.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#connect-health-btn").addEventListener("click", async () => {
    try {
      const res = await api("/auth/google/start?provider=google_health");
      window.location.href = res.auth_url;
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#connect-calendar-btn").addEventListener("click", async () => {
    try {
      const res = await api("/auth/google/start?provider=google_calendar");
      window.location.href = res.auth_url;
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#disconnect-google-btn").addEventListener("click", async () => {
    await api("/auth/google/disconnect", { method: "POST" });
    await loadDashboard();
    showToast("Disconnected Google account.");
  });

  $("#reset-demo-btn").addEventListener("click", async () => {
    await api("/api/demo/reset", { method: "POST" });
    settingsDialog.close();
    await loadDashboard();
    showToast("Demo 30-day Pixel Watch dataset reloaded.");
  });

  // New Experiment Modal
  const expDialog = $("#exp-dialog");
  $("#open-exp-btn").addEventListener("click", () => {
    $("#exp-start-date").value = new Date().toISOString().slice(0, 10);
    expDialog.showModal();
  });
  $("#close-exp-btn").addEventListener("click", () => expDialog.close());
  $("#cancel-exp-btn").addEventListener("click", () => expDialog.close());
  $("#exp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api("/api/experiments", {
        method: "POST",
        body: JSON.stringify({
          name: fd.get("name"),
          hypothesis: fd.get("hypothesis"),
          start_date: fd.get("start_date"),
          target_metric: fd.get("target_metric"),
        }),
      });
      e.target.reset();
      expDialog.close();
      await loadDashboard();
      showToast("Experiment started!");
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

async function init() {
  const savedTheme = localStorage.getItem("pulsecoach-theme");
  if (savedTheme === "light" || savedTheme === "dark") {
    document.documentElement.setAttribute("data-theme", savedTheme);
    $("#theme-toggle").textContent = savedTheme === "dark" ? "☀" : "☾";
  }

  wireEvents();
  await Promise.all([loadDashboard(), loadChat()]);

  if (new URLSearchParams(window.location.search).get("oauth") === "connected") {
    showToast("Google Health & Calendar connected! Click 'Sync Google' to pull your Pixel Watch data.");
    history.replaceState({}, "", "/");
  }
}

init().catch((err) => showToast(err.message, true));
