const $ = id => document.getElementById(id);
let past = JSON.parse(localStorage.getItem("history") || "[]");

function drawHistory() {
  $("past").replaceChildren(...past.map(t => {
    const li = document.createElement("li");
    li.textContent = t;
    li.onclick = () => { $("target").value = t; show("lookup"); };
    return li;
  }));
  localStorage.setItem("history", JSON.stringify(past));
}
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function run(tool, label) {
  const target = $("target").value.trim();
  if (!target) return $("target").focus();
  const card = document.createElement("section");
  const title = document.createElement("strong");
  const status = document.createElement("span");
  const out = document.createElement("pre");
  const cancel = document.createElement("button");
  title.textContent = label + ": " + target + " (" + new Date().toLocaleString() + ")";
  status.textContent = "Queued";
  status.className = "job-status";
  out.textContent = "Waiting for a background worker...";
  cancel.textContent = "Cancel";
  cancel.hidden = true;
  card.append(title, status, cancel, out);
  $("results").prepend(card);
  try {
    const job = await window.pywebview.api.submit_job(tool, target, Number($("case").value) || 0);
    const jobId = job.id;
    cancel.hidden = false;
    cancel.onclick = async () => {
      cancel.disabled = true;
      await window.pywebview.api.cancel_job(jobId);
      status.textContent = "Cancellation requested";
    };
    while (true) {
      const current = await window.pywebview.api.job_status(jobId);
      if (!current) throw new Error("The background job could not be found.");
      status.textContent = current.status.toUpperCase() + " · " + current.progress + "%";
      if (current.status === "completed") {
        out.textContent = current.output || "(No output)";
        past = [target, ...past.filter(t => t !== target)].slice(0, 20);
        drawHistory();
        cancel.hidden = true;
        break;
      }
      if (current.status === "failed") {
        out.textContent = "Failed: " + (current.error || "Unknown error");
        cancel.hidden = true;
        break;
      }
      if (current.status === "cancelled") {
        out.textContent = "Job cancelled.";
        cancel.hidden = true;
        break;
      }
      if (current.status === "cancelling") cancel.disabled = true;
      await wait(650);
    }
  } catch (e) {
    status.textContent = "FAILED";
    out.textContent = "Failed: " + e.message;
    cancel.hidden = true;
  }
}

document.querySelectorAll("[data-tool]").forEach(b => b.onclick = () => run(b.dataset.tool, b.textContent));
$("clear").onclick = () => { past = []; drawHistory(); };
drawHistory();

const icons = {
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
  box: "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8",
  download: "M12 4v11M7 11l5 5 5-5M4 20h16",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c-4 5-4 13 0 18M12 3c4 5 4 13 0 18",
  user: "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 20c2-6 14-6 16 0",
  file: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
  link: "M10 14l4-4M8 11l-3 3a3.5 3.5 0 0 0 5 5l3-3M16 13l3-3a3.5 3.5 0 0 0-5-5l-3 3",
  pulse: "M3 12h4l3-7 4 14 3-7h4",
  route: "M6 19h9a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h9",
  wifi: "M2 9a15 15 0 0 1 20 0M5 13a10 10 0 0 1 14 0M8.5 16.5a5 5 0 0 1 7 0M12 20h.01",
  refresh: "M20 11a8 8 0 1 0-2 6M20 4v7h-7",
  mail: "M3 5h18v14H3zM3 6l9 7 9-7"
};
document.querySelectorAll("[data-icon]").forEach(b => b.insertAdjacentHTML("afterbegin",
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + icons[b.dataset.icon] + '"/></svg>'));

function show(view) {
  document.querySelectorAll(".view").forEach(v => v.hidden = v.id !== view);
  document.querySelectorAll(".nav").forEach(n => n.classList.toggle("active", n.dataset.view === view));
  if (view === "needs") loadNeeds();
  if (view === "cases") loadCase();
  if (view === "wifi") scanWifi();
  if (view === "email") loadHoleheStatus();
  if (view === "update") checkVersion();
}
document.querySelectorAll(".nav").forEach(n => n.onclick = () => show(n.dataset.view));

async function loadNeeds() {
  const rows = await window.pywebview.api.requirements();
  $("rows").replaceChildren(...rows.map(r => {
    const tr = document.createElement("tr");
    [r.name, r.use, r.found ? "Installed" : "Not installed"].forEach(text => tr.insertCell().textContent = text);
    tr.cells[2].className = r.found ? "ok" : "missing";
    tr.cells[2].title = r.found || "";
    const code = document.createElement("code");
    code.textContent = r.found ? "" : r.fix;
    tr.insertCell().append(code);
    return tr;
  }));
}

async function checkVersion() {
  $("apply").hidden = true;
  $("info").textContent = "Checking...";
  try {
    const v = await window.pywebview.api.version();
    $("info").textContent = "Installed: " + (v.current || "unknown") + "\nLatest: " + v.latest + "\n\n" +
      (v.update ? "What changed:\n" + v.notes + "\n\nAutomatic installation is disabled; review updates before installing." : "You're up to date.");
  } catch (e) {
    $("info").textContent = "Couldn't check: " + e.message;
  }
}
$("recheck").onclick = loadNeeds;
$("check").onclick = checkVersion;
$("apply").hidden = true;

const side = $("side"), grip = $("grip");
const resize = w => side.style.width = Math.min(Math.max(w, 180), 480) + "px";
resize(Number(localStorage.getItem("side")) || 240);
grip.onpointerdown = e => grip.setPointerCapture(e.pointerId);
grip.onpointermove = e => { if (grip.hasPointerCapture(e.pointerId)) resize(e.clientX); };
grip.onpointerup = () => localStorage.setItem("side", parseInt(side.style.width));

async function scanWifi() {
  $("wifinote").textContent = "Reading networks...";
  $("nets").replaceChildren();
  try {
    const nets = await window.pywebview.api.wifi();
    $("wifinote").textContent = nets.length + " access points found";
    $("nets").replaceChildren(...nets.map(n => {
      const tr = document.createElement("tr");
      [n.name, n.signal + "%", n.channel, n.band, n.security, n.bssid].forEach(t => tr.insertCell().textContent = t);
      if (n.security === "Open") tr.cells[4].className = "missing";
      return tr;
    }));
  } catch (e) {
    $("wifinote").textContent = "Couldn't scan. Turn on Wi-Fi and Windows Location services. " + e.message;
  }
}
$("scan").onclick = scanWifi;


let activeHoleheJob = null;
let lastHoleheEventId = 0;

function resetHoleheTerminal(message) {
  lastHoleheEventId = 0;
  $("holehe-terminal").textContent = "";
  $("holehe-terminal-state").textContent = "STARTING";
  appendHoleheTerminal(message || "Starting task...");
}

function appendHoleheTerminal(message, timestamp) {
  const terminal = $("holehe-terminal");
  if (!terminal) return;
  const stamp = timestamp ? new Date(timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();
  const clean = String(message ?? "")
    .replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, "")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, " ");
  const lines = (terminal.textContent + (terminal.textContent ? "\n" : "") + "[" + stamp + "] " + clean).split("\n");
  terminal.textContent = lines.slice(-400).join("\n");
  terminal.scrollTop = terminal.scrollHeight;
}

async function loadHoleheStatus() {
  $("holehe-plugin-status").textContent = "Checking Holehe plugin...";
  try {
    const state = await window.pywebview.api.holehe_status();
    if (state.installed) {
      $("holehe-plugin-status").textContent = "Installed · v" + state.version + " · isolated plugin environment";
      $("holehe-run").disabled = false;
      $("holehe-install").hidden = true;
    } else {
      $("holehe-plugin-status").textContent = "Holehe is not installed. Install it into OpenWorld's isolated plugin environment to enable checks.";
      if (state.error) $("holehe-plugin-status").textContent += " " + state.error;
      $("holehe-run").disabled = true;
      $("holehe-install").hidden = false;
    }
  } catch (e) {
    $("holehe-plugin-status").textContent = "Could not inspect the plugin: " + e.message;
    $("holehe-run").disabled = true;
    $("holehe-install").hidden = false;
  }
}

async function waitForHoleheJob(job, label) {
  activeHoleheJob = job.id;
  $("holehe-cancel").hidden = false;
  $("holehe-cancel").disabled = false;
  try {
    while (true) {
      const current = await window.pywebview.api.job_status(job.id);
      if (!current) throw new Error("The background job could not be found.");
      $("holehe-job-status").textContent =
        label + " · " + current.status.toUpperCase() + " · " + current.progress + "%";
      for (const event of (current.events || [])) {
        if (Number(event.id) > lastHoleheEventId) {
          appendHoleheTerminal(event.message || event.status, event.created_at);
          lastHoleheEventId = Number(event.id);
        }
      }
      $("holehe-terminal-state").textContent = current.status.toUpperCase();
      if (current.status === "completed") {
        appendHoleheTerminal("Task completed.");
        return current.output || "";
      }
      if (current.status === "failed") {
        appendHoleheTerminal("ERROR: " + (current.error || "The job failed."));
        throw new Error(current.error || "The job failed.");
      }
      if (current.status === "cancelled") {
        appendHoleheTerminal("Task cancelled.");
        throw new Error("The job was cancelled.");
      }
      if (current.status === "cancelling") $("holehe-cancel").disabled = true;
      await wait(650);
    }
  } finally {
    activeHoleheJob = null;
    $("holehe-cancel").hidden = true;
    $("holehe-cancel").disabled = false;
  }
}

function renderHoleheResults(raw) {
  let data;
  try { data = JSON.parse(raw); }
  catch { throw new Error("The plugin returned results that could not be parsed."); }
  const rows = Array.isArray(data.results) ? data.results : [];
  const matches = rows.filter(r => r.exists && !r.error && !r.rate_limit).length;
  const limited = rows.filter(r => r.rate_limit).length;
  const errors = rows.filter(r => r.error).length;
  $("holehe-summary").textContent =
    rows.length + " services checked · " + matches + " possible account signals · " +
    limited + " rate-limited · " + errors + " errors";
  $("holehe-limitations").textContent =
    (data.mode ? "Mode: " + data.mode + ". " : "") +
    (data.limitations || "Results can be incomplete and must not be treated as proof of identity or ownership.");
  $("holehe-results").replaceChildren(...rows.map(r => {
    const tr = document.createElement("tr");
    const service = document.createElement("td");
    const domain = document.createElement("td");
    const result = document.createElement("td");
    service.textContent = String(r.name || "Unknown").replaceAll("_", " ");
    domain.textContent = r.domain || "";
    if (r.rate_limit) {
      result.textContent = "Rate limited";
      result.className = "missing";
    } else if (r.error) {
      result.textContent = "Could not check";
      result.className = "missing";
    } else if (r.exists) {
      result.textContent = "Possible account";
      result.className = "ok";
    } else {
      result.textContent = "No signal";
    }
    tr.append(service, domain, result);
    return tr;
  }));
}

$("holehe-refresh").onclick = loadHoleheStatus;
$("holehe-install").onclick = async () => {
  $("holehe-install").disabled = true;
  resetHoleheTerminal("Starting isolated Holehe installation in the existing plugin environment...");
  $("holehe-job-status").textContent = "Starting isolated plugin installation...";
  try {
    const job = await window.pywebview.api.install_holehe();
    const output = await waitForHoleheJob(job, "Installing Holehe");
    $("holehe-job-status").textContent = output || "Installation completed.";
    await loadHoleheStatus();
  } catch (e) {
    $("holehe-job-status").textContent = "Installation failed: " + e.message;
  } finally {
    $("holehe-install").disabled = false;
  }
};
$("holehe-run").onclick = async () => {
  const email = $("holehe-email").value.trim();
  if (!email) return $("holehe-email").focus();
  resetHoleheTerminal("Starting authorized email account-presence check...");
  if (!$("holehe-authorized").checked) {
    $("holehe-job-status").textContent = "Confirm ownership or explicit authorization before running a check.";
    return;
  }
  $("holehe-run").disabled = true;
  $("holehe-job-status").textContent = "Submitting one email address to the background queue...";
  try {
    const job = await window.pywebview.api.submit_holehe(
      email, true, Number($("case").value) || 0
    );
    const output = await waitForHoleheJob(job, "Checking " + email);
    renderHoleheResults(output);
    $("holehe-job-status").textContent = "Check completed. The result has been saved to the selected case, if one was active.";
  } catch (e) {
    $("holehe-job-status").textContent = "Check failed: " + e.message;
  } finally {
    await loadHoleheStatus();
  }
};
$("holehe-cancel").onclick = async () => {
  if (!activeHoleheJob) return;
  $("holehe-cancel").disabled = true;
  try {
    await window.pywebview.api.cancel_job(activeHoleheJob);
    $("holehe-job-status").textContent = "Cancellation requested...";
  } catch (e) {
    $("holehe-job-status").textContent = "Could not cancel: " + e.message;
  }
};
