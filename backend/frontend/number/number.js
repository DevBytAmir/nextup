requireAuth("number", initNumberPage);

function initNumberPage() {
  const app = document.getElementById("app");
  app.innerHTML = `
    <div class="page number-page">
      <span class="eyebrow">Now Issuing</span>
      <h1>Issue Number</h1>
      <button id="issue-btn" class="btn-primary">Take a Number</button>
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
    renderWaitInfo(state);
    waitInfo.hidden = false;
  }

  const ws = connectWs(syncFromState, { pollInterval: 15000 });

  document.getElementById("logout-btn").addEventListener("click", async () => {
    if (await logout("number")) {
      ws.close();
      location.reload();
    } else {
      document.getElementById("logout-message").textContent = "Could not log out. Try again.";
    }
  });

  document.getElementById("issue-btn").addEventListener("click", async () => {
    const res = await apiPost("/api/number/issue", "number");
    if (!res.ok) return;
    const ticket = await res.json();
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
  });
}
