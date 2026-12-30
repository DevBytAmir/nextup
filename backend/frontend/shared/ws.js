const INITIAL_RECONNECT_MS = 1000;
const MAX_RECONNECT_MS = 30000;

function connectWs(onMessage, { pollInterval, initialState, onRefreshError } = {}) {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const retiredStreams = new Set();
  let latestState;
  let latestIdentity;
  let ws;
  let reconnectTimer;
  let reconnectDelay = INITIAL_RECONNECT_MS;
  let closed = false;
  let update = 0;

  function accept(state) {
    const identity = `${state.lineage_id}:${state.stream_id}`;
    if (retiredStreams.has(identity)) return;
    const newBaseline = identity !== latestIdentity;
    if (latestState) {
      if (newBaseline) retiredStreams.add(latestIdentity);
      else if (state.revision < latestState.revision) return;
    }
    latestIdentity = identity;
    latestState = state;
    onMessage(state, newBaseline);
  }

  function connect() {
    const socket = ws = new WebSocket(`${proto}://${location.host}/ws`);
    socket.addEventListener("message", (event) => {
      if (closed || socket !== ws) return;
      update++;
      accept(JSON.parse(event.data));
      reconnectDelay = INITIAL_RECONNECT_MS;
    });
    socket.addEventListener("close", () => {
      if (closed || socket !== ws) return;
      const delay = Math.round(reconnectDelay * (0.5 + 0.5 * Math.random()));
      reconnectTimer = setTimeout(connect, delay);
      reconnectDelay = Math.min(MAX_RECONNECT_MS, reconnectDelay * 2);
    });
  }

  async function refresh() {
    if (closed) return null;
    const requestUpdate = ++update;
    const state = await apiGet("/api/state")
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null);
    if (closed) return null;
    if (requestUpdate === update) {
      if (state) accept(state);
      else onRefreshError?.();
    }
    return state ? latestState : null;
  }

  if (initialState) accept(initialState);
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
