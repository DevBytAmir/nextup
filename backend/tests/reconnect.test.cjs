const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");

const script = readFileSync("backend/frontend/shared/ws.js", "utf8");

function connection(random) {
  const sockets = [];
  const timers = new Map();
  const context = vm.createContext({
    location: { protocol: "http:", host: "nextup.test" },
    Math: { random: () => random, min: Math.min, round: Math.round },
    setTimeout(callback, delay) { timers.set(callback, delay); return callback; },
    clearTimeout: (key) => timers.delete(key),
    clearInterval() {},
    WebSocket: class {
      constructor() { sockets.push(this); }
      handlers = {};
      addEventListener(name, callback) { this.handlers[name] = callback; }
      close() { this.handlers.close(); }
    },
  });
  vm.runInContext(script + "\nconst connection = connectWs(() => {});", context);
  return {
    closeSocket: () => sockets.at(-1).close(),
    snapshot() {
      sockets.at(-1).handlers.message({
        data: JSON.stringify({ lineage_id: "lineage", stream_id: "stream", revision: 1 }),
      });
    },
    fireTimer() {
      assert.equal(timers.size, 1);
      const [[callback, delay]] = timers;
      timers.delete(callback);
      callback();
      return delay;
    },
    stop: () => vm.runInContext("connection.close()", context),
    timers,
  };
}

test("reconnects back off to a limit and reset after receiving a snapshot", () => {
  const client = connection(0);
  for (const delay of [500, 1000, 2000, 4000, 8000, 15000, 15000]) {
    client.closeSocket();
    assert.equal(client.fireTimer(), delay);
  }
  client.snapshot();
  client.closeSocket();
  assert.equal(client.fireTimer(), 500);
});

test("different clients get jitter and closing the page cancels reconnect", () => {
  const client = connection(0.8);
  client.closeSocket();
  assert.equal(client.fireTimer(), 900);
  client.closeSocket();
  client.stop();
  assert.equal(client.timers.size, 0);
});
