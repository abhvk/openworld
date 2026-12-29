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
  const actions = document.createElement("div");
  actions.className = "tools lookup-result-actions";
  title.textContent = label + ": " + target + " (" + new Date().toLocaleString() + ")";
  status.textContent = "Queued";
  status.className = "job-status";
  out.textContent = "Waiting for a background worker...";
  cancel.textContent = "Cancel";
  cancel.hidden = true;
  let canHandoff = false;
  try { normalizeHandoffUrl(target); canHandoff = true; } catch {}
  if (canHandoff) {
    const browserButton = document.createElement("button");
    browserButton.type = "button";
    browserButton.textContent = "Open in Browser";
    browserButton.onclick = () => window.openBrowserUrl(target);
    const sqliButton = document.createElement("button");
    sqliButton.type = "button";
    sqliButton.textContent = "Open in SQLi";
    sqliButton.onclick = () => window.openSqliUrl(target);
    actions.append(browserButton, sqliButton);
  }
  card.append(title, status, cancel, out, actions);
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
            const pageActions = document.createElement("div");
            pageActions.className = "lookup-page-actions";
            (crawl.pages || []).slice(0, 40).forEach(page => {
              if (!/^https?:\/\//i.test(String(page.url || ""))) return;
              const item = document.createElement("div");
              item.className = "lookup-page-action";
              const address = document.createElement("span");
              address.textContent = page.url;
              address.title = page.url;
              const browserButton = document.createElement("button");
              browserButton.type = "button";
              browserButton.textContent = "Browser";
              browserButton.onclick = () => window.openBrowserUrl(page.url);
              const sqliButton = document.createElement("button");
              sqliButton.type = "button";
              sqliButton.textContent = "SQLi";
              sqliButton.onclick = () => window.openSqliUrl(page.url);
              item.append(address, browserButton, sqliButton);
              pageActions.append(item);
            });
            if (pageActions.childElementCount) card.append(pageActions);
          } catch {
            out.textContent = current.output || "(No output)";
          }
        } else if (tool === "tls") {
          try { out.textContent = JSON.stringify(JSON.parse(current.output || "{}"), null, 2); }
          catch { out.textContent = current.output || "(No output)"; }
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

let currentAppView = "lookup";
let browserReturnView = "lookup";
let nativeBrowserOpen = false;

window.setNativeBrowserMode = active => {
  const main = document.querySelector("main");
  const grip = $("grip");
  if (main) main.style.display = active ? "none" : "";
  if (grip) grip.style.display = active ? "none" : "";
  document.body.classList.toggle("native-browser-mode", Boolean(active));
};

function show(view, focusId = "") {
  if (view === "browser") {
    if (currentAppView !== "browser") browserReturnView = currentAppView;
    nativeBrowserOpen = true;
    document.querySelectorAll(".nav").forEach(n =>
      n.classList.toggle("active", n.dataset.view === "browser" && !n.dataset.focus));
    window.pywebview.api.open_browser_workspace().catch(error => {
      nativeBrowserOpen = false;
      const note = $("casenote");
      if (note) note.textContent = "Could not open native browser: " + error.message;
    });
    return;
  }

  if (nativeBrowserOpen) {
    nativeBrowserOpen = false;
    browserReturnView = view;
    window.pywebview.api.return_to_app().catch(error => {
      const note = $("casenote");
      if (note) note.textContent = "Could not return to workspace: " + error.message;
    });
  }

  currentAppView = view;
  document.querySelectorAll(".view").forEach(v => v.hidden = v.id !== view);
  document.querySelectorAll(".nav").forEach(n =>
    n.classList.toggle("active", n.dataset.view === view && (n.dataset.focus || "") === focusId));
  if (view === "needs") loadNeeds();
  if (view === "intelligence" && typeof window.loadEntityIntelligence === "function") {
    window.loadEntityIntelligence();
  }
  if (view === "changes" && typeof window.loadChangeHistory === "function") {
    window.loadChangeHistory();
  }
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
  if (view === "update") checkVersion();
}

window.returnFromNativeBrowser = () => {
  nativeBrowserOpen = false;
  window.setNativeBrowserMode(false);
  show(browserReturnView || "lookup");
};

function normalizeHandoffUrl(raw) {
  const value = String(raw || "").trim();
  if (!value) return "";
  const candidate = value.startsWith("//") ? "https:" + value :
    (/^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? value : "https://" + value);
  const url = new URL(candidate);
  if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password) {
    throw new Error("Enter a valid HTTP(S) URL without embedded credentials.");
  }
  return url.href;
}

window.openBrowserUrl = raw => {
  let url;
  try { url = normalizeHandoffUrl(raw); }
  catch (error) { $("target").focus(); $("casenote").textContent = error.message; return; }
  if (!nativeBrowserOpen) browserReturnView = currentAppView;
  nativeBrowserOpen = true;
  document.querySelectorAll(".nav").forEach(n =>
    n.classList.toggle("active", n.dataset.view === "browser" && !n.dataset.focus));
  window.pywebview.api.open_browser_url(url).catch(error => {
    nativeBrowserOpen = false;
    $("casenote").textContent = "Could not open Chromium Browser: " + error.message;
  });
};

window.openSqliUrl = raw => {
  let url;
  try { url = normalizeHandoffUrl(raw); }
  catch (error) { $("sqli-job-status").textContent = error.message; return; }
  $("sqli-url").value = url;
  if (typeof updateSqliControls === "function") updateSqliControls();
  show("sqli");
};

window.prepareBrowserHandoff = (destination, rawUrl) => {
  const destinationView = destination === "sqli" ? "sqli" : "lookup";
  const url = String(rawUrl || "").trim();
  browserReturnView = destinationView;
  if (destinationView === "sqli") {
    $("sqli-url").value = url;
    if (typeof updateSqliControls === "function") updateSqliControls();
  } else {
    $("target").value = url;
    updateLookupBreakdown();
  }
};

$("lookup-open-browser").onclick = () => window.openBrowserUrl($("target").value);
$("lookup-open-sqli").onclick = () => window.openSqliUrl($("target").value);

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
