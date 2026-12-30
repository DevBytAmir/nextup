function connectWs(onMessage, { pollInterval } = {}) {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  let ws;
  let reconnectTimer;
  let closed = false;
  let revision = 0;

  function connect() {
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.addEventListener("message", (event) => {
      if (closed) return;
      revision++;
      onMessage(JSON.parse(event.data));
    });
    ws.addEventListener("close", () => {
      if (!closed) reconnectTimer = setTimeout(connect, 1000);
    });
  }

  async function refresh() {
    if (closed) return;
    const requestRevision = ++revision;
    const state = await apiGet("/api/state")
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null);
    if (state && !closed && requestRevision === revision) onMessage(state);
  }

  connect();
  const pollTimer = pollInterval ? setInterval(() => {
    if (!document.hidden) refresh();
  }, pollInterval) : undefined;
  return {
    refresh,
    close() {
      closed = true;
      clearTimeout(reconnectTimer);
      clearInterval(pollTimer);
      ws.close();
    },
  };
}
