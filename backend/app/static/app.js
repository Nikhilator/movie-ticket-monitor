const $ = (selector) => document.querySelector(selector);

function commaList(value) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function optionalNumber(value) {
  return value === "" ? null : Number(value);
}

function formPayload(form) {
  const data = new FormData(form);
  return {
    platform: data.get("platform"),
    source_url: data.get("source_url"),
    label: data.get("label"),
    start_date: data.get("start_date"),
    end_date: data.get("end_date"),
    theatres: commaList(data.get("theatres") || ""),
    screens: commaList(data.get("screens") || ""),
    time_start: data.get("time_start") || null,
    time_end: data.get("time_end") || null,
    exact_times: commaList(data.get("exact_times") || ""),
    rows: data.get("rows") || "",
    seat_min: optionalNumber(data.get("seat_min")),
    seat_max: optionalNumber(data.get("seat_max")),
    min_consecutive: Number(data.get("min_consecutive") || 1),
    enabled: true,
  };
}

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const body = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
  return body;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function renderWatch(watch) {
  const filters = [
    watch.theatres.length ? `Theatres: ${watch.theatres.join(", ")}` : "All theatres",
    watch.screens.length ? `Screens: ${watch.screens.join(", ")}` : "All screens",
    watch.rows ? `Rows: ${watch.rows}` : "All rows",
    `Consecutive: ${watch.min_consecutive}`,
  ];
  return `<article class="watch-card" data-watch-id="${watch.id}">
    <div class="watch-top">
      <div><div class="watch-title">${escapeHtml(watch.label || `${watch.platform} watch`)}</div>
      <div class="watch-url">${escapeHtml(watch.platform)} · ${escapeHtml(watch.source_url)}</div></div>
      <span class="status ${escapeHtml(watch.status)}">${escapeHtml(watch.status)}</span>
    </div>
    <div class="watch-meta">
      <div class="metric">Date range<strong>${escapeHtml(watch.start_date)} → ${escapeHtml(watch.end_date)}</strong></div>
      <div class="metric">Last successful check<strong>${escapeHtml(watch.last_success_at || "Not checked")}</strong></div>
      <div class="metric">Last detected change<strong>${escapeHtml(watch.last_detected_change || "None yet")}</strong></div>
      <div class="metric">Next scheduled check<strong>${escapeHtml(watch.next_check_at || "Pending")}</strong></div>
    </div>
    <div class="tags">${filters.map((filter) => `<span class="tag">${escapeHtml(filter)}</span>`).join(" ")}</div>
    ${watch.last_error ? `<p class="error-line">${escapeHtml(watch.last_error)}</p>` : ""}
    <div class="watch-actions">
      <button class="secondary check-now">Check now</button>
      <button class="secondary test-notification">Send test notification</button>
      <button class="danger delete-watch">Delete</button>
    </div>
    <div class="showtimes" hidden></div>
  </article>`;
}

async function loadShowtimes(card, id) {
  const container = card.querySelector(".showtimes");
  const rows = await api(`/api/watch-items/${id}/showtimes`);
  container.hidden = false;
  container.innerHTML = rows.length ? rows.map((show) => `<div class="showtime">
    <strong>${escapeHtml(show.movie_title)} · ${escapeHtml(show.theatre_name)} · ${escapeHtml(show.screen_name || "screen")}</strong>
    ${escapeHtml(show.show_date)} at ${escapeHtml(show.show_time)} — ${show.has_any ? "availability seen" : "sold out / unavailable"}
    <small>${show.verified ? "Verified seat map" : "Provider did not expose a verified seat map"}${show.checked_at_ist ? ` · checked ${escapeHtml(show.checked_at_ist)}` : ""}</small>
    ${Object.keys(show.rows || {}).length ? `<small>Rows: ${escapeHtml(Object.entries(show.rows).map(([row, seats]) => `${row} (${seats.join(", ")})`).join(" · "))}</small>` : ""}
  </div>`).join("") : `<p class="empty">No matching showtimes have been seen yet.</p>`;
}

async function loadWatchlist() {
  const watches = await api("/api/watch-items");
  const target = $("#watchlist");
  target.innerHTML = watches.length ? watches.map(renderWatch).join("") : `<div class="card events"><p class="empty">Nothing watched yet. Add a movie or theatre above.</p></div>`;
  for (const card of target.querySelectorAll("[data-watch-id]")) {
    const id = card.dataset.watchId;
    card.querySelector(".check-now").addEventListener("click", async () => {
      const button = card.querySelector(".check-now"); button.disabled = true; button.textContent = "Checking…";
      try { await api(`/api/watch-items/${id}/check`, { method: "POST" }); await refreshAll(); }
      catch (error) { alert(error.message); } finally { button.disabled = false; button.textContent = "Check now"; }
    });
    card.querySelector(".test-notification").addEventListener("click", async () => {
      try { const result = await api(`/api/watch-items/${id}/test-notification`, { method: "POST" }); alert(`ntfy delivered (HTTP ${result.response_code})`); }
      catch (error) { alert(error.message); }
    });
    card.querySelector(".delete-watch").addEventListener("click", async () => {
      if (!confirm("Delete this watch item and its stored state?")) return;
      try { await api(`/api/watch-items/${id}`, { method: "DELETE" }); await refreshAll(); }
      catch (error) { alert(error.message); }
    });
    card.querySelector(".watch-title").addEventListener("click", () => loadShowtimes(card, id));
  }
}

async function loadAlerts() {
  const alerts = await api("/api/alerts?limit=30");
  $("#alerts").innerHTML = alerts.length ? alerts.map((alert) => `<div class="event">
    <div class="event-time">${escapeHtml(alert.created_at_ist || alert.created_at)}</div>
    <div><strong>${escapeHtml(alert.event_type.replaceAll("_", " "))} · ${escapeHtml(alert.movie_title)}</strong>
      <div class="event-detail">${escapeHtml(alert.theatre_name)} · ${escapeHtml(alert.show_date)} ${escapeHtml(alert.show_time)} · ${escapeHtml((alert.payload.newly_opened_rows || []).join(", ") || "availability")}</div></div>
    <span class="tag">${escapeHtml(alert.delivery_status)}</span>
  </div>`).join("") : `<p class="empty">No availability changes have been alerted yet.</p>`;
}

async function refreshAll() {
  try {
    const health = await api("/api/health");
    $("#health").textContent = health.ntfy_configured ? "Service healthy · ntfy ready" : "Service healthy · ntfy not configured";
    await Promise.all([loadWatchlist(), loadAlerts()]);
  } catch (error) {
    $("#health").textContent = `Service error: ${error.message}`;
    $("#health").style.color = "var(--danger)";
  }
}

$("#watch-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = $("#form-message"); message.className = "message"; message.textContent = "Saving…";
  try {
    await api("/api/watch-items", { method: "POST", body: JSON.stringify(formPayload(event.target)) });
    message.textContent = "Saved. The background worker will check it on schedule.";
    event.target.reset(); event.target.min_consecutive.value = 1;
    await refreshAll();
  } catch (error) { message.className = "message error"; message.textContent = error.message; }
});
$("#refresh").addEventListener("click", refreshAll);
refreshAll();
