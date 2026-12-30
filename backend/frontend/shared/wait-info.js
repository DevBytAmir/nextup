function personalWaitSeconds(state, ticketNumber) {
  if (state.typical_service_seconds == null || !state.staffed_counter_count) return null;
  const waiting = state.tickets.filter((ticket) => ticket.status === "waiting");
  const ticket = waiting.find((entry) => entry.number === ticketNumber);
  if (!ticket) return null;
  const ahead = waiting.filter((entry) => entry.order < ticket.order).length;
  return Math.ceil(state.typical_service_seconds * (ahead + 1) / state.staffed_counter_count);
}

function renderWaitInfo(state, ticketNumber) {
  document.getElementById("waiting-value").textContent = state.waiting_count;
  const estimate = document.getElementById("estimated-wait");
  const personal = ticketNumber !== undefined;
  const seconds = personal ? personalWaitSeconds(state, ticketNumber) : state.estimated_wait_seconds;
  estimate.hidden = seconds == null;
  if (estimate.hidden) {
    estimate.textContent = "";
  } else {
    const minutes = Math.ceil(seconds / 60);
    const duration = minutes === 1 ? "1 minute" : `${minutes} minutes`;
    const label = personal ? `Estimated wait for #${ticketNumber}` : "Queue-wide estimated wait";
    estimate.textContent = `${label}: ${duration}`;
  }
}
