
let currentChangeSnapshot = null;

function changeAppendCell(row, value, className = "") {
  const cell = document.createElement("td");
  cell.textContent = String(value ?? "—");
  if (className) cell.className = className;
  row.append(cell);
  return cell;
}

function changeButton(label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "case-open-url";
  button.textContent = label;
  button.onclick = handler;
  return button;
}

function changeTypeLabel(value) {
  return ({
    added: "Newly observed",
    changed: "Modified",
    not_observed: "No longer observed"
  })[value] || value || "—";
}

function changeValuePreview(value) {
  const text = String(value || "");
  if (!text) return "—";
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed === "object") {
      if (parsed.url) {
        return [
          parsed.status ? "HTTP " + parsed.status : "",
          parsed.title || "",
          parsed.text_sha256 ? "Text " + parsed.text_sha256.slice(0, 12) : "",
          parsed.link_count !== undefined ? parsed.link_count + " links" : ""
        ].filter(Boolean).join(" · ");
      }
      return JSON.stringify(parsed);
    }
  } catch {}
  return text.length > 170 ? text.slice(0, 169) + "…" : text;
}

function renderChangeHistory() {
  const data = currentChangeSnapshot || { changes: [] };
  const changes = Array.isArray(data.changes) ? data.changes : [];
  $("change-kpi-total").textContent = changes.length.toLocaleString();
  $("change-kpi-added").textContent = changes.filter(item => item.change_type === "added").length.toLocaleString();
  $("change-kpi-modified").textContent = changes.filter(item => item.change_type === "changed").length.toLocaleString();
  $("change-kpi-unobserved").textContent = changes.filter(item => item.change_type === "not_observed").length.toLocaleString();

  const priorCategory = $("change-category").value;
  const categories = [...new Set(changes.map(item => item.category).filter(Boolean))].sort();
  $("change-category").replaceChildren(
    new Option("All categories", ""),
    ...categories.map(value => new Option(value, value))
  );
  $("change-category").value = categories.includes(priorCategory) ? priorCategory : "";

  const q = ($("change-search").value || "").trim().toLocaleLowerCase();
  const category = $("change-category").value;
  const type = $("change-type").value;
  const from = $("change-from").value;
  const to = $("change-to").value;
  const filtered = changes.filter(item => {
    const haystack = [
      item.source_tool, item.target, item.category, item.change_type, item.item_key,
      item.previous_value, item.current_value, item.previous_evidence_ref, item.current_evidence_ref
    ].join(" ").toLocaleLowerCase();
    const date = String(item.detected_at || "").slice(0, 10);
    return (!q || haystack.includes(q)) &&
      (!category || item.category === category) &&
      (!type || item.change_type === type) &&
      (!from || date >= from) &&
      (!to || date <= to);
  });

  $("change-summary").textContent =
    filtered.length + " of " + changes.length + " change record(s)" +
    (changes.length ? " · only successive successful snapshots are compared" : "");
  const body = $("change-rows");
  body.replaceChildren();
  if (!filtered.length) {
    const row = document.createElement("tr");
    const cell = changeAppendCell(
      row,
      changes.length
        ? "No change records match these filters."
        : "No changes recorded yet. Collect the same source again to establish a second snapshot for comparison.",
      "table-empty"
    );
    cell.colSpan = 9;
    body.append(row);
    return;
  }

  filtered.forEach(item => {
    const row = document.createElement("tr");
    changeAppendCell(row, item.detected_at || "—");
    changeAppendCell(row, item.target, "case-url-cell");
    changeAppendCell(row, item.category);
    const change = changeAppendCell(row, changeTypeLabel(item.change_type));
    change.className = "change-state " + item.change_type;
    changeAppendCell(row, item.item_key, "case-url-cell");
    changeAppendCell(row, changeValuePreview(item.previous_value), "change-value-cell");
    changeAppendCell(row, changeValuePreview(item.current_value), "change-value-cell");
    const evidence = document.createElement("td");
    evidence.textContent = (item.previous_evidence_ref || "Baseline unavailable") +
      " → " + (item.current_evidence_ref || "—");
    evidence.className = "mono";
    row.append(evidence);
    const action = document.createElement("td");
    action.append(changeButton("Compare", () => compareChangeSnapshots(item)));
    row.append(action);
    body.append(row);
  });
}

function formatSnapshotText(item) {
  let content = String(item.content || "");
  try {
    const parsed = JSON.parse(content);
    content = JSON.stringify(parsed, null, 2);
  } catch {}
  return content || "(Empty evidence snapshot)";
}

function renderSnapshotPanel(prefix, item) {
  $(prefix + "-title").textContent = item
    ? (item.ref + " · " + item.source_tool + " · " + item.integrity.toUpperCase())
    : "No previous snapshot";
  $(prefix + "-meta").textContent = item
    ? [
        "Target: " + item.target,
        "Collected: " + item.collected_at,
        "SHA-256: " + item.sha256,
        item.truncated ? "Preview truncated to 4 MiB." : "Complete stored snapshot preview."
      ].join("\n")
    : "This is the first available snapshot for this comparison.";
  $(prefix + "-content").textContent = item
    ? formatSnapshotText(item)
    : "(No previous evidence record)";
}

async function compareChangeSnapshots(change) {
  const caseId = Number($("case").value) || 0;
  if (!caseId) return;
  const panel = $("change-compare");
  panel.hidden = false;
  $("change-compare-title").textContent =
    change.category + " · " + changeTypeLabel(change.change_type) + " · " + change.item_key;
  $("change-compare-note").textContent =
    change.note + " Target: " + change.target +
    " · Detected: " + change.detected_at;
  $("change-before-title").textContent = change.previous_evidence_ref || "Previous snapshot";
  $("change-after-title").textContent = change.current_evidence_ref || "Current snapshot";
  renderSnapshotPanel("change-before", null);
  renderSnapshotPanel("change-after", null);
  try {
    const [before, after] = await Promise.all([
      change.previous_evidence_id
        ? window.pywebview.api.evidence_detail(caseId, change.previous_evidence_id)
        : Promise.resolve(null),
      window.pywebview.api.evidence_detail(caseId, change.current_evidence_id)
    ]);
    renderSnapshotPanel("change-before", before);
    renderSnapshotPanel("change-after", after);
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    $("change-compare-note").textContent += " · Could not load both snapshots: " + error.message;
  }
}

async function loadChangeHistory() {
  const caseId = Number($("case").value) || 0;
  $("change-case-status").textContent = caseId ? "Loading active case..." : "Choose an active case.";
  $("change-compare").hidden = true;
  currentChangeSnapshot = caseId
    ? await window.pywebview.api.case(caseId)
    : { changes: [] };
  $("change-case-status").textContent = caseId
    ? $("case").selectedOptions[0]?.textContent || ("Case " + caseId)
    : "Choose or create a case in the left sidebar.";
  renderChangeHistory();
}
window.loadChangeHistory = loadChangeHistory;

["change-search", "change-category", "change-type", "change-from", "change-to"].forEach(id => {
  $(id).addEventListener(id === "change-search" ? "input" : "change", renderChangeHistory);
});
$("change-reset").onclick = () => {
  $("change-search").value = "";
  $("change-category").value = "";
  $("change-type").value = "";
  $("change-from").value = "";
  $("change-to").value = "";
  renderChangeHistory();
};
$("change-compare-close").onclick = () => { $("change-compare").hidden = true; };
