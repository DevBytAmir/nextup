const MAX_COUNTER_COUNT = 20;

requireAuth("admin", initAdminPage);

let currentCounterCount = 0;
let counterFormCount;
let queueConnection;

async function initAdminPage() {
  const app = document.getElementById("app");
  app.innerHTML = `
    <div class="page admin-page">
      <span class="eyebrow">Control Panel</span>
      <h1>Admin</h1>
      <button id="logout-btn" class="link-btn">Log out</button>
      <p id="logout-message" class="error" role="alert"></p>
      <p id="admin-load-message" role="status">Loading the queue...</p>
      <fieldset id="admin-controls" aria-label="Queue controls" disabled>
        <section id="ticket-table"></section>
        <p id="ticket-action-message" role="status"></p>
        <section class="settings-panel">
          <h2>New Day</h2>
          <button id="new-day-btn">Start a new day</button>
          <p id="new-day-message" role="status"></p>
        </section>
        <section class="settings-panel">
          <h2>Issue Numbers</h2>
          <label for="bulk-issue-count">How many numbers to issue at once</label>
          <input id="bulk-issue-count" type="number" min="1" max="200" value="1" />
          <button id="issue-bulk" class="btn-primary">Issue Numbers</button>
          <p id="issue-bulk-message" role="status"></p>
        </section>
        <section class="settings-panel">
          <h2>Counters</h2>
          <label for="counter-count-input">Number of counters</label>
          <input id="counter-count-input" type="number" min="1" max="${MAX_COUNTER_COUNT}" value="2" />
          <div id="counter-pin-inputs"></div>
          <button id="save-counters" class="btn-primary">Save Counters</button>
          <p id="settings-message" role="status"></p>
        </section>
        <section class="settings-panel">
          <h2>Sound</h2>
          <label id="sound-options-label">What plays on the TV screen when a number is called</label>
          <div class="radio-group" role="group" aria-labelledby="sound-options-label">
            <label><input type="radio" name="sound-mode" value="off" /> Off</label>
            <label><input type="radio" name="sound-mode" value="beep" /> Beep</label>
            <label><input type="radio" name="sound-mode" value="announce" /> Voice announce</label>
          </div>
          <button id="save-sound" class="btn-primary">Save Sound</button>
          <p id="sound-message" role="status"></p>
        </section>
      </fieldset>
    </div>
  `;

  document.getElementById("logout-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const status = document.getElementById("logout-message");
    button.disabled = true;
    status.textContent = "Logging out...";
    if (await logout("admin")) {
      location.reload();
    } else {
      button.disabled = false;
      status.textContent = "Could not log out. Try again.";
    }
  });

  const countInput = document.getElementById("counter-count-input");

  countInput.addEventListener("input", () => {
    document.getElementById("settings-message").textContent = "";
    renderPinInputs(Number(countInput.value));
  });

  document.getElementById("issue-bulk").addEventListener("click", issueBulk);

  document.getElementById("save-counters").addEventListener("click", saveCounters);

  document.getElementById("save-sound").addEventListener("click", saveSoundMode);

  document.getElementById("new-day-btn").addEventListener("click", newDay);

  const controls = document.getElementById("admin-controls");
  const status = document.getElementById("admin-load-message");
  let ready = false;
  queueConnection = connectWs((state, newBaseline) => {
    renderTickets(state, newBaseline);
    if (!ready) {
      ready = true;
      controls.disabled = false;
      status.textContent = "";
    }
  }, { pollInterval: 15000 });

  async function loadQueue() {
    if (ready) return;
    await queueConnection.refresh();
    if (!ready) {
      status.textContent = "Could not load the queue. Retrying...";
      setTimeout(loadQueue, 2000);
    }
  }

  loadQueue();
}

async function runAdminAction(message, pending, run) {
  const controls = document.getElementById("admin-controls");
  if (controls.disabled) return;
  controls.disabled = true;
  message.textContent = pending;
  try {
    message.textContent = await run();
  } catch {
    message.textContent = "Could not confirm the change. Refresh the queue and check before retrying.";
    await queueConnection.refresh();
  } finally {
    controls.disabled = false;
  }
}

async function newDay() {
  if (!window.confirm("Clear all tickets and start numbering again from 1?")) return;
  const message = document.getElementById("new-day-message");
  await runAdminAction(message, "Starting a new day...", async () => {
    const res = await apiPost("/api/admin/new-day", "admin");
    if (res.ok) return "Started a new day";
    return await actionError(res, "Could not start a new day.");
  });
}

const MAX_BULK_ISSUE = 200;

async function issueBulk() {
  const input = document.getElementById("bulk-issue-count");
  const message = document.getElementById("issue-bulk-message");
  const count = Number(input.value);
  if (!Number.isInteger(count) || count < 1 || count > MAX_BULK_ISSUE) {
    message.textContent = `Enter a number between 1 and ${MAX_BULK_ISSUE}`;
    return;
  }
  await runAdminAction(message, "Issuing numbers...", async () => {
    const res = await apiPost("/api/admin/issue-bulk", "admin", { count });
    if (!res.ok) return await actionError(res, "Could not issue numbers.");
    const { tickets } = await res.json();
    return `Issued #${tickets[0].number} to #${tickets[tickets.length - 1].number}`;
  });
}

async function actionError(res, fallback) {
  if (res.status >= 500) {
    await queueConnection.refresh();
    return "Could not confirm the change. Check the queue before retrying.";
  }
  const body = await res.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : fallback;
}

async function saveSoundMode() {
  const selected = document.querySelector('input[name="sound-mode"]:checked');
  const message = document.getElementById("sound-message");
  if (!selected) {
    message.textContent = "Pick a sound option";
    return;
  }
  await runAdminAction(message, "Saving sound settings...", async () => {
    const res = await apiPost("/api/admin/sound-mode", "admin", { sound_mode: selected.value });
    return res.ok ? "Saved" : await actionError(res, "Could not save sound settings.");
  });
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

function renderPinInputs(count) {
  const container = document.getElementById("counter-pin-inputs");
  const valid = Number.isInteger(count) && count >= 1 && count <= MAX_COUNTER_COUNT;
  container.style.display = valid ? "" : "none";
  document.getElementById("save-counters").disabled = !valid;
  if (!valid) {
    document.getElementById("settings-message").textContent =
      `Enter a whole number between 1 and ${MAX_COUNTER_COUNT}`;
    return;
  }
  const existing = Array.from(container.querySelectorAll("input")).map((el) => el.value);
  container.innerHTML = Array.from({ length: count }, (_, i) => {
    const placeholder =
      i < currentCounterCount ? `Counter ${i + 1}, unchanged` : `Counter ${i + 1} PIN`;
    return `<div>
      <label for="counter-pin-${i}">Counter ${i + 1} PIN</label>
      <input id="counter-pin-${i}" data-pin-index="${i}" placeholder="${placeholder}"
        value="${escapeHtml(existing[i] || "")}" inputmode="numeric" aria-describedby="settings-message" />
    </div>`;
  }).join("");
}

function renderCounterForm(state) {
  counterFormCount = state.counter_count;
  currentCounterCount = state.counter_count;
  document.getElementById("counter-count-input").value = currentCounterCount;
  document.getElementById("counter-pin-inputs").innerHTML = "";
  renderPinInputs(currentCounterCount);
}

async function saveCounters() {
  const pins = Array.from(document.querySelectorAll("[data-pin-index]")).map((el) =>
    el.value.trim()
  );
  const message = document.getElementById("settings-message");
  const missingNewPin = pins.some((p, i) => !p && i >= currentCounterCount);
  if (!pins.length || missingNewPin) {
    message.textContent = "New counters need a PIN";
    return;
  }
  if (pins.some((pin) => pin && !/^[0-9]{1,8}$/.test(pin))) {
    message.textContent = "Counter PINs must be 1 to 8 ASCII digits";
    return;
  }
  await runAdminAction(message, "Saving counters...", async () => {
    const res = await apiPost("/api/admin/counters", "admin", {
      counter_pins: pins,
      counter_count: counterFormCount,
    });
    const result = res.ok ? "Saved" : await actionError(res, "Could not save counters.");
    const stale = res.status === 409 && result === "The counters changed since the form was loaded";
    if (res.ok || stale) {
      const state = await queueConnection.refresh();
      if (!state) return `${result}. Could not reload counters. Try again.`;
      renderCounterForm(state);
      if (stale) return "Another admin changed the counters. Review them and save again.";
    }
    return result;
  });
}

function renderTickets(state, newBaseline) {
  if (newBaseline) {
    renderCounterForm(state);
    document.querySelectorAll('input[name="sound-mode"]').forEach((input) => {
      input.checked = input.value === state.sound_mode;
    });
  }
  const container = document.getElementById("ticket-table");
  const groups = { waiting: [], called: [], served: [], skipped: [] };
  for (const ticket of state.tickets) {
    groups[ticket.status].push(ticket);
  }
  groups.waiting.sort((a, b) => a.order - b.order);

  container.innerHTML = Object.entries(groups)
    .map(
      ([status, tickets]) => `
      <div class="ticket-group">
        <h2><span class="status-pill status-pill--${status}">${status}</span> · ${tickets.length}</h2>
        <ul>${tickets.map((t) => ticketRow(t, status)).join("")}</ul>
      </div>
    `
    )
    .join("");

  container.querySelectorAll("[data-action]").forEach((el) => {
    el.addEventListener("click", () =>
      handleAction(el.dataset.action, Number(el.dataset.number), el.dataset.direction, state.day)
    );
  });
}

function ticketRow(ticket, status) {
  const actions = [];
  if (status === "waiting") {
    actions.push(
      `<button data-action="reorder" data-number="${ticket.number}" data-direction="up"
        aria-label="Move ticket #${ticket.number} up">↑</button>`
    );
    actions.push(
      `<button data-action="reorder" data-number="${ticket.number}" data-direction="down"
        aria-label="Move ticket #${ticket.number} down">↓</button>`
    );
    actions.push(`<button data-action="skip" data-number="${ticket.number}">Skip</button>`);
  }
  if (status === "called") {
    actions.push(`<button data-action="skip" data-number="${ticket.number}">Skip</button>`);
    actions.push(`<button data-action="requeue" data-number="${ticket.number}">Requeue</button>`);
  }
  if (status === "served" || status === "skipped") {
    actions.push(`<button data-action="requeue" data-number="${ticket.number}">Requeue</button>`);
  }
  actions.push(`<button data-action="delete" data-number="${ticket.number}">Delete</button>`);
  return `<li><span class="ticket-number">#${ticket.number}</span> ${actions.join(" ")}</li>`;
}

const ACTION_PATHS = {
  skip: "/api/admin/skip",
  requeue: "/api/admin/requeue",
  delete: "/api/admin/delete",
  reorder: "/api/admin/reorder",
};

async function handleAction(action, number, direction, day) {
  const body = action === "reorder" ? { number, day, direction } : { number, day };
  const message = document.getElementById("ticket-action-message");
  await runAdminAction(message, `Updating ticket #${number}...`, async () => {
    const res = await apiPost(ACTION_PATHS[action], "admin", body);
    if (res.ok) return "";
    if (res.status === 409) await queueConnection.refresh();
    return await actionError(res, `Failed to ${action} ticket #${number}`);
  });
}
