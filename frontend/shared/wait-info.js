function renderWaitInfo(state) {
  document.getElementById("waiting-value").textContent = state.waiting_count;
  const estimate = document.getElementById("estimated-wait");
  const seconds = state.estimated_wait_seconds;
  estimate.hidden = seconds == null;
  if (estimate.hidden) {
    estimate.textContent = "";
  } else {
    const minutes = Math.ceil(seconds / 60);
    const duration = minutes === 1 ? "1 minute" : `${minutes} minutes`;
    estimate.textContent = `Estimated wait: ${duration}`;
  }
}
