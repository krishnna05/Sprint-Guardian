"use strict";
const get = id => document.getElementById(id);
const rows = document.querySelector("tbody");

function card(title, value, detail, alert = false) {
  const node = document.createElement("article");
  node.style.setProperty("--accent", alert ? "#be4051" : "#08796c");
  node.textContent = title;
  const number = document.createElement("b");
  number.textContent = value;
  const hint = document.createElement("p");
  hint.textContent = detail;
  node.append(number, hint);
  return node;
}

let token = "", session = 0;
function disconnect(message) {
  session++;
  token = get("token").value = "";
  get("access").hidden = false;
  get("logout").hidden = true;
  get("reload").disabled = true;
  rows.replaceChildren();
  get("metrics").replaceChildren();
  get("empty").textContent = "";
  get("status").textContent = message;
}

async function refresh() {
  const current = session;
  if (!token || get("reload").disabled) return;
  get("reload").disabled = true;
  try {
    const response = await fetch("/operations/summary", {
      headers: {Authorization:"Bearer " + token}, redirect:"error", cache:"no-store", signal:AbortSignal.timeout(8000)});
    if (current !== session) return;
    if ([401,403].includes(response.status)) return disconnect("Enter a valid monitoring token.");
    if (!response.ok) throw Error();
    const data = await response.json();
    if (current !== session) return;
    const heartbeat = data.heartbeat_seconds === null ? "No heartbeat yet" :
      "Last heartbeat " + data.heartbeat_seconds + "s ago";
    get("metrics").replaceChildren(
      card("Queue worker", data.worker_up ? "Online" : "No signal", heartbeat, !data.worker_up),
      card("Due steps", data.due, "Oldest due " + data.oldest_seconds + "s ago", data.oldest_seconds >= 60),
      card("Delayed retries", data.delayed, "Waiting for backoff", data.delayed > 0),
      card("Failed runs", data.failed_runs, "Currently unresolved", data.failed_runs > 0)
    );
    rows.replaceChildren();
    for (const step of data.steps) {
      const row = rows.insertRow();
      for (const value of [step.step, step.attempts, step.successes, step.retries, step.failures,
                           step.p95_ms.toFixed(2) + " ms"]) row.insertCell().textContent = value;
    }
    get("empty").textContent = data.steps.length ? "" : "No recorded steps in the last 24 hours.";
    get("status").textContent = "Updated " + new Date(data.sampled_at).toLocaleTimeString() + " · Refreshes every 15 seconds";
  } catch {
    if (current !== session) return;
    rows.replaceChildren();
    get("metrics").replaceChildren();
    get("empty").textContent = "";
    get("status").textContent = "Monitoring unavailable. Retrying in 15 seconds.";
  } finally {
    if (current === session) get("reload").disabled = false;
  }
}

get("reload").onclick = refresh;
get("access").onsubmit = event=>{
  event.preventDefault();
  token = get("token").value.trim();
  get("token").value = "";
  if (!token) return;
  get("access").hidden = true;
  get("logout").hidden = false;
  get("reload").disabled = false;
  get("status").textContent = "Checking services…";
  refresh();
};
get("logout").onclick = ()=>disconnect("Signed out.");
window.addEventListener("pagehide", ()=>disconnect("Signed out."));
setInterval(refresh, 15000);
