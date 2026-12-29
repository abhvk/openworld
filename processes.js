const processApi = () => window.pywebview.api;
const ACTIVE_PROCESS_STATES = new Set(["queued", "running", "cancelling"]);
let processRefreshTimer = null;
let processRefreshBusy = false;

function processLabel(tool) {
  const labels = {
    dns: "DNS lookup",
    whois: "WHOIS / RDAP",
    headers: "HTTP headers",
    page: "URL crawl",
    ping: "Ping",
    nslookup: "NSLookup",
    tracert: "Traceroute",
    subdomains: "Subdomain discovery",
    mail: "Email records",
    ip: "IP RDAP",
    sqli: "SQL injection indicator test"
  };
  return labels[tool] || String(tool || "Background task");
}

function processTimestamp(value) {
  if (!value) return "Time unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function renderProcessRows(rows) {
  const host = $("process-list");
  const active = rows.filter(row => ACTIVE_PROCESS_STATES.has(row.status));
  const running = rows.filter(row => row.status === "running" || row.status === "cancelling").length;
  $("process-summary").textContent =
    active.length + " active task(s) · " + running + " running · " + rows.length + " shown";

  if (!rows.length) {
    const empty = document.createElement("section");
    empty.className = "process-empty";
    empty.textContent = "No background tasks have been recorded yet.";
    host.replaceChildren(empty);
    return;
  }

  const cards = rows.map(row => {
    const card = document.createElement("article");
    card.className = "process-row process-" + String(row.status || "unknown");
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
      String(row.status || "unknown").toUpperCase() +
      " · " + Math.max(0, Math.min(100, Number(row.progress) || 0)) + "%" +
      " · Started " + processTimestamp(row.created_at);

    main.append(title, target, meta);

    const progressWrap = document.createElement("div");
    progressWrap.className = "process-progress";
    const progress = document.createElement("span");
    progress.style.width = Math.max(0, Math.min(100, Number(row.progress) || 0)) + "%";
    progressWrap.append(progress);
    main.append(progressWrap);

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
        stop.title = "Requesting stop...";
        try {
          const result = await processApi().stop_background_process(row.id);
          $("process-summary").textContent = result.message || "Stop requested.";
        } catch (error) {
          $("process-summary").textContent = "Could not stop task: " + error.message;
        }
        await refreshBackgroundProcesses();
      };
      card.append(stop);
    } else {
      const done = document.createElement("span");
      done.className = "process-finished";
      done.textContent = row.status === "completed" ? "✓" :
        row.status === "failed" ? "!" : "—";
      done.title = "Task " + row.status;
      card.append(done);
    }
    return card;
  });
  host.replaceChildren(...cards);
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

$("process-refresh").onclick = refreshBackgroundProcesses;
window.refreshBackgroundProcesses = refreshBackgroundProcesses;
