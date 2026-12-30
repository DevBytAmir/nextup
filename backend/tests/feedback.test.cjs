const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness(overrides) {
  const nodes = new Map();
  function element(id) {
    if (!nodes.has(id)) nodes.set(id, {
      disabled: false,
      style: {},
      focus() {},
      addEventListener(type, handler) { this[type] = handler; },
      querySelector: (selector) => element(selector.slice(1)),
      querySelectorAll: () => [],
    });
    return nodes.get(id);
  }
  const context = vm.createContext({
    document: { getElementById: element, querySelectorAll: () => [] },
    ...overrides,
  });
  return {
    element,
    run(path, extra = "") {
      return vm.runInContext(readFileSync(`backend/frontend/${path}`, "utf8") + "\n" + extra, context);
    },
  };
}

test("login exposes pending and failure states and ignores a duplicate submit", async () => {
  const waiting = deferred();
  let calls = 0;
  const page = harness({
    login: () => { calls++; return waiting.promise; },
    ready: () => assert.fail("failed login should not open the staff page"),
  });

  page.run("shared/pin-pad.js", 'renderPinPad(document.getElementById("app"), "admin", ready);');
  page.element("pin-input").value = "1234";
  const submit = page.element("pin-submit").click();
  assert.equal(page.element("pin-submit").disabled, true);
  assert.equal(page.element("pin-pending").textContent, "Signing in...");
  await page.element("pin-submit").click();
  assert.equal(calls, 1);

  waiting.reject(new Error("connection lost"));
  await submit;
  assert.equal(page.element("pin-submit").disabled, false);
  assert.equal(page.element("pin-error").textContent, "Could not log in. Try again.");
});

test("a lost number response keeps the request ID for a retry after a page reload", async () => {
  const storage = new Map();
  const requests = [];
  const state = { day: 1, stream_id: "stream", next_number: 2 };
  const firstResponse = deferred();
  function createPage() {
    const page = harness({
      requireAuth() {},
      crypto: webcrypto,
      sessionStorage: {
        getItem: (key) => storage.get(key) ?? null,
        setItem: (key, value) => storage.set(key, value),
        removeItem: (key) => storage.delete(key),
      },
      connectWs(onMessage) {
        onMessage(state);
        return { refresh: async () => state };
      },
      renderWaitInfo() {},
      apiPost(_path, _page, request) {
        requests.push({ ...request });
        if (requests.length === 1) return firstResponse.promise;
        return Promise.resolve({ ok: true, json: async () => ({ ...state, number: 1 }) });
      },
    });
    page.run("number/number.js", "initNumberPage();");
    return page;
  }

  const first = createPage();
  const pending = first.element("issue-btn").click();
  assert.equal(first.element("issue-btn").disabled, true);
  assert.equal(first.element("issue-message").textContent, "Issuing a number...");
  firstResponse.reject(new Error("response lost"));
  await pending;
  assert.match(first.element("issue-message").textContent, /Retry/);

  const retry = createPage();
  assert.equal(retry.element("issue-btn").textContent, "Retry taking a number");
  await retry.element("issue-btn").click();
  assert.deepEqual(requests[0], requests[1]);
  assert.match(requests[0].request_id, /^[a-f0-9]{32}$/);
  assert.match(retry.element("last-issued").innerHTML, /#1/);
  assert.equal(storage.size, 0);
});

test("admin retries the first state load and reports a failed mutation", async () => {
  const state = { tickets: [], counter_count: 2, sound_mode: "off" };
  const waiting = deferred();
  let retry;
  let loads = 0;
  const page = harness({
    requireAuth() {},
    setTimeout: (callback) => { retry = callback; },
    connectWs(onMessage) {
      return {
        async refresh() {
          loads++;
          if (loads === 1) return null;
          onMessage(state, loads === 2);
          return state;
        },
      };
    },
    apiPost: () => waiting.promise,
  });
  await page.run("admin/admin.js", "initAdminPage();");
  await new Promise(setImmediate);
  assert.match(page.element("admin-load-message").textContent, /Retrying/);
  await retry();
  assert.equal(page.element("admin-load-message").textContent, "");
  assert.equal(page.element("admin-controls").disabled, false);

  page.element("bulk-issue-count").value = "4";
  const action = page.element("issue-bulk").click();
  assert.equal(page.element("admin-controls").disabled, true);
  assert.equal(page.element("issue-bulk-message").textContent, "Issuing numbers...");
  waiting.reject(new Error("connection lost"));
  await action;
  assert.equal(page.element("admin-controls").disabled, false);
  assert.match(page.element("issue-bulk-message").textContent, /Could not confirm/);
});
