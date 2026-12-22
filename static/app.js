const state = {
  executionMode: "pre_exec",
  transactions: [],
  selectedId: null,
  ws: null,
};

const SIGNAL_LABELS = [
  ["transaction_pattern", "Tx Pattern"],
  ["device_risk", "Device Info"],
  ["velocity_risk", "Velocity"],
  ["beneficiary_risk", "Beneficiary/Graph"],
  ["location_context_risk", "Location/Context"],
  ["historical_behavior_risk", "History Drift"],
];

function fmtINR(val) {
  return "₹" + Number(val || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
}

function decisionClass(decision) {
  return `badge badge-${decision}`;
}

async function fetchInitial() {
  const [scenarios, txns, metrics, graph] = await Promise.all([
    fetch("api/v1/scenarios").then((r) => r.json()),
    fetch("api/v1/transactions?limit=30").then((r) => r.json()),
    fetch("api/v1/metrics").then((r) => r.json()),
    fetch("api/v1/graph?limit=30").then((r) => r.json()),
  ]);

  renderScenarios(scenarios);
  state.transactions = txns;
  renderStream();
  if (txns.length > 0 && !state.selectedId) {
    selectTransaction(txns[0].transaction_id);
  }
  renderMetrics(metrics);
  renderGraph(graph);
}

function renderScenarios(scenarios) {
  const el = document.getElementById("scenario-list");
  el.innerHTML = scenarios
    .map(
      (s) => `
      <button type="button" class="scenario-btn" data-scenario="${s.id}">
        <span>${s.label}</span>
        <span class="tier-dot tier-${s.tier}">${s.tier}</span>
      </button>
    `
    )
    .join("");

  el.querySelectorAll(".scenario-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.scenario;
      btn.disabled = true;
      try {
        const res = await fetch(
          `api/v1/simulate/${id}?execution_mode=${state.executionMode}`,
          { method: "POST" }
        ).then((r) => r.json());
        if (res.assessments && res.assessments.length > 0) {
          const last = res.assessments[res.assessments.length - 1];
          upsertTransactions(res.assessments);
          selectTransaction(last.transaction_id);
        }
        refreshTelemetryAndGraph();
      } finally {
        btn.disabled = false;
      }
    });
  });
}

function upsertTransactions(items) {
  for (const item of items) {
    const idx = state.transactions.findIndex(
      (t) => t.transaction_id === item.transaction_id
    );
    if (idx >= 0) {
      state.transactions[idx] = item;
    } else {
      state.transactions.unshift(item);
    }
  }
  state.transactions = state.transactions.slice(0, 50);
  renderStream();
}

function renderStream() {
  const el = document.getElementById("tx-stream");
  document.getElementById("stream-count").textContent = `${state.transactions.length} events`;

  el.innerHTML = state.transactions
    .map((tx) => {
      const selected = tx.transaction_id === state.selectedId ? "selected" : "";
      const bars = SIGNAL_LABELS.map(([key]) => {
        const pct = Math.round((tx.signals[key] || 0) * 100);
        const color = pct >= 65 ? "var(--danger)" : pct >= 35 ? "var(--warn)" : "var(--text)";
        return `<div class="mini-bar-track"><div class="mini-bar-fill" style="width:${pct}%;background:${color}"></div></div>`;
      }).join("");

      return `
        <div class="tx-card ${selected}" role="listitem" data-id="${tx.transaction_id}">
          <div class="tx-top">
            <span class="tx-route">${tx.sender_vpa} → ${tx.beneficiary_vpa}</span>
            <span class="${decisionClass(tx.decision)}">${tx.decision}</span>
          </div>
          <div class="tx-meta">
            <span class="mono">${fmtINR(tx.amount)} · ${tx.execution_mode.toUpperCase()} · ${tx.metadata?.city || "IN"}</span>
            <span class="mono">SCORE <strong>${tx.risk_score.toFixed(1)}</strong> · ${tx.latency_ms}ms</span>
          </div>
          <div class="mini-bars">${bars}</div>
        </div>
      `;
    })
    .join("");

  el.querySelectorAll(".tx-card").forEach((card) => {
    card.addEventListener("click", () => selectTransaction(card.dataset.id));
  });
}

function selectTransaction(txId) {
  state.selectedId = txId;
  renderStream();
  const tx = state.transactions.find((t) => t.transaction_id === txId);
  if (!tx) return;

  document.getElementById("inspector-empty").classList.add("hidden");
  document.getElementById("inspector-body").classList.remove("hidden");

  document.getElementById("insp-id").textContent = tx.transaction_id;
  document.getElementById("insp-route").textContent = `${tx.sender_vpa} → ${tx.beneficiary_vpa} (${tx.tx_type})`;
  document.getElementById("insp-amount").textContent = fmtINR(tx.amount);
  document.getElementById("insp-score").textContent = tx.risk_score.toFixed(1);

  const badge = document.getElementById("insp-decision");
  badge.textContent = tx.decision;
  badge.className = decisionClass(tx.decision);

  document.getElementById("insp-ml").textContent = `${Math.round(tx.ml_probability * 100)}%`;
  document.getElementById("insp-anom").textContent = `${Math.round(tx.anomaly_score * 100)}%`;
  document.getElementById("insp-graph").textContent = `${Math.round(tx.graph_risk_score * 100)}%`;
  document.getElementById("insp-geo").textContent = `${tx.geo_velocity_kmh} km/h`;
  document.getElementById("insp-status").textContent = tx.intervention_status;

  const barsEl = document.getElementById("signal-bars");
  barsEl.innerHTML = SIGNAL_LABELS.map(([key, label]) => {
    const pct = Math.round((tx.signals[key] || 0) * 100);
    const fill = pct >= 65 ? "var(--danger)" : pct >= 35 ? "var(--warn)" : "var(--text)";
    return `
      <div class="sig-row">
        <span>${label}</span>
        <div class="sig-track"><div class="sig-fill" style="width:${pct}%;background:${fill}"></div></div>
        <span class="mono">${pct}%</span>
      </div>
    `;
  }).join("");

  const tagsEl = document.getElementById("reason-tags");
  tagsEl.innerHTML =
    tx.reason_codes.length > 0
      ? tx.reason_codes.map((r) => `<span class="reason-tag">${r}</span>`).join("")
      : `<span class="reason-tag">NO_ANOMALY_FLAGS</span>`;

  const attrEl = document.getElementById("attr-list");
  attrEl.innerHTML =
    tx.attributions.length > 0
      ? tx.attributions.map((a) => `<li><strong>${a.feature}</strong>: ${a.detail}</li>`).join("")
      : `<li>Transaction aligns with historical user baseline.</li>`;
}

function renderMetrics(m) {
  document.getElementById("m-total").textContent = m.total_evaluated ?? 0;
  document.getElementById("m-blocked").textContent = m.blocked_count ?? 0;
  document.getElementById("m-prevented").textContent = fmtINR(m.prevented_inr ?? 0);
  document.getElementById("m-latency").textContent = `${(m.avg_latency_ms ?? 0).toFixed(2)} ms`;
  document.getElementById("m-auc").textContent = (m.model?.roc_auc ?? 0).toFixed(3);
}

function renderGraph(graph) {
  const svg = document.getElementById("mule-graph");
  const nodes = graph.nodes || [];
  const edges = graph.edges || [];
  document.getElementById("graph-meta").textContent = `${nodes.length} nodes · ${edges.length} edges`;

  if (nodes.length === 0) {
    svg.innerHTML = `<text x="230" y="110" text-anchor="middle" fill="#a1a1aa" font-size="11">No graph edges yet</text>`;
    return;
  }

  const width = 460;
  const height = 220;
  const cx = width / 2;
  const cy = height / 2;

  const pos = {};
  nodes.forEach((n, idx) => {
    const angle = (2 * Math.PI * idx) / nodes.length;
    const rx = n.role === "mule_hub" ? 30 : 175;
    const ry = n.role === "mule_hub" ? 20 : 82;
    pos[n.id] = {
      x: cx + rx * Math.cos(angle),
      y: cy + ry * Math.sin(angle),
      node: n,
    };
  });

  const edgeSvg = edges
    .slice(-25)
    .map((e) => {
      const s = pos[e.source];
      const t = pos[e.target];
      if (!s || !t) return "";
      const stroke = e.risk_score >= 70 ? "#ef4444" : e.risk_score >= 38 ? "#f59e0b" : "#3f3f46";
      return `<line x1="${s.x.toFixed(1)}" y1="${s.y.toFixed(1)}" x2="${t.x.toFixed(1)}" y2="${t.y.toFixed(1)}" stroke="${stroke}" stroke-width="1.2" opacity="0.7" />`;
    })
    .join("");

  const nodeSvg = Object.values(pos)
    .map(({ x, y, node }) => {
      const fill =
        node.role === "mule_hub" || node.max_risk >= 75
          ? "#ef4444"
          : node.max_risk >= 38
          ? "#f59e0b"
          : "#fafafa";
      const r = node.role === "mule_hub" ? 7 : 4.5;
      const shortLabel = node.id.split("@")[0].slice(0, 11);
      return `
        <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="${fill}" />
        <text x="${x.toFixed(1)}" y="${(y - 8).toFixed(1)}" text-anchor="middle" fill="#a1a1aa" font-size="9" font-family="monospace">${shortLabel}</text>
      `;
    })
    .join("");

  svg.innerHTML = edgeSvg + nodeSvg;
}

async function refreshTelemetryAndGraph() {
  const [metrics, graph] = await Promise.all([
    fetch("api/v1/metrics").then((r) => r.json()),
    fetch("api/v1/graph?limit=30").then((r) => r.json()),
  ]);
  renderMetrics(metrics);
  renderGraph(graph);
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const basePath = location.pathname.replace(/\/$/, "");
  const ws = new WebSocket(`${proto}://${location.host}${basePath}/ws/stream`);
  const statusEl = document.getElementById("ws-status");

  ws.onopen = () => {
    statusEl.textContent = "● LIVE";
    statusEl.className = "value status-live";
  };

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === "snapshot" && Array.isArray(msg.data)) {
      upsertTransactions(msg.data);
    } else if (msg.type === "assessment" || msg.type === "intervention") {
      upsertTransactions([msg.data]);
      if (state.selectedId === msg.data.transaction_id) {
        selectTransaction(msg.data.transaction_id);
      }
      refreshTelemetryAndGraph();
    }
  };

  ws.onclose = () => {
    statusEl.textContent = "● RECONNECTING";
    statusEl.className = "value status-off";
    setTimeout(connectWebSocket, 2500);
  };
}

document.querySelectorAll(".mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.executionMode = btn.dataset.mode;
  });
});

document.getElementById("custom-tx-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const [city, lat, lon] = document.getElementById("f-city").value.split("|");
  const payload = {
    sender_vpa: document.getElementById("f-sender").value.trim(),
    beneficiary_vpa: document.getElementById("f-beneficiary").value.trim(),
    amount: parseFloat(document.getElementById("f-amount").value),
    tx_type: document.getElementById("f-type").value,
    execution_mode: state.executionMode,
    device: {
      device_id: document.getElementById("f-device").value.trim(),
      is_rooted: document.getElementById("f-rooted").checked,
      sim_changed_hours_ago: document.getElementById("f-simswap").checked ? 2.0 : null,
      screen_share_active: document.getElementById("f-screenshare").checked,
    },
    location: {
      lat: parseFloat(lat),
      lon: parseFloat(lon),
      city,
      is_vpn_or_proxy: document.getElementById("f-vpn").checked,
    },
  };

  const res = await fetch("api/v1/transactions/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then((r) => r.json());

  upsertTransactions([res]);
  selectTransaction(res.transaction_id);
  refreshTelemetryAndGraph();
});

document.querySelectorAll(".btn-action").forEach((btn) => {
  btn.addEventListener("click", async () => {
    if (!state.selectedId) return;
    const action = btn.dataset.action;
    const res = await fetch(`api/v1/transactions/${state.selectedId}/intervene`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, notes: "Dashboard operator action" }),
    }).then((r) => r.json());
    upsertTransactions([res]);
    selectTransaction(res.transaction_id);
    refreshTelemetryAndGraph();
  });
});

fetchInitial().then(connectWebSocket);
