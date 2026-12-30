initCounterFlow();

async function initCounterFlow() {
  if (getToken("counter")) {
    afterLogin();
    return;
  }
  const notice = takeSessionNotice("counter");
  const endedCounter = Number(notice);
  if (endedCounter > 0) {
    renderCounterPinPad(endedCounter, true);
    return;
  }
  const state = await (await apiGet("/api/state")).json();
  renderCounterSelect(state.counter_count);
}

function renderCounterSelect(counterCount) {
  const app = document.getElementById("app");
  const buttons = Array.from(
    { length: counterCount },
    (_, i) => `<button data-counter="${i + 1}" class="btn-primary">Counter ${i + 1}</button>`
  ).join("");
  app.innerHTML = `
    <div class="page counter-select">
      <span class="eyebrow">Setup</span>
      <h1>Which counter are you?</h1>
      <div>${buttons}</div>
    </div>
  `;
  app.querySelectorAll("[data-counter]").forEach((btn) => {
    btn.addEventListener("click", () => renderCounterPinPad(Number(btn.dataset.counter)));
  });
}

function renderCounterPinPad(counterId, sessionEnded = false) {
  const app = document.getElementById("app");
  renderPinPad(app, "counter", afterLogin, {
    eyebrow: `Counter ${counterId}`,
    counter: counterId,
    sessionEnded,
    onBack: initCounterFlow,
  });
}

async function afterLogin() {
  const token = getToken("counter");
  const whoRes = await apiGetAuthed("/api/counter/whoami", "counter");
  if (!whoRes.ok) return;
  const { counter: counterId } = await whoRes.json();
  if (getToken("counter") !== token) return;
  if (sessionStorage.getItem(COUNTER_ID_KEY) !== String(counterId)) {
    clearToken("counter");
    initCounterFlow();
    return;
  }
  const state = await (await apiGet("/api/state")).json();
  if (getToken("counter") === token) {
    watchSession("counter");
    renderCounter(counterId, state, token);
  }
}

function renderCounter(counterId, state, token) {
  const app = document.getElementById("app");
  app.innerHTML = `
    <div class="page counter-page">
      <span class="eyebrow">Now Serving</span>
      <h1>Counter ${counterId}</h1>
      <div id="current-number" class="led-number led-number--idle">–</div>
      <div class="button-row">
        <button id="call-next-btn" class="btn-primary">Call Next</button>
        <button id="recall-btn">Call Previous</button>
        <button id="call-again-btn" disabled>Call again</button>
        <button id="done-btn" disabled>Done</button>
      </div>
      <p id="counter-message" role="status"></p>
      <button id="switch-counter-btn" class="link-btn">Switch counter</button>
      <p id="logout-message" class="error" role="alert"></p>
    </div>
  `;
  document.getElementById("switch-counter-btn").addEventListener("click", async () => {
    if (getToken("counter") !== token) return;
    if (await logout("counter")) {
      ws.close();
      location.reload();
    } else {
      document.getElementById("logout-message").textContent = "Could not log out. Try again.";
    }
  });
  const currentNumber = document.getElementById("current-number");
  const callBtn = document.getElementById("call-next-btn");
  const recallBtn = document.getElementById("recall-btn");
  const againBtn = document.getElementById("call-again-btn");
  const doneBtn = document.getElementById("done-btn");
  const message = document.getElementById("counter-message");
  let renderedDay = state.day;

  async function counterPost(path, body) {
    if (getToken("counter") !== token) {
      location.reload();
      return;
    }
    message.textContent = "";
    const response = await apiPost(path, "counter", body).catch(() => null);
    if (!response) {
      message.textContent = "Could not reach the queue. Try again.";
    } else if (response.ok || response.status === 404 || response.status === 409) {
      ws.refresh();
    }
    return response;
  }

  function showActive(ticket) {
    currentNumber.classList.remove("led-number--idle");
    currentNumber.textContent = `#${ticket.number}`;
    replayFlicker(currentNumber);
    callBtn.disabled = true;
    recallBtn.disabled = true;
    againBtn.disabled = false;
    doneBtn.disabled = false;
  }

  function showIdle() {
    currentNumber.classList.add("led-number--idle");
    currentNumber.textContent = "–";
    callBtn.disabled = false;
    recallBtn.disabled = false;
    againBtn.disabled = true;
    doneBtn.disabled = true;
  }

  callBtn.addEventListener("click", async () => {
    const res = await counterPost("/api/counter/call-next");
    if (!res) return;
    if (res.status === 409) {
      const body = await res.json().catch(() => null);
      message.textContent =
        body?.detail === "this counter already has an active ticket"
          ? "You already have an active ticket"
          : "No one waiting";
      return;
    }
  });

  recallBtn.addEventListener("click", async () => {
    const res = await counterPost("/api/counter/recall-previous");
    if (!res) return;
    if (res.status === 404) {
      message.textContent = "Nothing to recall";
      return;
    }
  });

  againBtn.addEventListener("click", async () => {
    const res = await counterPost("/api/counter/call-again");
    if (!res || res.status === 401) return;
    if (res.status === 404) {
      message.textContent = "You have no active ticket to call again";
    } else {
      message.textContent = res.ok ? "Called again" : "Could not call again. Try again.";
    }
  });

  doneBtn.addEventListener("click", async () => {
    const number = Number(currentNumber.textContent.slice(1));
    const day = renderedDay;
    const res = await counterPost("/api/counter/done", { number, day });
    if (!res) return;
    if (res.status === 409) {
      const body = await res.json().catch(() => null);
      message.textContent = body?.detail === "active ticket has changed"
        ? "That ticket is no longer yours to finish"
        : body?.detail || "Could not finish that ticket. Refresh and try again.";
      return;
    }
    if (res.status === 404) {
      message.textContent = "That ticket is no longer yours to finish";
    }
  });

  function syncFromState(latestState, newBaseline) {
    const dayChanged = latestState.day !== renderedDay;
    renderedDay = latestState.day;
    const active = latestState.tickets.find(
      (t) => t.status === "called" && t.counter === counterId
    );
    const shownNumber = currentNumber.classList.contains("led-number--idle")
      ? null
      : currentNumber.textContent;
    if (active) {
      if (newBaseline || dayChanged || shownNumber !== `#${active.number}`) {
        showActive(active);
      }
    } else {
      showIdle();
    }
  }

  const ws = connectWs(syncFromState, { pollInterval: 15000, initialState: state });
}

function replayFlicker(el) {
  el.style.animation = "none";
  void el.offsetWidth;
  el.style.animation = "";
}
