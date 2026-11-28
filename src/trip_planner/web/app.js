"use strict";

const AGENTS = ["Concierge", "Scout", "Logistics", "Budget", "Itinerary"];
const AGENT_CLASS = {
  Concierge: "concierge",
  Scout: "scout",
  Logistics: "logistics",
  Budget: "budget",
  Itinerary: "itinerary",
};
const DAY_COLORS = ["#4f46e5", "#0d9488", "#c2410c", "#15803d", "#be185d", "#7c3aed", "#0891b2"];

const app = {
  sessionId: null,
  trip: null,
  streaming: false,
  bubbles: new Map(),
  handoffs: [],
  activeAgent: "Concierge",
  visited: new Set(["Concierge"]),
  controller: null,
  map: null,
  mapLayer: null,
  toastTimer: null,
};

const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(app.toastTimer);
  app.toastTimer = setTimeout(() => node.classList.remove("show"), 5200);
}

function setWorking(text) {
  const node = $("working");
  node.textContent = text || "";
  node.classList.toggle("busy", Boolean(text));
}

function agentBadge(agent) {
  const badge = el("span", `agent-badge ${AGENT_CLASS[agent] || "concierge"}`, agent);
  return badge;
}

function appendMessage(role, agent, text) {
  const wrapper = el("div", `message ${role}`);
  const meta = el("div", "message-meta");
  if (agent) meta.appendChild(agentBadge(agent));
  meta.appendChild(el("span", null, role === "user" ? "You" : "agent"));
  const bubble = el("div", "message-bubble", text);
  wrapper.appendChild(meta);
  wrapper.appendChild(bubble);
  $("messages").appendChild(wrapper);
  $("messages").scrollTop = $("messages").scrollHeight;
  return bubble;
}

function streamBubble() {
  let bubble = app.bubbles.get("Concierge");
  if (!bubble) {
    bubble = appendMessage("agent", "Concierge", "");
    app.bubbles.set("Concierge", bubble);
  }
  return bubble;
}

function finalizeBubble(text) {
  const bubble = app.bubbles.get("Concierge");
  if (bubble) {
    if (text) bubble.textContent = text;
    app.bubbles.delete("Concierge");
  } else if (text) {
    appendMessage("agent", "Concierge", text);
  }
}

function updateMeter(usage) {
  if (!usage) return;
  $("meter-tokens").textContent = `${usage.tokens_in + usage.tokens_out} tokens`;
  $("meter-cost").textContent = `$${Number(usage.estimated_usd || 0).toFixed(4)}`;
  $("meter-turns").textContent = `${usage.turns || 0} turns`;
}

function renderTimeline() {
  const timeline = $("timeline");
  timeline.textContent = "";
  for (const agent of AGENTS) {
    const node = el("div", "agent-node");
    node.dataset.agent = agent.toLowerCase();
    if (agent === app.activeAgent) node.classList.add("active");
    if (app.visited.has(agent)) node.classList.add("visited");
    node.appendChild(el("span", "dot"));
    node.appendChild(el("span", null, agent));
    timeline.appendChild(node);
  }
  $("active-agent").textContent = app.activeAgent;

  const chips = $("handoff-chips");
  chips.textContent = "";
  for (const handoff of app.handoffs) {
    const source = handoff.from_agent || handoff.from || "Concierge";
    const target = handoff.to_agent || handoff.to || "Concierge";
    const chip = el("span", "chip handoff", `${source} → ${target}`);
    chip.title = handoff.reason || "Handoff";
    chips.appendChild(chip);
  }
}

function renderComparison() {
  const node = $("comparison");
  node.textContent = "";
  const candidates = app.trip?.candidates || [];
  if (!candidates.length) {
    node.className = "panel-body empty";
    node.textContent = "No destination shortlist yet.";
    return;
  }
  node.className = "panel-body";
  const table = el("table");
  const head = el("tr");
  for (const label of ["Destination", "Weather", "Flight", "Tier", "Fit"]) {
    head.appendChild(el("th", null, label));
  }
  table.appendChild(head);
  const selected = app.trip?.destination?.id;
  const best = candidates.reduce((acc, item) => (item.fit_score > acc.fit_score ? item : acc), candidates[0]);
  for (const item of candidates) {
    const row = el("tr");
    if (item.destination_id === selected || (!selected && item.destination_id === best.destination_id)) {
      row.className = "recommended";
    }
    row.appendChild(el("td", null, `${item.name}, ${item.country}`));
    row.appendChild(el("td", null, `${item.weather_band} · ${item.avg_high_c}°C`));
    row.appendChild(el("td", null, `${Math.floor(item.flight_duration_min / 60)}h ${String(item.flight_duration_min % 60).padStart(2, "0")}m`));
    row.appendChild(el("td", null, String(item.cost_tier)));
    row.appendChild(el("td", "fit", item.fit_score.toFixed(2)));
    table.appendChild(row);
  }
  node.appendChild(table);
}

function optionCard(title, price, meta, options = {}) {
  const card = el("div", "option-card");
  if (options.selected) card.classList.add("selected");
  if (options.unavailable) card.classList.add("unavailable");
  const head = el("div", "title");
  head.appendChild(el("span", null, title));
  const priceNode = el("span", "price");
  priceNode.appendChild(el("span", null, price));
  priceNode.appendChild(el("span", "sim-badge", "sim"));
  head.appendChild(priceNode);
  card.appendChild(head);
  for (const line of meta) card.appendChild(el("div", "meta", line));
  if (options.status) {
    const badge = el("span", `status ${options.statusClass || "ok"}`, options.status);
    card.appendChild(badge);
  }
  return card;
}

function renderLogistics() {
  const node = $("logistics");
  node.textContent = "";
  const flight = app.trip?.flight;
  const hotel = app.trip?.hotel;
  if (!flight && !hotel) {
    node.className = "panel-body empty";
    node.textContent = "Flights and hotel will appear here.";
    return;
  }
  node.className = "panel-body";
  const grid = el("div", "option-grid");
  if (flight) {
    grid.appendChild(
      optionCard(
        `Flight · ${flight.fare_class}`,
        `$${Number(flight.price_usd).toLocaleString()}`,
        [
          `${Math.floor(flight.duration_min / 60)}h ${String(flight.duration_min % 60).padStart(2, "0")}m · ${flight.stops} stop(s)`,
          `${flight.origin} → ${flight.destination} · ${flight.travel_date}`,
        ],
        {
          selected: true,
          unavailable: !flight.available,
          status: flight.available ? "available" : "unavailable",
          statusClass: flight.available ? "ok" : "unavailable",
        }
      )
    );
  }
  if (hotel) {
    grid.appendChild(
      optionCard(
        hotel.name,
        `$${Number(hotel.nightly_price_usd).toLocaleString()}/night`,
        [
          `${"★".repeat(hotel.stars)}${"☆".repeat(Math.max(0, 5 - hotel.stars))} · rating ${hotel.rating}`,
          `${hotel.area} · ${hotel.rooms_left} room(s) left · total $${Number(hotel.total_price_usd).toLocaleString()}`,
        ],
        {
          selected: true,
          unavailable: !hotel.available,
          status: hotel.available ? "available" : "sold out",
          statusClass: hotel.available ? "ok" : "unavailable",
        }
      )
    );
  }
  node.appendChild(grid);
}

function renderBudget() {
  const node = $("budget");
  node.textContent = "";
  const budget = app.trip?.budget;
  if (!budget) {
    node.className = "panel-body empty";
    node.textContent = "Budget will appear after flights and hotel are chosen.";
    return;
  }
  node.className = "panel-body";
  const summary = el("div", "budget-summary");
  const left = el("div");
  left.appendChild(el("div", "budget-total", `$${Number(budget.total_usd).toLocaleString()}`));
  left.appendChild(el("div", "muted", `of $${Number(budget.budget_usd).toLocaleString()} budget · $${Number(budget.remaining_usd).toLocaleString()} remaining`));
  summary.appendChild(left);
  summary.appendChild(el("span", `status ${budget.status}`, budget.status));
  node.appendChild(summary);

  const parts = [
    ["Flights", budget.breakdown.flights_usd, "#4f46e5"],
    ["Hotels", budget.breakdown.hotels_usd, "#0d9488"],
    ["Activities", budget.breakdown.activities_usd, "#c2410c"],
    ["Food & transport", budget.breakdown.food_transport_usd, "#15803d"],
    ["Contingency", budget.breakdown.contingency_usd, "#be185d"],
  ];
  const total = Math.max(1, budget.total_usd);
  const bar = el("div", "stacked");
  for (const [, value, color] of parts) {
    const segment = el("span");
    segment.style.width = `${(value / total) * 100}%`;
    segment.style.background = color;
    segment.title = `$${Number(value).toLocaleString()}`;
    bar.appendChild(segment);
  }
  node.appendChild(bar);

  const legend = el("div", "legend");
  for (const [label, value, color] of parts) {
    const item = el("span");
    const swatch = el("i");
    swatch.style.background = color;
    item.appendChild(swatch);
    item.appendChild(document.createTextNode(`${label} $${Number(value).toLocaleString()}`));
    legend.appendChild(item);
  }
  node.appendChild(legend);

  if (budget.assumptions?.length) {
    const list = el("ul", "assumptions");
    for (const line of budget.assumptions) list.appendChild(el("li", null, line));
    node.appendChild(list);
  }
}

function renderItinerary() {
  const node = $("itinerary");
  node.textContent = "";
  const days = app.trip?.days || [];
  if (!days.length) {
    node.className = "panel-body empty";
    node.textContent = "The day-by-day plan will appear here.";
    return;
  }
  node.className = "panel-body";
  for (const day of days) {
    const card = el("div", "day-card");
    const head = el("h3");
    head.appendChild(el("span", null, `Day ${day.day_index}`));
    head.appendChild(el("span", "muted", day.date));
    card.appendChild(head);
    for (const stop of day.stops) {
      const row = el("div", "stop");
      row.appendChild(el("span", "time", `${stop.start_time}–${stop.end_time}`));
      row.appendChild(el("span", null, stop.name));
      const right = el("span");
      right.appendChild(el("span", "kind", stop.indoor ? "IN" : "OUT"));
      right.appendChild(document.createTextNode(` $${Number(stop.price_usd).toLocaleString()}`));
      row.appendChild(right);
      card.appendChild(row);
    }
    for (const note of day.notes || []) card.appendChild(el("div", "note", note));
    node.appendChild(card);
  }
}

function destroyMap() {
  if (app.map) {
    app.map.remove();
    app.map = null;
    app.mapLayer = null;
  }
}

function renderMap() {
  const node = $("map");
  const destination = app.trip?.destination;
  if (!destination) {
    destroyMap();
    node.textContent = "Map will appear once a destination is selected.";
    return;
  }
  if (!window.L) {
    node.textContent = "Leaflet failed to load. Check the network connection.";
    return;
  }
  if (!app.map) {
    node.textContent = "";
    app.map = L.map(node, { scrollWheelZoom: false }).setView([destination.lat, destination.lon], 11);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(app.map);
    app.mapLayer = L.layerGroup().addTo(app.map);
  }
  app.mapLayer.clearLayers();
  const bounds = [];
  const hotel = app.trip?.hotel;
  if (hotel) {
    const marker = L.circleMarker([hotel.lat, hotel.lon], {
      radius: 8,
      color: "#111827",
      weight: 2,
      fillColor: "#ffffff",
      fillOpacity: 1,
    }).bindPopup(`Hotel: ${hotel.name}`);
    marker.addTo(app.mapLayer);
    bounds.push([hotel.lat, hotel.lon]);
  }
  const days = app.trip?.days || [];
  days.forEach((day, index) => {
    const color = DAY_COLORS[index % DAY_COLORS.length];
    const points = [];
    for (const stop of day.stops) {
      if (stop.lat === null || stop.lon === null || stop.lat === undefined) continue;
      points.push([stop.lat, stop.lon]);
      L.circleMarker([stop.lat, stop.lon], {
        radius: 7,
        color: "#ffffff",
        weight: 2,
        fillColor: color,
        fillOpacity: 1,
      })
        .bindPopup(`Day ${day.day_index} · ${stop.start_time} · ${stop.name}`)
        .addTo(app.mapLayer);
      bounds.push([stop.lat, stop.lon]);
    }
    if (points.length > 1) {
      L.polyline(points, { color, weight: 2, opacity: 0.65, dashArray: "4 5" }).addTo(app.mapLayer);
    }
  });
  if (bounds.length) app.map.fitBounds(bounds, { padding: [24, 24] });
  setTimeout(() => app.map.invalidateSize(), 80);
}

function renderTrace() {
  const node = $("trace");
  node.textContent = "";
  const trace = app.trip?.trace || [];
  $("trace-count").textContent = trace.length ? `${trace.length} entries` : "";
  if (!trace.length) {
    node.textContent = "No tool calls yet.";
    node.className = "trace-list muted";
    return;
  }
  node.className = "trace-list";
  for (const entry of trace) {
    const kindClass = entry.kind === "tool_call"
      ? "call"
      : entry.error
        ? "error"
        : entry.kind === "handoff"
          ? "handoff"
          : entry.kind === "agent_note"
            ? "note"
            : "result";
    const row = el("div", `trace-row ${kindClass}`);
    const head = el("div", "trace-head");
    const label = entry.kind === "agent_note" ? "note" : entry.kind === "handoff" ? "handoff" : entry.tool || entry.kind;
    head.appendChild(el("strong", null, label));
    if (entry.agent) head.appendChild(el("span", "muted", entry.agent));
    if (entry.ms !== null && entry.ms !== undefined) head.appendChild(el("span", "ms", `${entry.ms} ms`));
    row.appendChild(head);
    const detail = entry.summary || (entry.args && Object.keys(entry.args).length ? JSON.stringify(entry.args) : "");
    if (detail) row.appendChild(el("div", "trace-summary", detail));
    if (entry.error) row.appendChild(el("div", "trace-summary", `error: ${entry.error}`));
    node.appendChild(row);
  }
}

function renderAll() {
  renderTimeline();
  renderComparison();
  renderLogistics();
  renderBudget();
  renderItinerary();
  renderMap();
  renderTrace();
  updateMeter(app.trip?.usage);
  const hasData = Boolean(app.trip?.destination || app.trip?.candidates?.length);
  $("examples").classList.toggle("hidden", hasData);
}

function handleEvent(payload) {
  switch (payload.type) {
    case "agent_active":
      app.activeAgent = payload.agent;
      app.visited.add(payload.agent);
      renderTimeline();
      setWorking(`${payload.agent} is working…`);
      break;
    case "message_delta": {
      const bubble = streamBubble();
      bubble.textContent += payload.text;
      $("messages").scrollTop = $("messages").scrollHeight;
      break;
    }
    case "message_done":
      finalizeBubble(payload.text);
      break;
    case "agent_note":
      setWorking(`${payload.agent}: ${payload.text}`);
      break;
    case "handoff": {
      const source = payload.from || payload.from_agent || "Concierge";
      app.visited.add(source);
      app.visited.add(payload.to);
      app.activeAgent = payload.to;
      app.handoffs.push({ from_agent: source, to: payload.to, reason: payload.reason });
      renderTimeline();
      setWorking(`${payload.to} took over from ${source}`);
      break;
    }
    case "tool_call":
      setWorking(`${payload.agent} is using ${payload.tool}…`);
      break;
    case "tool_result":
      if (payload.error) toast(`${payload.tool}: ${payload.error}`);
      setWorking(`${payload.agent} received ${payload.tool} results`);
      break;
    case "state_update":
      app.trip = payload.state;
      if (app.trip.handoff_log?.length) {
        app.handoffs = app.trip.handoff_log;
        for (const record of app.trip.handoff_log) {
          app.visited.add(record.from_agent);
          app.visited.add(record.to_agent);
        }
        app.activeAgent = app.trip.handoff_log[app.trip.handoff_log.length - 1].to_agent;
      }
      renderAll();
      break;
    case "awaiting_user":
      setWorking("");
      break;
    case "usage":
      updateMeter(payload);
      break;
    case "error":
      toast(payload.message || "Something went wrong.");
      setWorking("");
      break;
    case "done":
      setWorking("");
      if (payload.path?.length) {
        app.activeAgent = payload.path[payload.path.length - 1];
        for (const agent of payload.path) app.visited.add(agent);
        renderTimeline();
      }
      break;
    default:
      break;
  }
}

async function readStream(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let index;
    while ((index = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      const dataLines = block
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim());
      if (!dataLines.length) continue;
      try {
        handleEvent(JSON.parse(dataLines.join("\n")));
      } catch (error) {
        console.error("Bad SSE payload", error, dataLines.join("\n"));
      }
    }
  }
}

async function ensureSession() {
  if (!app.sessionId) {
    await startSession();
    return;
  }
  try {
    const response = await fetch(`/api/sessions/${app.sessionId}/state`);
    if (response.status === 404) await startSession();
  } catch (error) {
    console.error(error);
  }
}

async function sendMessage(text) {
  const message = text.trim();
  if (!message || app.streaming) return;
  await ensureSession();
  if (!app.sessionId) return;
  app.streaming = true;
  $("send-button").disabled = true;
  $("chat-input").disabled = true;
  $("examples").classList.add("hidden");
  appendMessage("user", null, message);
  $("chat-input").value = "";
  setWorking("Concierge is reading your message…");
  app.controller = new AbortController();
  try {
    const response = await fetch(`/api/sessions/${app.sessionId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: message }),
      signal: app.controller.signal,
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || `HTTP ${response.status}`);
    }
    await readStream(response);
  } catch (error) {
    if (error.name !== "AbortError") toast(error.message || "Could not reach the server.");
  } finally {
    app.streaming = false;
    app.controller = null;
    $("send-button").disabled = false;
    $("chat-input").disabled = false;
    $("chat-input").focus();
    setWorking("");
  }
}

async function loadState() {
  if (!app.sessionId) return;
  try {
    const response = await fetch(`/api/sessions/${app.sessionId}/state`);
    if (!response.ok) return;
    app.trip = await response.json();
    if (app.trip.handoff_log?.length) {
      app.handoffs = app.trip.handoff_log;
      for (const record of app.trip.handoff_log) {
        app.visited.add(record.from_agent);
        app.visited.add(record.to_agent);
      }
      app.activeAgent = app.trip.handoff_log[app.trip.handoff_log.length - 1].to_agent;
    }
    renderAll();
  } catch (error) {
    console.error(error);
  }
}

async function startSession() {
  try {
    const response = await fetch("/api/sessions", { method: "POST" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    app.sessionId = data.session_id;
    await loadState();
  } catch (error) {
    toast("Could not create a session. Is the server running?");
    setWorking("");
  }
}

async function resetSession() {
  if (!app.sessionId) return;
  if (app.controller) app.controller.abort();
  try {
    await fetch(`/api/sessions/${app.sessionId}/reset`, { method: "POST" });
  } catch (error) {
    console.error(error);
  }
  app.bubbles.clear();
  destroyMap();
  app.handoffs = [];
  app.visited = new Set(["Concierge"]);
  app.activeAgent = "Concierge";
  app.trip = null;
  $("messages").textContent = "";
  $("examples").classList.remove("hidden");
  setWorking("");
  await loadState();
  $("chat-input").focus();
}

function initTheme() {
  const saved = localStorage.getItem("trip-planner-theme");
  if (saved === "dark") document.documentElement.dataset.theme = "dark";
  $("theme-toggle").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme === "dark";
    if (dark) {
      delete document.documentElement.dataset.theme;
      localStorage.setItem("trip-planner-theme", "light");
    } else {
      document.documentElement.dataset.theme = "dark";
      localStorage.setItem("trip-planner-theme", "dark");
    }
    if (app.map) setTimeout(() => app.map.invalidateSize(), 60);
  });
}

function initTabs() {
  const tabs = document.querySelectorAll(".mobile-tabs .tab");
  const panes = { chat: $("pane-chat"), trip: $("pane-trip") };
  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      for (const other of tabs) other.classList.remove("active");
      tab.classList.add("active");
      const selected = tab.dataset.pane;
      for (const [key, pane] of Object.entries(panes)) {
        pane.classList.toggle("active", key === selected);
      }
      if (selected === "trip" && app.map) setTimeout(() => app.map.invalidateSize(), 60);
    });
  }
}

function init() {
  initTheme();
  initTabs();
  renderTimeline();
  renderAll();
  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage($("chat-input").value);
  });
  $("chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage($("chat-input").value);
    }
  });
  for (const button of document.querySelectorAll(".example")) {
    button.addEventListener("click", () => sendMessage(button.dataset.prompt || button.textContent));
  }
  $("reset-button").addEventListener("click", resetSession);
  startSession();
}

document.addEventListener("DOMContentLoaded", init);
