const TOKEN_KEY_PREFIX = "queue_token_";
const COUNTER_ID_KEY = "queue_counter_id";
const SESSION_NOTICE_PREFIX = "queue_session_ended_";

function takeSessionNotice(page) {
  const key = SESSION_NOTICE_PREFIX + page;
  const notice = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  return notice;
}

function watchSession(page) {
  async function check() {
    if (getToken(page)) await apiGetAuthed(`/api/session/${page}`, page).catch(() => null);
  }

  check();
  setInterval(check, 15000);
}

function tokenStorage(page) {
  return page === "counter" ? sessionStorage : localStorage;
}

function getToken(page) {
  return tokenStorage(page).getItem(TOKEN_KEY_PREFIX + page);
}

function setToken(page, token) {
  tokenStorage(page).setItem(TOKEN_KEY_PREFIX + page, token);
}

function clearToken(page) {
  tokenStorage(page).removeItem(TOKEN_KEY_PREFIX + page);
  if (page === "counter") sessionStorage.removeItem(COUNTER_ID_KEY);
}

async function login(page, pin, counter) {
  const res = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ page, pin, counter }),
  });
  if (res.status === 401) return "Wrong PIN";
  if (res.status === 429) {
    const body = await res.json().catch(() => null);
    return body?.detail || "Too many PIN attempts. Try again shortly.";
  }
  if (!res.ok) return "Could not log in. Try again.";
  const data = await res.json();
  if (page === "counter") sessionStorage.setItem(COUNTER_ID_KEY, counter);
  setToken(page, data.token);
  return null;
}

async function logout(page) {
  const token = getToken(page);
  if (!token) return true;
  const res = await fetch("/api/logout", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  }).catch(() => null);
  if (!res?.ok && res?.status !== 401) return false;
  if (getToken(page) === token) clearToken(page);
  return true;
}

async function authedFetch(path, page, options = {}) {
  const token = getToken(page);
  const res = await fetch(path, {
    ...options,
    headers: { ...options.headers, Authorization: `Bearer ${token}` },
  });
  if (res.status === 401 && token && getToken(page) === token) {
    const notice = page === "counter" ? sessionStorage.getItem(COUNTER_ID_KEY) : "ended";
    sessionStorage.setItem(SESSION_NOTICE_PREFIX + page, notice || "ended");
    clearToken(page);
    location.reload();
  }
  return res;
}

async function apiPost(path, page, body) {
  return authedFetch(path, page, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

async function apiGet(path) {
  return fetch(path);
}

async function apiGetAuthed(path, page) {
  return authedFetch(path, page);
}
