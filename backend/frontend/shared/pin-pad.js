function renderPinPad(container, page, onSuccess, options = {}) {
  const { eyebrow = "Staff Access", counter, onBack, sessionEnded } = options;
  container.innerHTML = `
    <div class="pin-pad">
      <span class="eyebrow">${eyebrow}</span>
      <h1><label for="pin-input">Enter PIN</label></h1>
      ${sessionEnded ? '<p role="status">Your session ended. Enter your PIN again.</p>' : ""}
      <input type="password" id="pin-input" inputmode="numeric" autocomplete="off" maxlength="8"
        aria-describedby="pin-error" />
      <button id="pin-submit" class="btn-primary">Enter</button>
      <p id="pin-error" class="error" role="alert"></p>
      <p id="pin-pending" role="status"></p>
      ${onBack ? '<button id="pin-back" class="link-btn">Back</button>' : ""}
    </div>
  `;
  const input = container.querySelector("#pin-input");
  const button = container.querySelector("#pin-submit");
  const error = container.querySelector("#pin-error");
  const pending = container.querySelector("#pin-pending");
  const back = container.querySelector("#pin-back");

  async function submit() {
    if (button.disabled) return;
    const pin = input.value.trim();
    if (!pin) {
      error.textContent = "Enter your PIN.";
      return;
    }
    button.disabled = true;
    input.disabled = true;
    if (back) back.disabled = true;
    error.textContent = "";
    pending.textContent = "Signing in...";
    const message = await login(page, pin, counter).catch(() => "Could not log in. Try again.");
    button.disabled = false;
    input.disabled = false;
    if (back) back.disabled = false;
    pending.textContent = "";
    if (message) {
      error.textContent = message;
      if (message === "Wrong PIN") input.value = "";
      input.focus();
    } else {
      onSuccess();
    }
  }

  button.addEventListener("click", submit);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") submit();
  });
  if (back) back.addEventListener("click", onBack);
  input.focus();
}

function requireAuth(page, onReady) {
  const container = document.getElementById("app");
  function openPage() {
    watchSession(page);
    onReady();
  }
  if (getToken(page)) {
    openPage();
    return;
  }
  renderPinPad(container, page, () => {
    container.innerHTML = "";
    openPage();
  }, { sessionEnded: Boolean(takeSessionNotice(page)) });
}
