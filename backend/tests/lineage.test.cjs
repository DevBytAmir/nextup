const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");

const loadScript = (path) => readFileSync(`backend/frontend/${path}`, "utf8");

function display() {
  const elements = new Map();
  let onMessage;
  let finishFetch;
  const context = vm.createContext({
    calls: [],
    location: { protocol: "http:", host: "test" },
    setInterval() {},
    apiGet: () => new Promise((resolve) => { finishFetch = resolve; }),
    WebSocket: class {
      addEventListener(type, callback) {
        if (type === "message") onMessage = callback;
      }
    },
    document: {
      getElementById(id) {
        if (!elements.has(id)) elements.set(id, { style: {}, classList: { toggle() {} } });
        return elements.get(id);
      },
    },
  });
  vm.runInContext(loadScript("shared/ws.js"), context);
  vm.runInContext(loadScript("shared/wait-info.js"), context);
  vm.runInContext(loadScript("tv/tv.js").replace("initTvPage();", "") + `
    announce = (mode, message) => calls.push(message);
    const connection = connectWs(render);
  `, context);
  return {
    receive: (state) => onMessage({ data: JSON.stringify(state) }),
    refresh: () => vm.runInContext("connection.refresh()", context),
    finish: (state) => finishFetch({ ok: true, json: async () => state }),
    element: (id) => elements.get(id),
    calls: context.calls,
  };
}

function state(lineage, stream, revision, number, sequence) {
  return {
    lineage_id: lineage,
    stream_id: stream,
    revision,
    counter_count: 1,
    tickets: [{ number, status: "called", counter: 1 }],
    call_sequences: { 1: sequence },
    waiting_count: 0,
  };
}

test("the TV silently adopts a restored or fresh baseline, then announces new calls", async () => {
  const tv = display();
  tv.receive(state("lineage-a", "start-a", 20, 8, 15));
  tv.receive(state("lineage-a", "start-a", 21, 9, 16));
  assert.deepEqual(tv.calls, ["Number 9, please go to counter 1"]);

  const fallback = tv.refresh();
  tv.finish(state("lineage-a", "start-b", 3, 2, 4));
  await fallback;
  assert.equal(tv.element("counter-1-number").textContent, "#2");
  tv.receive(state("lineage-a", "start-a", 22, 10, 17));
  assert.equal(tv.element("counter-1-number").textContent, "#2");
  assert.equal(tv.calls.length, 1);

  tv.receive(state("lineage-b", "start-c", 1, 1, 1));
  assert.equal(tv.element("counter-1-number").textContent, "#1");
  assert.equal(tv.calls.length, 1);
  tv.receive(state("lineage-b", "start-c", 2, 1, 2));
  assert.deepEqual(tv.calls, ["Number 9, please go to counter 1", "Number 1, please go to counter 1"]);
});

test("an older in-flight poll cannot overwrite a newer WebSocket baseline", async () => {
  const tv = display();
  tv.receive(state("lineage-a", "start-a", 20, 8, 15));
  const fallback = tv.refresh();
  tv.receive(state("lineage-b", "start-b", 2, 1, 2));
  tv.finish(state("lineage-a", "start-a", 22, 9, 17));
  await fallback;

  assert.equal(tv.element("counter-1-number").textContent, "#1");
  assert.deepEqual(tv.calls, []);
});

test("the number page clears old tickets and ignores a delayed issue response after restore", async () => {
  const elements = new Map();
  let onMessage;
  let finishIssue;
  const pending = new Map();
  let current = { ...state("lineage-a", "start-a", 30, 9, 10), day: 2, next_number: 10 };
  const context = vm.createContext({
    requireAuth() {},
    sessionStorage: {
      getItem: (key) => pending.get(key) ?? null,
      setItem: (key, value) => pending.set(key, value),
      removeItem: (key) => pending.delete(key),
    },
    crypto: require("node:crypto").webcrypto,
    location: { protocol: "http:", host: "test" },
    setInterval() {},
    apiGet: async () => ({ ok: true, json: async () => current }),
    apiPost: () => new Promise((resolve) => { finishIssue = resolve; }),
    WebSocket: class {
      addEventListener(type, callback) {
        if (type === "message") onMessage = callback;
      }
    },
    document: {
      getElementById(id) {
        if (!elements.has(id)) {
          elements.set(id, { addEventListener(_type, callback) { this.click = callback; } });
        }
        return elements.get(id);
      },
    },
  });
  vm.runInContext(loadScript("shared/ws.js"), context);
  vm.runInContext(loadScript("shared/wait-info.js"), context);
  vm.runInContext(loadScript("number/number.js") + "\ninitNumberPage();", context);
  onMessage({ data: JSON.stringify(current) });

  const button = elements.get("issue-btn");
  const issued = button.click();
  finishIssue({ ok: true, json: async () => ({ number: 9, day: 2, stream_id: "start-a" }) });
  await issued;
  assert.match(elements.get("last-issued").innerHTML, /#9/);

  const late = button.click();
  current = { ...state("lineage-a", "start-b", 1, 1, 1), day: 0, next_number: 1 };
  onMessage({ data: JSON.stringify(current) });
  finishIssue({ ok: true, json: async () => ({ number: 10, day: 2, stream_id: "start-a" }) });
  await late;
  assert.equal(elements.get("last-issued").textContent, "");
  assert.equal(elements.get("wait-info").hidden, true);
});


test("a personal estimate uses queue order and ignores arrivals behind the ticket", () => {
  const context = vm.createContext({});
  vm.runInContext(loadScript("shared/wait-info.js"), context);
  const waiting = (number, order) => ({ number, order, status: "waiting" });
  const view = {
    typical_service_seconds: 60,
    staffed_counter_count: 2,
    tickets: [waiting(2, 3), waiting(3, 1), waiting(4, 5)],
  };
  const personal = (state) => vm.runInContext(`personalWaitSeconds(${JSON.stringify(state)}, 2)`, context);
  assert.equal(personal(view), 60);
  assert.equal(personal({ ...view, tickets: [...view.tickets, waiting(5, 6)] }), 60);
  assert.equal(personal({ ...view, staffed_counter_count: 1 }), 120);
  assert.equal(personal({ ...view, staffed_counter_count: 0 }), null);
  assert.equal(personal({ ...view, tickets: [waiting(3, 1)] }), null);
});
