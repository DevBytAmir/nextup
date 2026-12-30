const ISSUE_REQUEST_KEY = "nextup_pending_issue";

requireAuth("number", initNumberPage);

function initNumberPage() {
  const app = document.getElementById("app");
  app.innerHTML = `
    <div class="page number-page">
      <span class="eyebrow">Now Issuing</span>
      <h1>Issue Number</h1>
      <button id="issue-btn" class="btn-primary">Take a Number</button>
      <p id="issue-message" role="status"></p>
      <div id="last-issued" role="status"></div>
      <div id="wait-info" hidden>
        <div id="waiting-count">Waiting <span id="waiting-value" class="led-number"></span></div>
        <p id="estimated-wait" hidden></p>
      </div>
      <ul id="recent-list"></ul>
      <button id="logout-btn" class="link-btn">Log out</button>
      <p id="logout-message" class="error" role="alert"></p>
    </div>
  `;
  const button = document.getElementById("issue-btn");
  const message = document.getElementById("issue-message");
  const recentList = document.getElementById("recent-list");
  const lastIssued = document.getElementById("last-issued");
  const waitInfo = document.getElementById("wait-info");
  const issued = [];
  let latestState;
  let day = -1;
  let issuedStream;

  function syncDay(nextDay, streamId) {
    if (streamId === issuedStream && nextDay <= day) return;
    issuedStream = streamId;
    day = nextDay;
    issued.length = 0;
    lastIssued.textContent = "";
    recentList.textContent = "";
    waitInfo.hidden = true;
  }

  function syncFromState(state) {
    if (state.stream_id === issuedStream && state.day < day) return;
    syncDay(state.day, state.stream_id);
    latestState = state;
    if (!issued.length) return;
    renderWaitInfo(state, issued[0]);
    waitInfo.hidden = false;
  }

  const ws = connectWs(syncFromState, { pollInterval: 15000 });

  document.getElementById("logout-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const status = document.getElementById("logout-message");
    button.disabled = true;
    status.textContent = "Logging out...";
    if (await logout("number")) {
      ws.close();
      location.reload();
    } else {
      button.disabled = false;
      status.textContent = "Could not log out. Try again.";
    }
  });

  if (sessionStorage.getItem(ISSUE_REQUEST_KEY)) button.textContent = "Retry taking a number";

  button.addEventListener("click", async () => {
    if (button.disabled) return;
    button.disabled = true;
    message.textContent = "Issuing a number...";
    try {
      let attempt = JSON.parse(sessionStorage.getItem(ISSUE_REQUEST_KEY));
      if (!attempt) {
        const state = latestState || await ws.refresh();
        if (!state) {
          message.textContent = "Could not load the queue. Try again.";
          return;
        }
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        const requestId = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
        attempt = { request_id: requestId, day: state.day, stream_id: state.stream_id };
        sessionStorage.setItem(ISSUE_REQUEST_KEY, JSON.stringify(attempt));
      }

      const res = await apiPost("/api/number/issue", "number", attempt);
      if (res.status === 401) return;
      if (res.status === 409) {
        const body = await res.json().catch(() => null);
        sessionStorage.removeItem(ISSUE_REQUEST_KEY);
        await ws.refresh();
        message.textContent = body?.detail || "The queue changed. Check it before trying again.";
        return;
      }
      if (!res.ok) throw new Error("Issue request failed");
      const ticket = await res.json();
      sessionStorage.removeItem(ISSUE_REQUEST_KEY);
      message.textContent = "";
      if (latestState && ticket.stream_id !== latestState.stream_id) {
        await ws.refresh();
        if (ticket.stream_id !== latestState.stream_id) return;
      }
      if (ticket.stream_id === issuedStream && ticket.day < day) return;
      syncDay(ticket.day, ticket.stream_id);
      issued.unshift(ticket.number);
      issued.length = Math.min(issued.length, 5);
      lastIssued.innerHTML = `Last issued <span class="led-number">#${ticket.number}</span>`;
      recentList.innerHTML = issued.map((n) => `<li>#${n}</li>`).join("");
      if (latestState?.stream_id === issuedStream && latestState.day === day
        && latestState.next_number > ticket.number) {
        syncFromState(latestState);
      } else {
        await ws.refresh();
      }
    } catch {
      message.textContent = "Could not confirm your number. Retry to finish the same request.";
    } finally {
      button.disabled = false;
      button.textContent = sessionStorage.getItem(ISSUE_REQUEST_KEY)
        ? "Retry taking a number"
        : "Take a Number";
    }
  });
}
