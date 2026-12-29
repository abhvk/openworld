const $ = id => document.getElementById(id);
let past = JSON.parse(localStorage.getItem("history") || "[]");

function drawHistory() {
  $("past").replaceChildren(...past.map(t => {
    const li = document.createElement("li");
    li.textContent = t;
    li.onclick = () => { $("target").value = t; updateLookupBreakdown(); show("lookup"); };
    return li;
  }));
  localStorage.setItem("history", JSON.stringify(past));
}
function updateLookupBreakdown() {
  const input = $("target");
  const box = $("url-breakdown");
  const raw = input.value.trim();
  if (!raw) {
    box.hidden = true;
    box.replaceChildren();
    return;
  }
  let candidate = raw.startsWith("//") ? "https:" + raw :
    (/^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : "https://" + raw);
  try {
    const url = new URL(candidate);
    if (!["http:", "https:"].includes(url.protocol) || !url.hostname) throw new Error("unsupported");
    const parts = [
      ["Protocol", url.protocol.replace(":", "")],
      ["Host", url.hostname],
      ["Port", url.port || (url.protocol === "https:" ? "443 (default)" : "80 (default)")],
      ["Path", url.pathname || "/"]
    ];
    const addPart = (label, value, className = "") => {
      const item = document.createElement("span");
      item.className = "url-part " + className;
      const key = document.createElement("b");
      key.textContent = label;
      const val = document.createElement("span");
      val.textContent = value;
      item.append(key, val);
      box.append(item);
    };
    box.replaceChildren();
    parts.forEach(([label, value]) => addPart(label, value));
    const params = [...url.searchParams.entries()];
    addPart("Query parameters", String(params.length), "url-params-count");
    params.forEach(([key, value], index) =>
      addPart("Param " + (index + 1), key + " = " + value, "url-query-param"));
    if (url.hash) addPart("Fragment", url.hash);
    box.hidden = false;
  } catch {
    box.replaceChildren();
    const note = document.createElement("span");
    note.className = "url-part url-invalid";
    note.textContent = "URL components will appear when a valid domain, IP or HTTP(S) URL is entered.";
    box.append(note);
    box.hidden = false;
  }
}

$("target").addEventListener("input", updateLookupBreakdown);
updateLookupBreakdown();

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
        if (tool === "page") {
          try {
            const crawl = JSON.parse(current.output || "{}");
            const rows = (crawl.pages || []).map(page => [
              "[depth " + page.depth + "] HTTP " + page.status,
              page.title || "(untitled)",
              page.url,
              page.matches?.length ? "PINNED MATCH: " + page.matches.join(", ") : ""
            ].filter(Boolean).join(" · "));
            out.textContent = [
              "Crawled " + (crawl.pages_crawled || 0) + " page(s) through depth " + crawl.max_depth +
                " · " + (crawl.matched_pages || 0) + " page(s) matched pinned terms.",
              rows.join("\n\n"),
              crawl.limitations || ""
            ].filter(Boolean).join("\n\n");
          } catch {
            out.textContent = current.output || "(No output)";
          }
        } else {
          out.textContent = current.output || "(No output)";
        }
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
  mail: "M3 5h18v14H3zM3 6l9 7 9-7",
  shield: "M12 3l8 3v5c0 5-3.4 8.4-8 10-4.6-1.6-8-5-8-10V6zM9 12l2 2 4-4",
  pin: "M16 3l5 5-4 1-4 4-1 7-3-3-3-3 7-1 4-4z",
  activity: "M3 12h4l3-7 4 14 3-7h4"
};
document.querySelectorAll("[data-icon]").forEach(b => b.insertAdjacentHTML("afterbegin",
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + icons[b.dataset.icon] + '"/></svg>'));

function show(view, focusId = "") {
  document.querySelectorAll(".view").forEach(v => v.hidden = v.id !== view);
  document.querySelectorAll(".nav").forEach(n =>
    n.classList.toggle("active", n.dataset.view === view && (n.dataset.focus || "") === focusId));
  if (view === "needs") loadNeeds();
  if (view === "cases") {
    loadCase().then(() => {
      if (focusId) {
        const section = $("case-watchwords");
        const input = $(focusId);
        section?.scrollIntoView({ behavior: "smooth", block: "start" });
        input?.focus();
      }
    });
  }
  if (view === "wifi") scanWifi();
  if (view === "processes" && typeof window.startProcessMonitor === "function") {
    window.startProcessMonitor();
  }
  if (view === "browser" && typeof window.refreshBrowserCasePanel === "function") {
    window.refreshBrowserCasePanel();
  }
  if (view === "update") checkVersion();
}
document.querySelectorAll(".nav").forEach(n => n.onclick = () => show(n.dataset.view, n.dataset.focus || ""));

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
  $("apply").disabled = false;
  $("info").textContent = "Checking...";
  try {
    const v = await window.pywebview.api.version();
    const updateAvailable = Boolean(v.update);
    const canInstall = Boolean(updateAvailable && v.can_update && v.app_ready);

    let status;
    if (!v.current) {
      status = "The installed commit could not be identified. Exact update comparison is unavailable.";
    } else if (updateAvailable && canInstall) {
      status = "A newer version is available.\n\nWhat changed:\n" + v.notes +
        "\n\nChoose Update now to close OpenWorld, install the latest version, and restart.";
    } else if (updateAvailable && !v.app_ready) {
      status = "A newer version is available, but the application folder is incomplete. Repair it with OpenWorld Setup first.";
    } else if (updateAvailable && !v.can_update) {
      status = "A newer version is available, but this copy was not started by the OpenWorld Windows installer. Install the latest Setup build to enable one-click updates.";
    } else {
      status = "You're up to date.";
    }

    const files = v.entrypoints || {};
    const fileStatus = ["index.html", "main.py"].map(name =>
      name + ": " + (files[name] ? "found" : "MISSING")).join("\n");
    const layoutStatus = v.app_ready
      ? "Application files: OK"
      : "Application files are incomplete. Open the repository root containing index.html and main.py.";

    $("info").textContent = "Installed: " + (v.current || "unknown") +
      "\nLatest: " + v.latest +
      "\nApp folder: " + (v.app_root || "unknown") +
      "\n" + fileStatus +
      "\n" + layoutStatus +
      "\n\n" + status;
    $("apply").hidden = !canInstall;
  } catch (e) {
    $("apply").hidden = true;
    $("info").textContent = "Couldn't check: " + e.message;
  }
}

$("apply").onclick = async () => {
  if (!window.pywebview?.api?.request_update) {
    $("info").textContent += "\n\nThe installed launcher does not support one-click updates. Install the latest OpenWorld Setup first.";
    return;
  }
  if (!window.confirm("OpenWorld will close, install the latest version, and restart. Continue?")) return;

  $("apply").disabled = true;
  $("info").textContent += "\n\nRequesting update. OpenWorld will restart automatically.";
  try {
    const result = await window.pywebview.api.request_update();
    if (!result || !result.requested) throw new Error("The launcher did not accept the update request.");
  } catch (error) {
    $("apply").disabled = false;
    $("info").textContent += "\nUpdate could not start: " + error.message;
  }
};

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



let activeSqliJob = null;
let lastSqliEventId = 0;

function appendSqliLog(message, timestamp) {
  const log = $("sqli-log");
  if (!log) return;
  const stamp = timestamp ? new Date(timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();
  const clean = String(message ?? "").replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, " ");
  const lines = (log.textContent + (log.textContent ? "\n" : "") + "[" + stamp + "] " + clean).split("\n");
  log.textContent = lines.slice(-300).join("\n");
  log.scrollTop = log.scrollHeight;
}

function renderSqliResult(raw) {
  let data;
  try { data = JSON.parse(raw); }
  catch { throw new Error("The scanner returned unreadable results."); }
  const findings = Array.isArray(data.findings) ? data.findings : [];
  const observations = Array.isArray(data.observations) ? data.observations : [];
  $("sqli-summary").textContent =
    (data.status === "potential_indicators" ? "Potential indicators found" :
      data.status === "cancelled" ? "Scan cancelled" : "No indicators observed") +
    " · " + (data.parameters_tested || 0) + " parameter(s) tested · " +
    (data.requests_planned_max || 0) + " maximum requests";
  $("sqli-findings").replaceChildren(...findings.map(item => {
    const tr = document.createElement("tr");
    [item.parameter, item.type, item.severity, item.confidence, item.evidence].forEach(value => {
      const td = document.createElement("td");
      td.textContent = String(value || "");
      tr.append(td);
    });
    if (item.severity === "High") tr.cells[2].className = "missing";
    return tr;
  }));
  $("sqli-observations").textContent = observations.join("\\n") || "No additional observations.";
  $("sqli-limitations").textContent = data.limitations || "Results require manual verification; no indicators does not prove security.";
}

$("sqli-authorized").onchange = () => {
  $("sqli-run").disabled = !$("sqli-authorized").checked;
};

$("sqli-run").onclick = async () => {
  const url = $("sqli-url").value.trim();
  if (!url) return $("sqli-url").focus();
  if (!$("sqli-authorized").checked) {
    $("sqli-job-status").textContent = "Confirm authorization before starting a test.";
    return;
  }
  $("sqli-run").disabled = true;
  $("sqli-cancel").hidden = true;
  $("sqli-log").textContent = "";
  lastSqliEventId = 0;
  $("sqli-state").textContent = "SUBMITTING";
  $("sqli-job-status").textContent = "Submitting bounded endpoint test...";
  appendSqliLog("Authorization confirmed in the interface. Submitting one endpoint URL.");
  try {
    const job = await window.pywebview.api.submit_sqli(url, true, Number($("case").value) || 0);
    activeSqliJob = job.id;
    $("sqli-cancel").hidden = false;
    $("sqli-cancel").disabled = false;
    while (true) {
      const current = await window.pywebview.api.job_status(job.id);
      if (!current) throw new Error("The background job could not be found.");
      $("sqli-job-status").textContent = current.status.toUpperCase() + " · " + current.progress + "%";
      for (const event of (current.events || [])) {
        if (Number(event.id) > lastSqliEventId) {
          appendSqliLog(event.message || event.status, event.created_at);
          lastSqliEventId = Number(event.id);
        }
      }
      $("sqli-state").textContent = current.status.toUpperCase();
      if (current.status === "completed") {
        renderSqliResult(current.output || "{}");
        appendSqliLog("Assessment completed. Review the evidence; verify findings manually.");
        break;
      }
      if (current.status === "failed") {
        appendSqliLog("ERROR: " + (current.error || "The test failed."));
        $("sqli-job-status").textContent = "Test failed: " + (current.error || "Unknown error");
        break;
      }
      if (current.status === "cancelled") {
        appendSqliLog("Test cancelled.");
        $("sqli-job-status").textContent = "Test cancelled.";
        break;
      }
      if (current.status === "cancelling") $("sqli-cancel").disabled = true;
      await wait(650);
    }
  } catch (e) {
    appendSqliLog("ERROR: " + e.message);
    $("sqli-job-status").textContent = "Test failed: " + e.message;
  } finally {
    activeSqliJob = null;
    $("sqli-cancel").hidden = true;
    $("sqli-cancel").disabled = false;
    $("sqli-run").disabled = !$("sqli-authorized").checked;
  }
};

$("sqli-cancel").onclick = async () => {
  if (!activeSqliJob) return;
  $("sqli-cancel").disabled = true;
  try {
    await window.pywebview.api.cancel_job(activeSqliJob);
    $("sqli-job-status").textContent = "Cancellation requested...";
    appendSqliLog("Cancellation requested; the current network request may finish before stopping.");
  } catch (e) {
    $("sqli-job-status").textContent = "Could not cancel: " + e.message;
  }
};
