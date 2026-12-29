const processApi = () => window.pywebview.api;
const ACTIVE_PROCESS_STATES = new Set(["queued", "running", "cancelling"]);
let processRefreshTimer = null;
let processRefreshBusy = false;
let interruptedRows = [];

function processLabel(tool) {
  const labels = {
    dns: "DNS lookup", whois: "WHOIS / RDAP", headers: "HTTP headers",
    page: "URL crawl", ping: "Ping", nslookup: "NSLookup", tracert: "Traceroute",
    subdomains: "Subdomain discovery", mail: "Email records", ip: "IP RDAP",
    sqli: "SQL injection indicator test"
  };
  return labels[tool] || String(tool || "Background task");
}

function processTimestamp(value) {
  if (!value) return "Time unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

async function resumeProcess(id, button) {
  if (button) button.disabled = true;
  try {
    await processApi().resume_background_process(id);
    $("process-summary").textContent = "Task queued. It is restarting from the beginning.";
    await refreshBackgroundProcesses();
    await refreshInterruptedTasks();
  } catch (error) {
    $("process-summary").textContent = "Could not resume task: " + error.message;
    if (button) button.disabled = false;
  }
}

async function resumeAllProcesses() {
  const button = $("resume-all-processes");
  if (button) button.disabled = true;
  try {
    const result = await processApi().resume_interrupted_processes(80);
    $("process-summary").textContent =
      (result.count || 0) + " interrupted task(s) queued for restart." +
      (result.errors?.length ? " " + result.errors.length + " could not be resumed." : "");
    await refreshBackgroundProcesses();
    await refreshInterruptedTasks();
  } catch (error) {
    $("process-summary").textContent = "Could not resume tasks: " + error.message;
  } finally {
    if (button) button.disabled = false;
  }
}

function renderProcessRows(rows) {
  const host = $("process-list");
  const active = rows.filter(row => ACTIVE_PROCESS_STATES.has(row.status));
  const running = rows.filter(row => row.status === "running" || row.status === "cancelling").length;
  const interrupted = rows.filter(row => row.interrupted).length;
  $("process-summary").textContent =
    active.length + " active · " + running + " running · " +
    interrupted + " interrupted · " + rows.length + " shown";
  $("resume-all-processes").hidden = interrupted === 0;

  if (!rows.length) {
    const empty = document.createElement("section");
    empty.className = "process-empty";
    empty.textContent = "No background tasks have been recorded yet.";
    host.replaceChildren(empty);
    return;
  }

  host.replaceChildren(...rows.map(row => {
    const card = document.createElement("article");
    card.className = "process-row process-" + (row.interrupted ? "interrupted" : String(row.status || "unknown"));
    const main = document.createElement("div");
    main.className = "process-main";
    const title = document.createElement("strong");
    title.textContent = processLabel(row.tool);
    const target = document.createElement("div");
    target.className = "process-target";
    target.textContent = row.target || "No target supplied";
    target.title = row.target || "";
    const meta = document.createElement("div");
    meta.className = "process-meta";
    meta.textContent =
      (row.interrupted ? "INTERRUPTED · Resume restarts from the beginning" : String(row.status || "unknown").toUpperCase()) +
      " · " + Math.max(0, Math.min(100, Number(row.progress) || 0)) + "%" +
      " · Started " + processTimestamp(row.created_at);
    main.append(title, target, meta);
    if (ACTIVE_PROCESS_STATES.has(row.status)) {
      const progressWrap = document.createElement("div");
      progressWrap.className = "process-progress";
      const progress = document.createElement("span");
      progress.style.width = Math.max(0, Math.min(100, Number(row.progress) || 0)) + "%";
      progressWrap.append(progress);
      main.append(progressWrap);
    }
    if (row.error) {
      const error = document.createElement("div");
      error.className = "process-error";
      error.textContent = row.error;
      main.append(error);
    }
    card.append(main);

    if (ACTIVE_PROCESS_STATES.has(row.status)) {
      const stop = document.createElement("button");
      stop.type = "button";
      stop.className = "process-stop";
      stop.textContent = "×";
      stop.title = "Stop this OpenWorld task";
      stop.setAttribute("aria-label", "Stop " + processLabel(row.tool));
      stop.onclick = async () => {
        stop.disabled = true;
        try {
          const result = await processApi().stop_background_process(row.id);
          $("process-summary").textContent = result.message || "Stop requested.";
        } catch (error) {
          $("process-summary").textContent = "Could not stop task: " + error.message;
        }
        await refreshBackgroundProcesses();
      };
      card.append(stop);
    } else if (row.interrupted) {
      const resume = document.createElement("button");
      resume.type = "button";
      resume.className = "process-resume";
      resume.textContent = "Resume";
      resume.title = "Restart this task from the beginning";
      resume.onclick = () => resumeProcess(row.id, resume);
      card.append(resume);
    } else {
      const done = document.createElement("span");
      done.className = "process-finished";
      done.textContent = row.status === "completed" ? "✓" :
        row.status === "failed" ? "!" : "—";
      done.title = "Task " + row.status;
      card.append(done);
    }
    return card;
  }));
}

async function refreshBackgroundProcesses() {
  if (processRefreshBusy || !$("processes") || $("processes").hidden) return;
  processRefreshBusy = true;
  try {
    const rows = await processApi().background_processes(80);
    renderProcessRows(Array.isArray(rows) ? rows : []);
  } catch (error) {
    $("process-summary").textContent = "Unable to read OpenWorld background tasks: " + error.message;
  } finally {
    processRefreshBusy = false;
  }
}

function startProcessMonitor() {
  refreshBackgroundProcesses();
  if (processRefreshTimer) clearInterval(processRefreshTimer);
  processRefreshTimer = setInterval(() => {
    if (!$("processes").hidden) refreshBackgroundProcesses();
  }, 2200);
}

async function refreshInterruptedTasks() {
  try {
    interruptedRows = await processApi().interrupted_jobs(80);
    renderResumeDialog();
  } catch (error) {
    interruptedRows = [];
  }
}

function renderResumeDialog() {
  const dialog = $("resume-dialog");
  const host = $("resume-task-list");
  if (!interruptedRows.length) {
    dialog.hidden = true;
    host.replaceChildren();
    return;
  }
  host.replaceChildren(...interruptedRows.map(row => {
    const line = document.createElement("div");
    line.className = "resume-task";
    const detail = document.createElement("div");
    detail.className = "resume-task-detail";
    const title = document.createElement("strong");
    title.textContent = processLabel(row.tool);
    const target = document.createElement("span");
    target.textContent = row.target || "No target supplied";
    detail.append(title, target);
    const resume = document.createElement("button");
    resume.type = "button";
    resume.textContent = "Resume";
    resume.onclick = async () => {
      await resumeProcess(row.id, resume);
      await refreshInterruptedTasks();
    };
    line.append(detail, resume);
    return line;
  }));
  dialog.hidden = false;
}

async function resumeAllFromDialog() {
  $("resume-all-dialog").disabled = true;
  try {
    const result = await processApi().resume_interrupted_processes(80);
    interruptedRows = await processApi().interrupted_jobs(80);
    $("process-summary").textContent =
      (result.count || 0) + " interrupted task(s) queued. Each restarts from the beginning.";
    renderResumeDialog();
    await refreshBackgroundProcesses();
  } catch (error) {
    $("resume-task-list").textContent = "Could not resume tasks: " + error.message;
  } finally {
    $("resume-all-dialog").disabled = false;
  }
}

$("process-refresh").onclick = refreshBackgroundProcesses;
$("resume-all-processes").onclick = resumeAllProcesses;
$("resume-all-dialog").onclick = resumeAllFromDialog;
$("resume-dismiss").onclick = () => { $("resume-dialog").hidden = true; };
window.refreshBackgroundProcesses = refreshBackgroundProcesses;

window.addEventListener("pywebviewready", () => {
  refreshInterruptedTasks();
});
