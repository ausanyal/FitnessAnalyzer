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
  } else if (state.chartMode === "sleep_ribbon") {
    $("#chart-subtitle").textContent = "Circadian Sleep Window (Bedtime → Wake) — spots bedtime drift & travel shifts";
    // Y axis: hours from 20:00 (0) to 12:00 next day (16 hours = 960 min)
    const toOffsetMin = (hhmm) => {
      if (!hhmm || !hhmm.includes(":")) return null;
      const [h, m] = hhmm.split(":").map(Number);
      let mins = h * 60 + m;
      if (mins < 14 * 60) mins += 24 * 60;
      return mins - 20 * 60; // 20:00 -> 0, 00:00 -> 240, 08:00 -> 720, 12:00 -> 960
    };
    const yAt = (offMin) => pad.top + (Math.max(0, Math.min(960, offMin)) / 960) * plotH;
    const hourMarks = [
      { min: 0, label: "20:00" },
      { min: 180, label: "23:00" },
      { min: 360, label: "02:00" },
      { min: 540, label: "05:00" },
      { min: 720, label: "08:00" },
      { min: 900, label: "11:00" },
    ];
    for (const hm of hourMarks) {
      const y = yAt(hm.min);
      svg.appendChild(createSvgEl("line", { x1: pad.left, x2: W - pad.right, y1: y, y2: y, stroke: "var(--border)" }));
      const lbl = createSvgEl("text", { x: pad.left - 8, y: y + 4, fill: "var(--text-muted)", "font-size": 10, "text-anchor": "end" });
      lbl.textContent = hm.label;
      svg.appendChild(lbl);
    }
    // Target bedtime guide line
    const targetBed = toOffsetMin(data.config?.target_bedtime || "23:00");
    if (targetBed != null) {
      svg.appendChild(
        createSvgEl("line", {
          x1: pad.left,
          x2: W - pad.right,
          y1: yAt(targetBed),
          y2: yAt(targetBed),
          stroke: "#f59e0b",
          "stroke-dasharray": "5 4",
          "stroke-width": 1.4,
        })
      );
    }
    const barW = Math.max(7, (plotW / rows.length) * 0.62);
    rows.forEach((r, i) => {
      const bOff = toOffsetMin(r.bedtime);
      const wOff = toOffsetMin(r.wake_time);
      if (bOff == null || wOff == null || wOff <= bOff) return;
      const y1 = yAt(bOff);
      const y2 = yAt(wOff);
      const score = r.sleep_score || 75;
      const color = score >= 82 ? "#10b981" : score >= 70 ? "#6366f1" : "#f43f5e";
      svg.appendChild(
        createSvgEl("rect", {
          x: xAt(i) - barW / 2,
          y: y1,
          width: barW,
          height: Math.max(4, y2 - y1),
          fill: color,
          rx: 4,
          opacity: 0.9,
        })
      );
    });
    addLegend([
      { color: "#10b981", label: "Sleep ≥ 82" },
      { color: "#6366f1", label: "Sleep 70–81" },
      { color: "#f43f5e", label: "Sleep < 70" },
      { color: "#f59e0b", label: `Target Bedtime (${data.config?.target_bedtime || "23:00"})` },
    ]);
  } else if (state.chartMode === "quadrant") {
    $("#chart-subtitle").textContent = "Recovery (Readiness) vs. Daily Strain (Steps + Active Zone Min) — Quadrant Zones";
    // Remove date ticks for 2D scatter
    svg.textContent = "";
    const pts = data.derivatives?.quadrant_points || [];
    const xQ = (s) => pad.left + (Math.max(0, Math.min(100, s)) / 100) * plotW;
    const yQ = (r) => pad.top + plotH - (Math.max(0, Math.min(100, r)) / 100) * plotH;

    // 4 quadrant zones
    const midX = xQ(50);
    const midY = yQ(70);
    svg.appendChild(createSvgEl("rect", { x: midX, y: pad.top, width: W - pad.right - midX, height: midY - pad.top, fill: "rgba(16,185,129,0.08)" }));
    svg.appendChild(createSvgEl("rect", { x: pad.left, y: midY, width: midX - pad.left, height: pad.top + plotH - midY, fill: "rgba(245,158,11,0.06)" }));
    svg.appendChild(createSvgEl("rect", { x: midX, y: midY, width: W - pad.right - midX, height: pad.top + plotH - midY, fill: "rgba(244,63,94,0.08)" }));
    svg.appendChild(createSvgEl("line", { x1: midX, x2: midX, y1: pad.top, y2: pad.top + plotH, stroke: "var(--border)", "stroke-dasharray": "4 4" }));
    svg.appendChild(createSvgEl("line", { x1: pad.left, x2: W - pad.right, y1: midY, y2: midY, stroke: "var(--border)", "stroke-dasharray": "4 4" }));

    const zoneLabels = [
      { x: W - pad.right - 8, y: pad.top + 16, text: "PEAK / PRODUCTIVE", anchor: "end", color: "#34d399" },
      { x: pad.left + 8, y: pad.top + 16, text: "RECOVERED / LIGHT LOAD", anchor: "start", color: "#38bdf8" },
      { x: W - pad.right - 8, y: pad.top + plotH - 8, text: "OVERREACHING", anchor: "end", color: "#fb7185" },
      { x: pad.left + 8, y: pad.top + plotH - 8, text: "RECOVERY NEEDED", anchor: "start", color: "#fbbf24" },
    ];
    for (const zl of zoneLabels) {
      const t = createSvgEl("text", { x: zl.x, y: zl.y, fill: zl.color, "font-size": 10, "font-weight": 700, "text-anchor": zl.anchor });
      t.textContent = zl.text;
      svg.appendChild(t);
    }

    pts.forEach((p, idx) => {
      const isLatest = idx === pts.length - 1;
      const c = createSvgEl("circle", {
        cx: xQ(p.strain),
        cy: yQ(p.recovery),
        r: isLatest ? 7 : 4.5,
        fill: isLatest ? "#10b981" : "#6366f1",
        stroke: isLatest ? "#fff" : "none",
        "stroke-width": isLatest ? 2 : 0,
        opacity: isLatest ? 1 : 0.78,
        style: "cursor: pointer;",
      });
      c.addEventListener("mouseenter", () => {
        tooltip.textContent = "";
        const h = document.createElement("strong");
        h.textContent = p.date + (isLatest ? " (Latest)" : "");
        tooltip.appendChild(h);
        [`Recovery: ${p.recovery}/100`, `Strain Index: ${p.strain}/100`, `Steps: ${p.steps.toLocaleString()} · AZM: ${p.azm}`].forEach((l) => {
          const d = document.createElement("div");
          d.textContent = l;
          tooltip.appendChild(d);
        });
        tooltip.style.left = "18px";
        tooltip.style.top = "14px";
        tooltip.hidden = false;
      });
      c.addEventListener("mouseleave", () => {
        tooltip.hidden = true;
      });
      svg.appendChild(c);
    });

    addLegend([
      { color: "#10b981", label: "Latest Day" },
      { color: "#6366f1", label: "Past 30 Days (X = Strain, Y = Recovery)" },
    ]);
    return;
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

function renderCorrelations() {
  // Calendar integration intentionally disabled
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
      "Hi! I'm **PulseCoach**, connected to your Pixel Watch (Google Health) metrics. Ask me about your sleep stages, HRV dips, illness/travel signals, or workout recovery."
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
  if (conn.health_connected) {
    pill.textContent = "Pixel Watch Live";
    pill.className = "pill pill-live";
    $("#disconnect-google-btn").hidden = false;
  } else {
    pill.textContent = `Demo ${state.days}d`;
    pill.className = "pill pill-demo";
    $("#disconnect-google-btn").hidden = true;
  }
  $("#connect-health-btn").textContent = conn.health_connected
    ? "✓ Pixel Watch Connected (Reconnect)"
    : "Connect Pixel Watch (Google Health)";

  $("#coach-model-label").textContent = cfg.has_gemini_api_key
    ? `Live · ${cfg.gemini_model}`
    : `Preview mode (add Gemini API key in Settings)`;

  // Populate settings dialog fields
  $("#set-google-id").value = cfg.google_client_id || "";
  $("#set-gemini-model").value = cfg.gemini_model || "gemini-4-hydrogen";
  if ($("#chat-model-select") && !$("#chat-model-select").dataset.userPicked) {
    $("#chat-model-select").value = cfg.gemini_model || "gemini-4-hydrogen";
  }
  $("#set-bedtime").value = cfg.target_bedtime || "23:00";
  $("#set-sleep-hrs").value = cfg.target_sleep_hours ?? 7.5;
  $("#set-steps").value = cfg.target_steps ?? 9000;
  $("#redirect-uri-display").textContent = cfg.google_redirect_uri || "http://127.0.0.1:8765/auth/google/callback";
}

function renderDerivatives(deriv) {
  const grid = $("#deriv-grid");
  if (!grid) return;
  grid.textContent = "";
  if (!deriv || !deriv.acwr) return;

  const { acwr, autonomic, sleep_circadian: sc, illness_radar: radar } = deriv;
  const cards = [
    {
      label: "Training Load (ACWR)",
      value: acwr.ratio ?? "—",
      unit: "ratio",
      sub: `${acwr.zone} · Acute ${acwr.acute_load} vs Chronic ${acwr.chronic_load}`,
      status: acwr.status || "normal",
    },
    {
      label: "Autonomic HRV CV%",
      value: autonomic?.hrv_cv_pct != null ? `${autonomic.hrv_cv_pct}%` : "—",
      unit: "7d CV",
      sub: `${autonomic?.cv_label || "—"} · HRV/RHR ${autonomic?.hrv_rhr_ratio ?? "—"}`,
      status: autonomic?.cv_status || "normal",
    },
    {
      label: "Sleep Debt & Circadian",
      value: sc ? `${sc.sleep_debt_14d_hrs}h` : "—",
      unit: "14d debt",
      sub: `Circadian ${sc?.circadian_score ?? "—"}/100 (±${sc?.midpoint_drift_min ?? "—"}m drift)`,
      status: sc?.debt_status || "normal",
    },
    {
      label: "Sleep Architecture (7d)",
      value: sc?.sleep_efficiency_pct != null ? `${sc.sleep_efficiency_pct}%` : "—",
      unit: "efficiency",
      sub: `Deep ${sc?.deep_pct ?? "—"}% · REM ${sc?.rem_pct ?? "—"}% · Frag ${sc?.fragmentation_index ?? "—"}/h`,
      status: (sc?.sleep_efficiency_pct || 85) >= 88 ? "optimal" : "watch",
    },
    {
      label: "Allostatic Illness Radar",
      value: radar?.score ?? "—",
      unit: "/100",
      sub: radar?.label || "—",
      status: radar?.status || "normal",
    },
  ];

  for (const c of cards) {
    const el = document.createElement("article");
    el.className = "deriv-card";
    const top = document.createElement("div");
    top.className = "kpi-top";
    const lbl = document.createElement("span");
    lbl.textContent = c.label;
    const badge = document.createElement("span");
    badge.className = `badge badge-${c.status}`;
    badge.textContent = c.status;
    top.append(lbl, badge);

    const val = document.createElement("div");
    val.className = "deriv-value";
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

function renderBiometricRadar(axes) {
  const svg = $("#radar-svg");
  if (!svg) return;
  svg.textContent = "";
  if (!axes || !axes.length) return;

  const cx = 160;
  const cy = 122;
  const R = 84;
  const n = axes.length;
  const ptAt = (i, pct) => {
    const angle = (Math.PI * 2 * i) / n - Math.PI / 2;
    const rad = (pct / 100) * R;
    return [cx + Math.cos(angle) * rad, cy + Math.sin(angle) * rad];
  };

  // Concentric rings
  for (const ring of [33, 66, 100]) {
    const pts = axes.map((_, i) => ptAt(i, ring).join(",")).join(" ");
    svg.appendChild(createSvgEl("polygon", { points: pts, fill: "none", stroke: "var(--border)", "stroke-width": 1 }));
  }

  // Spokes & labels
  axes.forEach((a, i) => {
    const [x, y] = ptAt(i, 100);
    svg.appendChild(createSvgEl("line", { x1: cx, y1: cy, x2: x, y2: y, stroke: "var(--border)" }));
    const [lx, ly] = ptAt(i, 122);
    const txt = createSvgEl("text", {
      x: lx,
      y: ly + 4,
      fill: "var(--text-muted)",
      "font-size": 10.5,
      "font-weight": 600,
      "text-anchor": "middle",
    });
    txt.textContent = a.axis;
    svg.appendChild(txt);
  });

  // Baseline polygon (indigo dashed)
  const basePts = axes.map((a, i) => ptAt(i, a.baseline).join(",")).join(" ");
  svg.appendChild(
    createSvgEl("polygon", {
      points: basePts,
      fill: "rgba(99, 102, 241, 0.14)",
      stroke: "#6366f1",
      "stroke-width": 1.8,
      "stroke-dasharray": "4 3",
    })
  );

  // Today polygon (emerald)
  const todayPts = axes.map((a, i) => ptAt(i, a.today).join(",")).join(" ");
  svg.appendChild(
    createSvgEl("polygon", {
      points: todayPts,
      fill: "rgba(16, 185, 129, 0.24)",
      stroke: "#10b981",
      "stroke-width": 2.2,
    })
  );
}

function renderHeatmap(rows) {
  const grid = $("#heatmap-grid");
  if (!grid) return;
  grid.textContent = "";
  if (!rows || !rows.length) return;

  const metric = $("#heatmap-metric")?.value || "readiness_score";
  const vals = rows.map((r) => r[metric]).filter((v) => v != null);
  const minV = vals.length ? Math.min(...vals) : 0;
  const maxV = vals.length ? Math.max(...vals) : 100;

  for (const r of rows) {
    const v = r[metric];
    const cell = document.createElement("div");
    cell.className = "heat-cell";
    const pct = v != null ? (v - minV) / Math.max(1, maxV - minV) : 0;
    const hue = pct >= 0.65 ? 158 : pct >= 0.35 ? 234 : 348;
    const alpha = 0.22 + pct * 0.68;
    cell.style.background = v != null ? `hsla(${hue}, 78%, 48%, ${alpha.toFixed(2)})` : "var(--bg)";
    cell.textContent = r.date.slice(8);
    cell.title = `${r.date} — ${metric.replace(/_/g, " ")}: ${v != null ? v : "—"}`;
    grid.appendChild(cell);
  }
}

function renderPersonalCorrelations(corrs) {
  const box = $("#correlations-list");
  if (!box) return;
  box.textContent = "";
  if (!corrs || !corrs.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "Need at least 5 days of overlapping metrics to compute personal correlations.";
    box.appendChild(p);
    return;
  }
  for (const c of corrs) {
    const item = document.createElement("div");
    item.className = "corr-item";
    const head = document.createElement("div");
    head.className = "list-item-head";
    const title = document.createElement("span");
    title.className = "list-item-title";
    title.textContent = c.label;
    const badge = document.createElement("span");
    badge.className = `badge ${c.r >= 0 ? "badge-optimal" : "badge-watch"}`;
    badge.textContent = `r = ${c.r >= 0 ? "+" : ""}${c.r.toFixed(2)} (${c.strength})`;
    head.append(title, badge);

    const track = document.createElement("div");
    track.className = "corr-bar-track";
    const fill = document.createElement("div");
    fill.className = "corr-bar-fill";
    fill.style.width = `${Math.min(100, Math.round(Math.abs(c.r) * 100))}%`;
    fill.style.background = c.r >= 0 ? "#10b981" : "#f43f5e";
    track.appendChild(fill);

    item.append(head, track);
    box.appendChild(item);
  }
}

async function loadDashboard() {
  const data = await api(`/api/dashboard?days=${state.days}`);
  state.dashboard = data;
  renderKpis(data);
  renderDerivatives(data.derivatives);
  renderChart(data);
  renderBiometricRadar(data.derivatives?.biometric_radar);
  renderHeatmap(data.metrics);
  renderPersonalCorrelations(data.derivatives?.personal_correlations);
  renderAnomalies(data.anomalies);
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
  const selectedModel = $("#chat-model-select")?.value;
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await api("/api/briefing", {
      method: "POST",
      body: JSON.stringify({ kind, model: selectedModel }),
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

async function triggerDeepResearch() {
  const btn = $("#btn-deep-research");
  const orig = btn.textContent;
  const topic = window.prompt(
    "What would you like Gemini Deep Research to investigate using your Pixel Watch metrics?",
    "Design a 4-week evidence-based protocol to improve my Deep Sleep %, HRV stability, and training recovery based on my baselines."
  );
  if (!topic) return;

  btn.disabled = true;
  btn.textContent = "Researching...";
  renderMarkdown($("#briefing-body"), "### Running Gemini Deep Research...\n\nAnalyzing your Pixel Watch derivatives (ACWR, HRV CV%, Sleep Debt, Circadian Drift) alongside peer-reviewed sleep & sports science. This can take 30–90 seconds.");

  try {
    let res = await api("/api/deep-research", {
      method: "POST",
      body: JSON.stringify({ topic }),
    });
    if (res.status === "completed" && res.output_text) {
      renderMarkdown($("#briefing-body"), res.output_text);
      showToast(`Deep Research complete (${res.agent}).`);
      return;
    }
    const id = res.id;
    for (let i = 0; i < 24; i++) {
      await new Promise((r) => setTimeout(r, 5000));
      res = await api(`/api/deep-research?id=${encodeURIComponent(id)}`);
      if (res.status === "completed") {
        renderMarkdown($("#briefing-body"), res.output_text || "Completed with no text output.");
        showToast("Gemini Deep Research report ready!");
        return;
      }
      if (res.status === "failed" || res.status === "cancelled") {
        throw new Error(`Deep Research ${res.status}`);
      }
    }
    showToast("Deep Research is still running in the background.", true);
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
  const selectedModel = $("#chat-model-select")?.value;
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
      body: JSON.stringify({ message, model: selectedModel }),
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

  // Briefings & Deep Research
  $("#btn-morning-briefing").addEventListener("click", () => triggerBriefing("morning"));
  $("#btn-evening-briefing").addEventListener("click", () => triggerBriefing("evening"));
  $("#btn-deep-research")?.addEventListener("click", () => triggerDeepResearch());

  // Heatmap metric switcher
  $("#heatmap-metric")?.addEventListener("change", () => {
    if (state.dashboard) renderHeatmap(state.dashboard.metrics);
  });

  $("#chat-model-select")?.addEventListener("change", (e) => {
    e.target.dataset.userPicked = "true";
  });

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
        showToast(`Health API returned: ${res.sync.warnings[0]}`, true);
      } else if (warnCount > 0) {
        showToast(`Synced ${res.sync.synced_days} Pixel Watch days (${warnCount} partial warnings).`);
      } else {
        showToast(`Synced ${res.sync.synced_days} Pixel Watch days!`);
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
