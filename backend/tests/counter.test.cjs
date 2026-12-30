const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");

const wsScript = readFileSync("backend/frontend/shared/ws.js", "utf8");
const script = readFileSync("backend/frontend/counter/counter.js", "utf8")
  .replace("initCounterFlow();", "");

function snapshot(revision, number) {
  const tickets = number ? [{ number, counter: 1, status: "called" }] : [];
  return { revision, day: 0, tickets, lineage_id: "lineage", stream_id: "stream" };
}

function counter(initial) {
  const elements = new Map();
  let render;
  let action;
  let refreshes = 0;
  const context = vm.createContext({
    initial,
    getToken: () => "session",
    apiPost: () => new Promise((resolve) => { action = resolve; }),
    location: { protocol: "http:", host: "test" },
    setInterval() {},
    apiGet: async () => {
      refreshes++;
      return { ok: false };
    },
    WebSocket: class {
      addEventListener(type, callback) {
        if (type === "message") {
          render = (state) => callback({ data: JSON.stringify(state) });
        }
      }
    },
    document: {
      getElementById(id) {
        if (!elements.has(id)) {
          const classes = new Set();
          elements.set(id, {
            classList: {
              add: (name) => classes.add(name),
              remove: (name) => classes.delete(name),
              contains: (name) => classes.has(name),
            },
            style: {},
            addEventListener(_type, handler) { this.click = handler; },
          });
        }
        return elements.get(id);
      },
    },
  });
  vm.runInContext(wsScript + "\n" + script + '\nrenderCounter(1, initial, "session");', context);
  return {
    render,
    element: (id) => elements.get(id),
    respond: (status) => action({
      status,
      ok: status < 400,
      json() { assert.fail("A successful action must not read a ticket from the response"); },
    }),
    refreshes: () => refreshes,
  };
}

test("a later snapshot wins over a delayed Call Next response", async () => {
  const page = counter(snapshot(1));
  const pending = page.element("call-next-btn").click();
  page.render(snapshot(3));
  page.respond(200);
  await pending;
  page.render(snapshot(2, 1));

  assert.equal(page.element("current-number").textContent, "–");
  assert.equal(page.element("done-btn").disabled, true);
  assert.equal(page.refreshes(), 1);
});

test("a delayed Done response does not clear a newer call", async () => {
  const page = counter(snapshot(1, 1));
  const pending = page.element("done-btn").click();
  page.render(snapshot(3, 2));
  page.respond(200);
  await pending;

  assert.equal(page.element("current-number").textContent, "#2");
  assert.equal(page.element("done-btn").disabled, false);
});

test("an action requests a snapshot and waits for it to display a ticket", async () => {
  const page = counter(snapshot(1));
  const pending = page.element("call-next-btn").click();
  page.respond(200);
  await pending;
  assert.equal(page.refreshes(), 1);
  assert.equal(page.element("current-number").textContent, "–");

  page.render(snapshot(2, 1));
  assert.equal(page.element("current-number").textContent, "#1");
});
