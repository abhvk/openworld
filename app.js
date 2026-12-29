/* OpenWorld UI. All dynamic content is inserted with textContent, not HTML. */
const $ = id => document.getElementById(id);
const state = {
  api: null,
  investigations: [],
  selectedInvestigation: null,
  wifi: null,
  watchedJobs: new Set(),
  processedJobs: new Set(),
  jobs: [],
  activeWifiTab: "nearby",
  toastTimer: null
};

const api = () => state.api || window.pywebview?.api || null;
const call = async (method, ...args) => {
  const bridge = api();
  if (!bridge || typeof bridge[method] !== "function") throw new Error("OpenWorld's desktop bridge is not available. Start the app with python main.py.");
  return bridge[method](...args);
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function setText(id, value) { $(id).textContent = value === null || value === undefined || value === "" ? "—" : String(value); }
function pretty(value) { return JSON.stringify(value, null, 2); }
function fmtDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}
function showToast(message, type = "info") {
  const toast = $("toast");
  toast.textContent = message;
  toast.dataset.type = type;
  toast.classList.add("visible");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => toast.classList.remove("visible"), 3600);
}
function emptyRow(colspan, message) {
  const tr = document.createElement("tr");
  const td = el("td", "table-empty", message);
  td.colSpan = colspan;
  tr.append(td);
  return tr;
}
function addCell(row, value, className = "") {
  const td = el("td", className, value === null || value === undefined || value === "" ? "—" : value);
  row.append(td);
  return td;
}
function setRaw(id, value) { $(id).textContent = typeof value === "string" ? (value || "Not available.") : pretty(value ?? "Not available."); }
function statusClass(status) {
  return ({ completed: "status-completed", running: "status-running", queued: "status-queued", failed: "status-failed", cancelled: "status-cancelled" })[status] || "";
}
function jobTitle(kind) {
  return ({ "domain.investigate": "Domain investigation", "ip.investigate": "IP investigation", "page.links": "Page link collection", "wifi.scan": "Wi-Fi workstation scan", "network.inventory": "Network inventory", "data.correlate": "Data correlation" })[kind] || kind;
}

function showView(view) {
  document.querySelectorAll(".view").forEach(section => { section.hidden = section.id !== view; });
  document.querySelectorAll(".nav").forEach(button => button.classList.toggle("active", button.dataset.view === view));
  const labels = {
    dashboard: ["WORKSPACE / OVERVIEW", "Dashboard"],
    investigations: ["WORKSPACE / CASE FILES", "Investigations"],
    domain: ["INTELLIGENCE / DOMAIN", "Domain intelligence"],
    ip: ["INTELLIGENCE / IP ADDRESS", "IP intelligence"],
    networks: ["INTELLIGENCE / NETWORKS", "Networks"],
    diagnostics: ["INTELLIGENCE / NETWORK DIAGNOSTICS", "Network diagnostics"],
    jobs: ["SYSTEM / TASK PROCESSING", "Job manager"],
    requirements: ["SYSTEM / DEPENDENCIES", "Requirements"],
    updates: ["SYSTEM / VERSION", "Version information"]
  };
  const label = labels[view] || labels.dashboard;
  setText("breadcrumb", label[0]);
  setText("page-title", label[1]);
  if (view === "dashboard") refreshDashboard();
  if (view === "investigations") loadInvestigations();
  if (view === "networks") loadLatestWifi();
  if (view === "jobs") refreshJobs();
  if (view === "requirements") loadRequirements();
}

document.querySelectorAll(".nav").forEach(button => button.addEventListener("click", () => showView(button.dataset.view)));
document.querySelectorAll("[data-goto]").forEach(button => button.addEventListener("click", () => showView(button.dataset.goto)));

// Dashboard
async function refreshDashboard() {
  try {
    const data = await call("dashboard");
    const s = data.stats || {};
    setText("stat-investigations", s.investigations || 0);
    setText("stat-entities", s.entities || 0);
    setText("stat-observations", s.observations || 0);
    setText("stat-active", (s.jobs_running || 0) + (s.jobs_queued || 0));
    setText("stat-queued", s.jobs_queued || 0);
    setText("stat-failed", s.jobs_failed || 0);
    renderRecentJobs(data.recent_jobs || []);
    renderRecentInvestigations(data.recent_investigations || []);
  } catch (error) { showToast(error.message, "error"); }
}
function renderRecentJobs(jobs) {
  const host = $("recent-jobs"); host.replaceChildren();
  if (!jobs.length) { host.className = "stack-list empty-state"; host.textContent = "No jobs yet. Start a domain, IP or Wi-Fi collection."; return; }
  host.className = "stack-list";
  jobs.slice(0, 8).forEach(job => {
    const row = el("button", "list-row list-button");
    const main = el("span", "list-row-main");
    main.append(el("b", "", jobTitle(job.kind)), el("small", "muted", fmtDate(job.created_at)));
    row.append(main, el("span", `status-pill ${statusClass(job.status)}`, job.status));
    row.addEventListener("click", () => openJobDetail(job.id));
    host.append(row);
  });
}
function renderRecentInvestigations(items) {
  const host = $("recent-investigations"); host.replaceChildren();
  if (!items.length) { host.className = "stack-list empty-state"; host.textContent = "No investigations created yet."; return; }
  host.className = "stack-list";
  items.forEach(item => {
    const row = el("button", "list-row list-button");
    const main = el("span", "list-row-main");
    main.append(el("b", "", item.title), el("small", "muted", `${item.entity_count || 0} entities · ${item.observation_count || 0} observations`));
    row.append(main, el("span", "row-chevron", "›"));
    row.addEventListener("click", () => { showView("investigations"); showInvestigation(item.id); });
    host.append(row);
  });
}

// Investigations and evidence
$("investigation-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const item = await call("create_investigation", $("investigation-title").value, $("investigation-summary").value);
    $("investigation-title").value = "";
    $("investigation-summary").value = "";
    await loadInvestigations();
    await showInvestigation(item.id);
    showToast("Investigation created", "success");
  } catch (error) { showToast(error.message, "error"); }
});
$("refresh-investigations").addEventListener("click", loadInvestigations);

async function loadInvestigations() {
  try {
    state.investigations = await call("list_investigations");
    renderInvestigationList();
    fillInvestigationSelects();
  } catch (error) { showToast(error.message, "error"); }
}
function renderInvestigationList() {
  const host = $("investigation-list"); host.replaceChildren();
  if (!state.investigations.length) { host.className = "stack-list empty-state"; host.textContent = "No investigations yet."; return; }
  host.className = "stack-list";
  state.investigations.forEach(item => {
    const row = el("button", `list-row list-button ${state.selectedInvestigation === item.id ? "selected" : ""}`);
    const main = el("span", "list-row-main");
    main.append(el("b", "", item.title), el("small", "muted", `${item.entity_count || 0} entities · ${item.observation_count || 0} observations · updated ${fmtDate(item.updated_at)}`));
    row.append(main, el("span", "row-chevron", "›"));
    row.addEventListener("click", () => showInvestigation(item.id));
    host.append(row);
  });
}
function fillInvestigationSelects() {
  ["domain-investigation", "ip-investigation"].forEach(id => {
    const select = $(id); const previous = select.value;
    select.replaceChildren(new Option("No investigation (temporary result)", ""));
    state.investigations.forEach(item => select.add(new Option(item.title, item.id)));
    if ([...select.options].some(option => option.value === previous)) select.value = previous;
  });
}
async function showInvestigation(id) {
  try {
    const data = await call("get_investigation", id);
    if (!data) throw new Error("Investigation no longer exists");
    state.selectedInvestigation = id;
    renderInvestigationList();
    $("investigation-detail").hidden = false;
    setText("detail-title", data.title);
    setText("detail-summary", data.summary || "No objective or notes supplied.");
    $("case-metrics").replaceChildren(
      metric("Entities", data.entities.length), metric("Observations", data.observations.length), metric("Relationships", data.relationships.length)
    );
    renderEntityList(data.entities);
    renderRelationshipList(data.relationships, data.entities);
    renderObservationList(data.observations);
    $("export-investigation").onclick = () => downloadJson(`${slug(data.title)}-investigation.json`, data);
    $("delete-investigation").onclick = async () => {
      if (!confirm(`Delete “${data.title}” and all its evidence?`)) return;
      await call("delete_investigation", id);
      state.selectedInvestigation = null;
      $("investigation-detail").hidden = true;
      await loadInvestigations();
      showToast("Investigation deleted", "success");
    };
  } catch (error) { showToast(error.message, "error"); }
}
function metric(label, value) {
  const box = el("div", "case-metric"); box.append(el("small", "muted", label), el("strong", "", value)); return box;
}
function slug(value) { return String(value || "openworld").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "openworld"; }
function renderEntityList(items) {
  const host = $("case-entities"); host.replaceChildren();
  if (!items.length) { host.className = "stack-list empty-state"; host.textContent = "No entities captured. Attach a collection job to this investigation."; return; }
  host.className = "stack-list";
  items.forEach(item => {
    const row = el("div", "evidence-row");
    row.append(el("span", "type-tag", item.entity_type), el("div", "evidence-main", item.value));
    host.append(row);
  });
}
function renderRelationshipList(items, entities) {
  const host = $("case-relationships"); host.replaceChildren();
  if (!items.length) { host.className = "stack-list empty-state"; host.textContent = "No relationships captured."; return; }
  host.className = "stack-list";
  const names = new Map(entities.map(item => [item.id, item.value]));
  items.forEach(item => {
    const row = el("div", "relationship-row");
    row.append(el("span", "", names.get(item.source_entity_id) || "Entity"), el("small", "relationship-type", item.relationship_type), el("span", "", names.get(item.target_entity_id) || "Entity"));
    host.append(row);
  });
}
function renderObservationList(items) {
  const host = $("case-observations"); host.replaceChildren();
  if (!items.length) { host.className = "observation-list empty-state"; host.textContent = "No observations captured."; return; }
  host.className = "observation-list";
  items.forEach(item => {
    const details = document.createElement("details"); details.className = "observation-item";
    const summary = document.createElement("summary");
    summary.append(el("b", "", item.source), el("span", "muted", fmtDate(item.collected_at)));
    details.append(summary);
    const pre = el("pre", "", pretty(item.data)); details.append(pre);
    if (item.source_url) {
      const link = el("a", "source-link", item.source_url); link.href = item.source_url; link.target = "_blank"; link.rel = "noopener noreferrer"; details.append(link);
    }
    host.append(details);
  });
}

// Intelligence task submission
async function submitJob(method, target, investigationId, label) {
  try {
    const job = await call(method, target, investigationId || "");
    state.watchedJobs.add(job.id);
    showToast(`${label} added to the background queue`, "success");
    refreshJobs();
    return job;
  } catch (error) { showToast(error.message, "error"); return null; }
}
$("domain-form").addEventListener("submit", event => {
  event.preventDefault();
  submitJob("start_domain_investigation", $("domain-target").value, $("domain-investigation").value, "Domain investigation");
});
$("domain-links").addEventListener("click", () => {
  submitJob("start_page_links", $("domain-target").value, $("domain-investigation").value, "Page link collection");
});
$("ip-form").addEventListener("submit", event => {
  event.preventDefault();
  submitJob("start_ip_investigation", $("ip-target").value, $("ip-investigation").value, "IP investigation");
});

function renderDomainResult(result, title = "Domain investigation") {
  $("domain-result-panel").hidden = false;
  setText("domain-result-title", title);
  const host = $("domain-result"); host.replaceChildren();
  const certs = result.certificate_transparency || {};
  const dns = result.dns || {};
  const summary = el("div", "metric-strip");
  summary.append(metric("Domain", result.domain), metric("Resolved IPs", (dns.A || []).length + (dns.AAAA || []).length), metric("CT names", certs.name_count || 0), metric("HTTPS", result.https?.status || "Unavailable"));
  host.append(summary);
  const dnsPanel = el("div", "result-section"); dnsPanel.append(el("h4", "", "DNS records"));
  Object.entries(dns).forEach(([record, values]) => {
    const row = el("div", "result-line"); row.append(el("b", "", record), el("span", "", Array.isArray(values) && values.length ? values.join(" · ") : "No records returned")); dnsPanel.append(row);
  });
  host.append(dnsPanel);
  const ctPanel = el("div", "result-section"); ctPanel.append(el("h4", "", "Certificate transparency names"));
  (certs.unique_names || []).slice(0, 500).forEach(name => ctPanel.append(el("div", "mono-line", name)));
  if (!(certs.unique_names || []).length) ctPanel.append(el("p", "muted", "No matching names returned."));
  host.append(ctPanel);
  const rdapPanel = detailsPanel("RDAP registration", result.rdap);
  const httpsPanel = detailsPanel("HTTPS response metadata", result.https);
  const sourcesPanel = detailsPanel("Sources and collection scope", { sources: result.source_urls, scope: result.scope, errors: result.errors });
  host.append(rdapPanel, httpsPanel, sourcesPanel);
}
function detailsPanel(title, data) {
  const details = document.createElement("details"); details.className = "result-details";
  details.append(el("summary", "", title), el("pre", "", pretty(data ?? "Not available")));
  return details;
}
function renderIpResult(result, title = "IP investigation") {
  $("ip-result-panel").hidden = false;
  setText("ip-result-title", title);
  const host = $("ip-result"); host.replaceChildren();
  const rdap = result.rdap || {};
  const metrics = el("div", "metric-strip");
  metrics.append(metric("IP address", result.ip), metric("Version", result.ip_version), metric("Network", rdap.name || "Not published"), metric("Country", rdap.country || "Not published"));
  host.append(metrics);
  host.append(detailsPanel("RDAP network allocation", rdap), detailsPanel("Reverse DNS", result.reverse_dns), detailsPanel("Sources and collection scope", { sources: result.source_urls, scope: result.scope, errors: result.errors }));
}
function downloadJson(filename, data) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a"); anchor.href = url; anchor.download = filename; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Networks / Wi-Fi workstation
$("scan-wifi").addEventListener("click", async () => {
  try {
    const job = await call("start_wifi_scan");
    state.watchedJobs.add(job.id);
    setText("wifi-scan-state", `Scanning · ${job.id.slice(0, 8)}`);
    showToast("Wi-Fi workstation scan started", "success");
    refreshJobs();
  } catch (error) { showToast(error.message, "error"); }
});
document.querySelectorAll("[data-wifi-tab]").forEach(button => button.addEventListener("click", () => selectWifiTab(button.dataset.wifiTab)));
function selectWifiTab(tab) {
  state.activeWifiTab = tab;
  document.querySelectorAll("[data-wifi-tab]").forEach(button => button.classList.toggle("active", button.dataset.wifiTab === tab));
  document.querySelectorAll(".wifi-tab").forEach(panel => { panel.hidden = panel.id !== `wifi-${tab}`; });
}
async function loadLatestWifi() {
  if (state.wifi) return;
  try {
    const jobs = await call("list_jobs", 100);
    const latest = jobs.find(job => job.kind === "wifi.scan" && job.status === "completed" && job.result);
    if (latest) renderWifi(latest.result);
    else setText("wifi-scan-state", "Not scanned in this session");
  } catch (error) { showToast(error.message, "error"); }
}
function renderWifi(data) {
  state.wifi = data;
  setText("wifi-scan-state", `Last scan · ${fmtDate(data.collected_at)}`);
  $("wifi-summary").replaceChildren(
    metric("Access points", data.access_point_count || 0),
    metric("SSID groups", data.network_count || 0),
    metric("Wireless interfaces", (data.interfaces || []).length),
    metric("Saved profile names", data.saved_profile_count || 0)
  );
  const apRows = $("wifi-ap-rows"); apRows.replaceChildren();
  const aps = [];
  (data.nearby_networks || []).forEach(network => (network.access_points || []).forEach(ap => aps.push({ network, ap })));
  if (!aps.length) apRows.append(emptyRow(9, "No access points returned. Confirm Wi-Fi is enabled and Windows WLAN AutoConfig is running."));
  aps.sort((a, b) => (Number(b.ap.signal_percent) || 0) - (Number(a.ap.signal_percent) || 0));
  aps.forEach(({ network, ap }) => {
    const row = document.createElement("tr");
    addCell(row, network.ssid || "(Hidden)"); addCell(row, ap.bssid, "mono-cell");
    const signal = el("span", `signal-value ${(ap.signal_percent || 0) >= 70 ? "signal-strong" : (ap.signal_percent || 0) >= 40 ? "signal-medium" : "signal-weak"}`, ap.signal_percent === null ? "—" : `${ap.signal_percent}%`);
    const signalCell = document.createElement("td"); signalCell.append(signal); row.append(signalCell);
    addCell(row, ap.radio_type); addCell(row, ap.channel); addCell(row, ap.band);
    addCell(row, network.authentication); addCell(row, network.encryption);
    addCell(row, [ap.basic_rates, ap.other_rates].filter(Boolean).join(" / "));
    apRows.append(row);
  });
  const channelHost = $("channel-summary"); channelHost.replaceChildren();
  if ((data.channel_summary || []).length) data.channel_summary.forEach(item => channelHost.append(el("span", "chip", `${item.channel} · ${item.access_points} AP`)));
  else channelHost.append(el("span", "muted", "No channel information returned."));

  const interfaces = $("wifi-current-interfaces"); interfaces.replaceChildren();
  if ((data.interfaces || []).length) data.interfaces.forEach(item => {
    const card = el("article", "connection-card");
    const heading = item.Name || item["Name"] || "Wireless interface";
    card.append(el("h4", "", heading));
    const fields = ["State", "Description", "GUID", "Physical address", "SSID", "BSSID", "Network type", "Radio type", "Authentication", "Cipher", "Connection mode", "Channel", "Receive rate (Mbps)", "Transmit rate (Mbps)", "Signal"];
    const grid = el("div", "key-value-grid");
    fields.forEach(field => { if (item[field]) { grid.append(el("b", "", field), el("span", "", item[field])); } });
    if (!grid.childNodes.length) grid.append(el("span", "muted", pretty(item)));
    card.append(grid); interfaces.append(card);
  }); else interfaces.append(el("div", "empty-state", "No active Wi-Fi interface details were returned."));

  const profiles = $("wifi-profiles"); profiles.replaceChildren();
  if ((data.saved_profile_names || []).length) data.saved_profile_names.forEach(name => profiles.append(el("span", "chip", name)));
  else profiles.append(el("span", "muted", "No saved Wi-Fi profile names returned."));

  const adapterRows = $("wifi-adapter-rows"); adapterRows.replaceChildren();
  const adapters = data.adapters || [];
  if (!adapters.length) adapterRows.append(emptyRow(7, "PowerShell did not return adapter details. See the raw IP configuration for fallback information."));
  adapters.forEach(adapter => {
    const row = document.createElement("tr");
    addCell(row, adapter.Name); addCell(row, adapter.InterfaceDescription); addCell(row, adapter.Status);
    addCell(row, adapter.MacAddress, "mono-cell"); addCell(row, adapter.LinkSpeed); addCell(row, adapter.MediaType || adapter.PhysicalMediaType);
    addCell(row, adapter.DriverVersion || adapter.DriverInformation);
    adapterRows.append(row);
  });
  setRaw("wifi-ip-config", data.ip_configuration);
  setRaw("dns-server-config", data.dns_server_configuration);
  setRaw("windows-connection-profiles", data.windows_connection_profiles);
  setRaw("adapter-advanced-properties", data.adapter_advanced_properties);
  setRaw("wlan-driver-raw", data.wlan_driver_details_raw);
  setRaw("wlan-capabilities-raw", data.wlan_capabilities_raw);
  setRaw("wlan-settings-raw", data.wlan_settings_raw);
  setRaw("wlan-filters-raw", data.wlan_filters_raw);
  setRaw("ipv4-config-raw", data.ipv4_interface_configuration_raw);
  setRaw("ipconfig-raw", data.ipconfig_all_raw);
  setRaw("routes-raw", data.routes_ipv4_raw);
  setRaw("routes6-raw", data.routes_ipv6_raw);
  setRaw("arp-raw", { parsed_neighbors: data.arp_neighbors || [], raw: data.arp_raw || "" });
  setRaw("ipv6-neighbors-raw", data.ipv6_neighbors);

  const errors = $("wifi-errors"); errors.replaceChildren();
  if ((data.errors || []).length) {
    errors.hidden = false; errors.append(el("strong", "", "Some information sources were unavailable"));
    data.errors.forEach(item => errors.append(el("p", "", `${item.source}: ${item.error}`)));
  } else errors.hidden = true;
  if (data.band_note) setText("wifi-notes", `${data.privacy_note || ""} ${data.band_note}`);
}

// Job manager
$("refresh-jobs").addEventListener("click", refreshJobs);
$("close-job-detail").addEventListener("click", () => { $("job-detail").hidden = true; });
async function refreshJobs() {
  try {
    const jobs = await call("list_jobs", 100);
    state.jobs = jobs;
    const active = jobs.filter(job => ["queued", "running"].includes(job.status)).length;
    setText("running-count", active);
    setText("jobs-count", `${jobs.length} jobs`);
    renderJobs(jobs);
    for (const job of jobs) {
      if (state.watchedJobs.has(job.id) && ["completed", "failed", "cancelled"].includes(job.status) && !state.processedJobs.has(job.id)) {
        state.processedJobs.add(job.id);
        await processCompletedJob(job);
      }
    }
  } catch (error) { showToast(error.message, "error"); }
}
function renderJobs(jobs) {
  const host = $("jobs-list"); host.replaceChildren();
  if (!jobs.length) { host.className = "jobs-list empty-state"; host.textContent = "No jobs have been submitted."; return; }
  host.className = "jobs-list";
  jobs.forEach(job => {
    const card = el("article", "job-card");
    const top = el("div", "job-card-top");
    const left = el("div", "job-card-title"); left.append(el("b", "", jobTitle(job.kind)), el("small", "muted", `${job.id.slice(0, 8)} · ${fmtDate(job.created_at)}`));
    top.append(left, el("span", `status-pill ${statusClass(job.status)}`, job.status));
    const message = el("p", "job-message", job.message || "");
    const progress = el("div", "progress-track"); const bar = el("span", "progress-bar"); bar.style.width = `${Math.max(0, Math.min(100, Number(job.progress) || 0))}%`; progress.append(bar);
    const footer = el("div", "job-card-footer");
    footer.append(el("small", "muted", `${Math.round(job.progress || 0)}% · ${job.worker || "worker"}`));
    const actions = el("div", "button-row");
    const details = el("button", "button subtle small", "Details"); details.addEventListener("click", () => openJobDetail(job.id)); actions.append(details);
    if (["queued", "running"].includes(job.status)) {
      const cancel = el("button", "button danger-ghost small", "Cancel");
      cancel.addEventListener("click", async () => { try { await call("cancel_job", job.id); showToast("Cancellation requested", "info"); refreshJobs(); } catch (error) { showToast(error.message, "error"); } });
      actions.append(cancel);
    }
    footer.append(actions);
    card.append(top, message, progress, footer);
    if (job.error) card.append(el("p", "job-error", job.error));
    host.append(card);
  });
}
async function openJobDetail(id) {
  try {
    const job = await call("get_job", id);
    if (!job) throw new Error("Job not found");
    $("job-detail").hidden = false;
    setText("job-detail-title", `${jobTitle(job.kind)} · ${job.status}`);
    setRaw("job-detail-output", job.result || { payload: job.payload, message: job.message, error: job.error, created_at: job.created_at, started_at: job.started_at, finished_at: job.finished_at });
    showView("jobs");
    $("job-detail").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) { showToast(error.message, "error"); }
}
async function processCompletedJob(job) {
  if (job.status === "completed" && job.result) {
    if (job.kind === "wifi.scan") { renderWifi(job.result); showToast("Wi-Fi workstation scan completed", "success"); }
    if (job.kind === "domain.investigate") renderDomainResult(job.result);
    if (job.kind === "ip.investigate") renderIpResult(job.result);
    if (job.kind === "page.links") {
      $("domain-result-panel").hidden = false;
      setText("domain-result-title", `Page links · ${job.result.domain || ""}`);
      const host = $("domain-result"); host.replaceChildren();
      host.append(el("p", "muted", `Page title: ${job.result.title || "Untitled"} · ${job.result.links?.length || 0} links`));
      (job.result.links || []).slice(0, 1000).forEach(item => {
        const row = el("div", "result-line");
        row.append(el("span", "", item.text || "(no anchor text)"));
        const link = el("a", "source-link", item.href); link.href = item.href; link.target = "_blank"; link.rel = "noopener noreferrer"; row.append(link); host.append(row);
      });
    }
    if (job.kind === "data.correlate") showToast("Data correlation completed", "success");
  } else if (job.status === "failed") showToast(`${jobTitle(job.kind)} failed: ${job.error || "Unknown error"}`, "error");
  else if (job.status === "cancelled") showToast(`${jobTitle(job.kind)} cancelled`, "info");
  refreshDashboard();
}

// Retained network diagnostics from the original OpenWorld build.
$("diagnostic-form").addEventListener("submit", event => event.preventDefault());
document.querySelectorAll("[data-diagnostic]").forEach(button => button.addEventListener("click", async () => {
  const tool = button.dataset.diagnostic;
  const target = $("diagnostic-target").value.trim();
  if (!target) { $("diagnostic-target").focus(); return; }
  if (tool === "page") {
    const job = await submitJob("start_page_links", target, "", "Page link collection");
    if (job) showView("jobs");
    return;
  }
  const labels = { dns: "DNS lookup", whois: "RDAP / WHOIS", headers: "HTTPS headers", ping: "Ping", nslookup: "NSLookup", tracert: "Traceroute" };
  const card = el("article", "panel diagnostic-result");
  card.append(el("div", "diagnostic-result-title", `${labels[tool]} · ${target}`));
  const output = el("pre", "", "Working…"); card.append(output);
  $("diagnostic-results").prepend(card);
  try {
    const value = ["ping", "nslookup", "tracert"].includes(tool)
      ? await call("command", tool, target)
      : await call(tool, target);
    output.textContent = typeof value === "string" ? value : pretty(value);
  } catch (error) { output.textContent = `Failed: ${error.message}`; }
}));

// Runtime requirements and repository version
async function loadRequirements() {
  try {
    const items = await call("requirements"); const host = $("requirement-rows"); host.replaceChildren();
    items.forEach(item => {
      const row = document.createElement("tr"); addCell(row, item.name); addCell(row, item.use);
      addCell(row, item.found ? `Available · ${item.found}` : "Not detected", item.found ? "table-good" : "table-warn"); addCell(row, item.found ? "—" : item.fix);
      host.append(row);
    });
  } catch (error) { showToast(error.message, "error"); }
}
$("recheck-requirements").addEventListener("click", loadRequirements);
$("check-version").addEventListener("click", async () => {
  setRaw("version-output", "Checking GitHub repository…");
  try {
    const version = await call("version"); setRaw("version-output", version);
  } catch (error) { setRaw("version-output", { error: error.message }); }
});

function initialize() {
  state.api = window.pywebview?.api || null;
  if (!state.api) return;
  call("app_info").then(info => setText("app-version", `OpenWorld ${info.version}`)).catch(() => {});
  refreshDashboard();
  loadInvestigations();
  loadRequirements();
  refreshJobs();
  // Polling is lightweight: the UI requests status only; work runs in Python worker pools.
  setInterval(() => {
    refreshJobs();
    if (!$("dashboard").hidden) refreshDashboard();
  }, 1800);
}

setInterval(() => { const now = new Date(); setText("clock", now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })); }, 1000);
window.addEventListener("pywebviewready", initialize);
// Useful when the interface is launched in a browser for static layout review.
if (window.pywebview?.api) initialize();
