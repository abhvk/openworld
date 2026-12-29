let sqliAnalysis = null;
let activeSqliJob = null;
let lastSqliEventId = 0;
let sqliBusy = false;

function normalizeSqliUrl(raw) {
  const normalized = normalizeHandoffUrl(raw);
  const url = new URL(normalized);
  if (url.hash) throw new Error("Remove the URL fragment; it is not sent to the server.");
  if (url.href.length > 2048) throw new Error("The SQLi endpoint URL must be 2048 characters or fewer.");
  return url.href;
}

function sqliLog(message, timestamp) {
  const log = $("sqli-log");
  if (!log) return;
  const stamp = timestamp ? new Date(timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();
  const clean = String(message ?? "").replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, " ");
  const lines = (log.textContent + (log.textContent ? "\n" : "") + "[" + stamp + "] " + clean).split("\n");
  log.textContent = lines.slice(-300).join("\n");
  log.scrollTop = log.scrollHeight;
}

function selectedSqliFields() {
  return [...$("sqli-field-rows").querySelectorAll("input[type=checkbox]:checked")]
    .map(input => ({
      form_index: Number(input.dataset.formIndex),
      field_index: Number(input.dataset.fieldIndex)
    }));
}

function updateSqliControls() {
  const url = $("sqli-url").value.trim();
  const loadedUrl = sqliAnalysis?.url || "";
  const pageMatches = Boolean(url && loadedUrl && (() => {
    try {
      const a = new URL(normalizeSqliUrl(url));
      const b = new URL(loadedUrl);
      return a.origin === b.origin && a.pathname === b.pathname && a.search === b.search;
    } catch { return false; }
  })());
  $("sqli-run").disabled =
    !pageMatches || !$("sqli-authorized").checked || sqliBusy || Boolean(activeSqliJob);
}

function renderSqliDiscovery(discoveries) {
  const host = $("sqli-discovery-rows");
  if (!host) return;
  const rows = discoveries.map(item => {
    const tr = document.createElement("tr");
    const source = tr.insertCell();
    source.textContent = (item.sources || []).join(", ");
    const method = tr.insertCell();
    method.textContent = item.method || "";
    const endpoint = tr.insertCell();
    endpoint.textContent = item.endpoint || "";
    endpoint.title = item.endpoint || "";
    const parameters = tr.insertCell();
    parameters.textContent = (item.parameters || []).map(parameter =>
      parameter.name + (parameter.sensitive ? " · excluded" : "")
    ).join(", ") || "—";
    const assessment = tr.insertCell();
    assessment.textContent = item.reason || (item.eligible ? "Eligible GET input" : "Inventory only");
    assessment.className = item.eligible ? "ok" : "muted";
    const action = tr.insertCell();

    if (Array.isArray(item.eligible_fields) && item.eligible_fields.length) {
      const selectButton = document.createElement("button");
      selectButton.type = "button";
      selectButton.textContent = "Select form fields";
      selectButton.onclick = () => {
        const firstForm = item.eligible_fields[0]?.form_index;
        const selected = item.eligible_fields.filter(field => field.form_index === firstForm).slice(0, 5);
        $("sqli-field-rows").querySelectorAll('input[type="checkbox"]').forEach(input => {
          input.checked = selected.some(field =>
            Number(input.dataset.formIndex) === Number(field.form_index) &&
            Number(input.dataset.fieldIndex) === Number(field.field_index)
          );
        });
        updateSqliSelectionLabel();
        $("sqli-field-rows").scrollIntoView({ behavior: "smooth", block: "nearest" });
      };
      action.append(selectButton);
    } else if (item.candidate_url) {
      const inspectButton = document.createElement("button");
      inspectButton.type = "button";
      inspectButton.textContent = "Inspect endpoint";
      inspectButton.onclick = async () => {
        $("sqli-field-rows").querySelectorAll('input[type="checkbox"]').forEach(input => {
          input.checked = false;
        });
        $("sqli-url").value = item.candidate_url;
        updateSqliSelectionLabel();
        await loadSqliPage();
      };
      action.append(inspectButton);
    } else {
      action.textContent = "—";
    }
    return tr;
  });
  host.replaceChildren(...rows);
  $("sqli-discovery-note").textContent = discoveries.length
    ? discoveries.length + " same-origin endpoint(s) discovered from the page URL, links, forms and observed document/API requests. Parameter values are discarded; sensitive names are excluded from GET candidates. Discovery sends no test variations."
    : "No query parameters or additional same-origin request parameters were found. Discovery is passive and does not send test requests.";
}

function renderSqliInventory(analysis) {
  sqliAnalysis = analysis || null;
  const counts = analysis?.counts || {};
  $("sqli-form-count").textContent = String(counts.forms || 0);
  $("sqli-input-count").textContent = String(counts.inputs || 0);
  $("sqli-visible-count").textContent = String(counts.visible_inputs || 0);
  $("sqli-hidden-count").textContent = String(counts.hidden_inputs || 0);
  $("sqli-testable-count").textContent = String(counts.testable_get_fields || 0);
  const discoveries = Array.isArray(analysis?.discovered_parameters) ? analysis.discovered_parameters : [];
  $("sqli-discovered-endpoint-count").textContent = String(discoveries.length);
  $("sqli-discovered-param-count").textContent = String(
    discoveries.reduce((total, item) => total + Number(item.parameter_count || 0), 0)
  );
  renderSqliDiscovery(discoveries);

  const forms = Array.isArray(analysis?.forms_detail) ? analysis.forms_detail : [];
  $("sqli-form-rows").replaceChildren(...forms.map(form => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = String(form.index + 1);
    tr.insertCell().textContent = form.method;
    tr.insertCell().textContent = String(form.fields.length);
    const action = tr.insertCell();
    action.textContent = (form.action_display || form.action) + (
      form.safe_get_candidate
        ? " · eligible same-origin GET"
        : form.method !== "GET"
          ? " · inventory only (not GET)"
          : !form.same_origin
            ? " · cross-origin (inventory only)"
            : " · hidden-token constraint (inventory only)"
    );
    action.title = action.textContent;
    return tr;
  }));

  const rows = [];
  for (const form of forms) {
    for (const field of form.fields || []) {
      const tr = document.createElement("tr");
      const choose = tr.insertCell();
      if (field.testable) {
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.formIndex = String(form.index);
        checkbox.dataset.fieldIndex = String(field.field_index);
        checkbox.addEventListener("change", enforceSqliSelection);
        choose.append(checkbox);
      } else {
        choose.textContent = "—";
      }
      tr.insertCell().textContent = String(form.index + 1);
      const label = field.label || field.name || field.id || field.placeholder || "(unnamed)";
      const name = tr.insertCell();
      name.textContent = label;
      name.title = [field.name && "name=" + field.name, field.id && "id=" + field.id].filter(Boolean).join(" · ");
      tr.insertCell().textContent = field.type || field.tag;
      const visibility = tr.insertCell();
      visibility.textContent = field.visible ? "Visible" : "Hidden";
      visibility.className = field.visible ? "ok" : "muted";
      tr.insertCell().textContent = field.test_note || "Inventory only";
      rows.push(tr);
    }
  }
  $("sqli-field-rows").replaceChildren(...rows);
  $("sqli-field-note").textContent = forms.length
    ? "Field values are not read. Select up to five visible, named inputs from one same-origin GET form. Neutral placeholders are used for selected fields. POST forms and hidden token-like fields remain inspection-only."
    : "No forms were detected. Query parameters in the page URL can still be tested; otherwise the test will be baseline-only.";
  updateSqliSelectionLabel();
  updateSqliControls();
}

function enforceSqliSelection(event) {
  const selected = selectedSqliFields();
  const changed = event?.target;
  if (selected.length > 5 && changed) {
    changed.checked = false;
  }
  const remaining = selectedSqliFields();
  const forms = new Set(remaining.map(item => item.form_index));
  if (forms.size > 1 && changed) {
    changed.checked = false;
  }
  updateSqliSelectionLabel();
}

function updateSqliSelectionLabel() {
  const selected = selectedSqliFields();
  $("sqli-selected-count").textContent =
    selected.length + " GET-form field(s) selected · max 5 · one form per scan";
  if (selected.length) {
    $("sqli-field-note").textContent =
      "Selected fields will use neutral placeholders, not current page values. Only this same-origin GET form is scanned.";
  }
  updateSqliControls();
}

async function loadSqliPage() {
  if (sqliBusy || activeSqliJob) return;
  const raw = $("sqli-url").value.trim();
  if (!raw) return $("sqli-url").focus();
  let url;
  try {
    url = normalizeSqliUrl(raw);
  } catch (error) {
    $("sqli-browser-status").textContent = error.message;
    return;
  }
  sqliBusy = true;
  $("sqli-load").disabled = true;
  $("sqli-run").disabled = true;
  $("sqli-browser-status").textContent = "Inspecting page controls...";
  $("sqli-field-note").textContent = "Waiting for page inventory...";
  $("sqli-url").value = url;
  try {
    const snapshot = await window.pywebview.api.prepare_sqli(url);
    $("sqli-browser-status").textContent = "Inspected · " + (snapshot.title || snapshot.url);
    renderSqliInventory(snapshot.analysis);
    sqliLog(
      "Loaded page for inspection: " + snapshot.url +
      " · " + (snapshot.analysis?.counts?.forms || 0) + " form(s), " +
      (snapshot.analysis?.counts?.inputs || 0) + " input(s), " +
      (snapshot.analysis?.counts?.discovered_endpoints || 0) + " discovered endpoint(s)."
    );
  } catch (error) {
    sqliAnalysis = null;
    $("sqli-browser-status").textContent = "Could not load page: " + error.message;
    $("sqli-field-note").textContent = "Page inspection failed. Check the URL and the isolated Chromium inspector runtime.";
    updateSqliControls();
  } finally {
    sqliBusy = false;
    $("sqli-load").disabled = false;
    updateSqliControls();
  }
}

function renderSqliResult(raw) {
  let data;
  try { data = JSON.parse(raw); }
  catch { throw new Error("The scanner returned unreadable results."); }
  const findings = Array.isArray(data.findings) ? data.findings : [];
  const observations = Array.isArray(data.observations) ? data.observations : [];
  const baseline = data.baseline || {};
  const baselineLabel = baseline.stable === true ? "Stable" :
    baseline.stable === false ? "Unstable · boolean conclusions suppressed" :
      "Baseline-only · no active parameters selected";
  $("sqli-baseline-state").textContent = baselineLabel +
    " · " + (baseline.samples || 0) + " baseline sample(s)" +
    (baseline.similarity == null ? "" : " · normalized similarity " + Math.round(baseline.similarity * 100) + "%") +
    " · response content is normalized for common token and timestamp changes.";
  $("sqli-baseline-state").className = baseline.stable === true ? "browser-note ok" :
    baseline.stable === false ? "browser-note missing" : "browser-note";
  $("sqli-summary").textContent =
    (data.status === "potential_indicators" ? "Potential indicators found" :
      data.status === "cancelled" ? "Scan cancelled" : "No indicators observed") +
    " · " + (data.parameters_tested || 0) + " parameter(s) tested · " +
    (data.requests_planned_max || 0) + " maximum requests · baseline " +
    (baseline.stable === true ? "stable" : baseline.stable === false ? "unstable" : "baseline-only");
  $("sqli-tested-count").textContent = String(data.parameters_tested || 0);
  $("sqli-request-count").textContent = String(data.requests_planned_max || 0);
  const comparisons = Array.isArray(data.comparisons) ? data.comparisons : [];
  const percent = value => value == null ? "—" : Math.round(Number(value) * 100) + "%";
  $("sqli-comparisons").replaceChildren(...comparisons.map(item => {
    const tr = document.createElement("tr");
    const status = item.baseline_stable ? "Stable" : "Unstable";
    const metadata = [
      item.true_status_match === false || item.false_status_match === false ? "status changed" : "status matched",
      item.content_type_match ? "type matched" : "type changed",
      item.responses_complete ? "" : "truncated"
    ].filter(Boolean).join(" · ");
    [
      item.parameter,
      status,
      percent(item.quote_similarity),
      percent(item.true_similarity),
      percent(item.false_similarity),
      metadata
    ].forEach(value => {
      const td = document.createElement("td");
      td.textContent = String(value || "—");
      tr.append(td);
    });
    tr.cells[1].className = item.baseline_stable ? "ok" : "missing";
    return tr;
  }));
  $("sqli-findings").replaceChildren(...findings.map(item => {
    const tr = document.createElement("tr");
    const verification = item.verification || {};
    const verificationLabel = verification.state === "verified_indicator"
      ? "Verified indicator · " + (verification.samples || 0) + " samples"
      : verification.state === "inconclusive"
        ? "Inconclusive · " + (verification.samples || 0) + " sample(s)"
        : "Not repeated";
    [item.parameter, item.type, item.severity, item.confidence, verificationLabel, item.evidence].forEach(value => {
      const td = document.createElement("td");
      td.textContent = String(value || "");
      tr.append(td);
    });
    if (item.severity === "High") tr.cells[2].className = "missing";
    if (verification.state === "verified_indicator") tr.cells[4].className = "ok";
    else if (verification.state === "inconclusive") tr.cells[4].className = "missing";
    return tr;
  }));
  $("sqli-observations").textContent = observations.join("\n") || "No additional observations.";
  $("sqli-limitations").textContent =
    data.limitations || "Results require manual verification; no indicators does not prove security.";
}

$("sqli-url").addEventListener("input", updateSqliControls);
$("sqli-authorized").onchange = updateSqliControls;
$("sqli-load").onclick = loadSqliPage;
$("sqli-open-browser").onclick = () => window.openBrowserUrl($("sqli-url").value);
$("sqli-send-lookup").onclick = () => {
  $("target").value = $("sqli-url").value;
  updateLookupBreakdown();
  show("lookup");
};

$("sqli-run").onclick = async () => {
  if (sqliBusy || activeSqliJob) return;
  const url = $("sqli-url").value.trim();
  if (!url) return $("sqli-url").focus();
  if (!$("sqli-authorized").checked) {
    $("sqli-job-status").textContent = "Confirm authorization before starting a test.";
    return;
  }
  if (!sqliAnalysis || !(() => {
    try {
      const a = new URL(normalizeSqliUrl(url));
      const b = new URL(sqliAnalysis.url);
      return a.origin === b.origin && a.pathname === b.pathname && a.search === b.search;
    } catch { return false; }
  })()) {
    await loadSqliPage();
    if (!sqliAnalysis) return;
  }

  const chosen = selectedSqliFields();
  const query = new URL(url).search;
  if (chosen.length && query) {
    $("sqli-job-status").textContent = "Choose URL query testing or GET-form fields, not both.";
    return;
  }
  if (chosen.length > 5) return;
  sqliBusy = true;
  $("sqli-run").disabled = true;
  $("sqli-load").disabled = true;
  $("sqli-cancel").hidden = true;
  $("sqli-log").textContent = "";
  $("sqli-findings").replaceChildren();
  $("sqli-comparisons").replaceChildren();
  $("sqli-baseline-state").textContent = "Collecting a baseline response...";
  $("sqli-baseline-state").className = "browser-note";
  $("sqli-summary").textContent = "Test running...";
  $("sqli-observations").textContent = "Waiting for assessment results.";
  $("sqli-state").textContent = "SUBMITTING";
  $("sqli-tested-count").textContent = "0";
  $("sqli-request-count").textContent = "—";
  lastSqliEventId = 0;
  sqliLog("Submitting one bounded endpoint plan. Selected GET fields: " + chosen.length + ".");
  if (!query && !chosen.length) {
    sqliLog("No query parameters or eligible GET fields selected; baseline-only inspection will be performed.");
  }
  try {
    const job = await window.pywebview.api.submit_sqli(
      url, true, Number($("case").value) || 0, chosen
    );
    activeSqliJob = job.id;
    $("sqli-cancel").hidden = false;
    $("sqli-cancel").disabled = false;
    $("sqli-job-status").textContent = "Queued";
    while (true) {
      const current = await window.pywebview.api.job_status(job.id);
      if (!current) throw new Error("The background job could not be found.");
      $("sqli-job-status").textContent =
        (current.interrupted ? "INTERRUPTED" : current.status.toUpperCase()) + " · " + current.progress + "%";
      $("sqli-current-step").textContent = current.status.toUpperCase();
      for (const event of (current.events || [])) {
        if (Number(event.id) > lastSqliEventId) {
          sqliLog(event.message || event.status, event.created_at);
          lastSqliEventId = Number(event.id);
        }
      }
      $("sqli-state").textContent = current.interrupted ? "INTERRUPTED" : current.status.toUpperCase();
      if (current.status === "completed") {
        renderSqliResult(current.output || "{}");
        sqliLog("Assessment completed. Verify all indicators manually.");
        break;
      }
      if (current.status === "failed") {
        sqliLog("ERROR: " + (current.error || "The test failed."));
        $("sqli-job-status").textContent = "Test failed: " + (current.error || "Unknown error");
        break;
      }
      if (current.status === "cancelled") {
        sqliLog(current.interrupted
          ? "The application session was interrupted. Resume is available in Background processes."
          : "Test cancelled.");
        $("sqli-job-status").textContent = current.interrupted
          ? "Interrupted · use Background processes to resume"
          : "Test cancelled.";
        break;
      }
      if (current.status === "cancelling") $("sqli-cancel").disabled = true;
      await new Promise(resolve => setTimeout(resolve, 650));
    }
  } catch (error) {
    sqliLog("ERROR: " + error.message);
    $("sqli-job-status").textContent = "Test failed: " + error.message;
  } finally {
    activeSqliJob = null;
    sqliBusy = false;
    $("sqli-cancel").hidden = true;
    $("sqli-cancel").disabled = false;
    $("sqli-load").disabled = false;
    updateSqliControls();
  }
};

$("sqli-cancel").onclick = async () => {
  if (!activeSqliJob) return;
  $("sqli-cancel").disabled = true;
  try {
    await window.pywebview.api.cancel_job(activeSqliJob);
    $("sqli-job-status").textContent = "Cancellation requested...";
    sqliLog("Cancellation requested; the current HTTP request may finish before stopping.");
  } catch (error) {
    $("sqli-job-status").textContent = "Could not cancel: " + error.message;
  }
};
