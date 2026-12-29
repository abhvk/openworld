const api = () => window.pywebview.api;
const caseId = () => Number($("case").value) || 0;

async function loadCases(selected = caseId()) {
  const list = await api().cases();
  $("case").replaceChildren(new Option("No case (not saved)", 0), ...list.map(c => new Option(c.name, c.id)));
  $("case").value = selected;
}

function svgNode(tag, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
  return el;
}

function shortNodeLabel(value, limit = 42) {
  const text = String(value || "");
  try {
    const url = new URL(text);
    const label = url.host + url.pathname + url.search;
    return label.length > limit ? label.slice(0, limit - 1) + "…" : label;
  } catch {
    return text.length > limit ? text.slice(0, limit - 1) + "…" : text;
  }
}

let currentMapData = { links: [], pages: [] };

function drawMap(links, pages = []) {
  currentMapData = {
    links: Array.isArray(links) ? links.filter(link => Array.isArray(link) && link.length >= 2) : [],
    pages: Array.isArray(pages) ? pages.filter(page => page && page.url) : []
  };

  const pageByUrl = new Map(currentMapData.pages.map(page => [page.url, page]));
  const nodes = [...new Set([
    ...currentMapData.links.flatMap(link => [String(link[0]), String(link[1])]),
    ...currentMapData.pages.map(page => String(page.url))
  ])];
  const sources = new Set(currentMapData.links.map(link => String(link[0])));
  const levels = new Map();

  nodes.forEach(node => {
    const page = pageByUrl.get(node);
    const depth = page
      ? Math.max(0, Math.min(3, Number(page.depth) || 0))
      : (sources.has(node) ? 0 : 1);
    levels.set(node, depth);
  });

  const search = ($("map-search")?.value || "").trim().toLocaleLowerCase();
  const matchesOnly = Boolean($("map-matches-only")?.checked);
  const matchedNodes = new Set(nodes.filter(node => Boolean(pageByUrl.get(node)?.matches?.length)));
  const seeds = new Set(nodes.filter(node => {
    const page = pageByUrl.get(node);
    const text = [node, page?.title || ""].join(" ").toLocaleLowerCase();
    return (!search || text.includes(search)) && (!matchesOnly || matchedNodes.has(node));
  }));

  let visibleNodes = new Set(nodes);
  if (search || matchesOnly) {
    visibleNodes = new Set(seeds);
    if (seeds.size) {
      currentMapData.links.forEach(([source, target]) => {
        const a = String(source), b = String(target);
        if (seeds.has(a) || seeds.has(b)) {
          visibleNodes.add(a);
          visibleNodes.add(b);
        }
      });
      // Keep the case origin visible for orientation without expanding all its children.
      nodes.forEach(node => {
        if (levels.get(node) === 0) visibleNodes.add(node);
      });
    }
  }

  const visible = nodes.filter(node => visibleNodes.has(node));
  const visibleLinks = currentMapData.links.filter(([source, target]) =>
    visibleNodes.has(String(source)) && visibleNodes.has(String(target))
  );
  const groups = new Map();
  visible.forEach(node => {
    const depth = levels.get(node) || 0;
    if (!groups.has(depth)) groups.set(depth, []);
    groups.get(depth).push(node);
  });
  groups.forEach(group => group.sort((a, b) => {
    const aMatch = matchedNodes.has(a) ? 0 : 1;
    const bMatch = matchedNodes.has(b) ? 0 : 1;
    return aMatch - bMatch || a.localeCompare(b);
  }));

  const maxDepth = Math.max(0, ...groups.keys());
  const maxRows = Math.max(0, ...[...groups.values()].map(group => group.length));
  const nodeWidth = 292;
  const nodeHeight = 54;
  const columnWidth = 316;
  const columnGap = 18;
  const rowStep = 70;
  const left = 16;
  const top = 54;
  const mapWidth = left * 2 + (maxDepth + 1) * (columnWidth + columnGap) - columnGap;
  const mapHeight = top + Math.max(1, maxRows) * rowStep + 18;
  const svg = $("map");
  svg.setAttribute("viewBox", "0 0 " + mapWidth + " " + mapHeight);
  svg.setAttribute("width", mapWidth);
  svg.setAttribute("height", mapHeight);
  svg.style.width = mapWidth + "px";
  svg.style.height = mapHeight + "px";

  const positions = new Map();
  const elements = [];
  for (let depth = 0; depth <= maxDepth; depth++) {
    const x = left + depth * (columnWidth + columnGap);
    elements.push(svgNode("rect", {
      x, y: 10, width: columnWidth, height: mapHeight - 20, class: "map-column"
    }));
    const heading = svgNode("text", {
      x: x + 12, y: 32, class: "map-column-title"
    });
    heading.textContent = depth === 0 ? "ORIGIN / SOURCE" : "DISCOVERY LEVEL " + depth;
    elements.push(heading);

    const group = groups.get(depth) || [];
    group.forEach((node, index) => {
      positions.set(node, {
        x: x + 10,
        y: top + index * rowStep
      });
    });
  }

  visibleLinks.forEach(([rawSource, rawTarget]) => {
    const source = String(rawSource), target = String(rawTarget);
    const a = positions.get(source), b = positions.get(target);
    if (!a || !b || source === target) return;
    const x1 = a.x + nodeWidth;
    const y1 = a.y + nodeHeight / 2;
    const x2 = b.x;
    const y2 = b.y + nodeHeight / 2;
    const bend = Math.max(24, Math.abs(x2 - x1) * 0.42);
    const path = svgNode("path", {
      d: "M " + x1 + " " + y1 + " C " + (x1 + bend) + " " + y1 + ", " +
        (x2 - bend) + " " + y2 + ", " + x2 + " " + y2,
      class: "map-edge" +
        (matchedNodes.has(source) || matchedNodes.has(target) ? " matched-edge" : "")
    });
    elements.push(path);
  });

  visible.forEach(node => {
    const position = positions.get(node);
    if (!position) return;
    const page = pageByUrl.get(node);
    const matched = matchedNodes.has(node);
    const isRoot = (levels.get(node) || 0) === 0;
    const group = svgNode("g", {
      class: "map-node" + (isRoot ? " root" : "") + (matched ? " matched" : ""),
      tabindex: 0,
      role: "button",
      "aria-label": node
    });
    group.append(svgNode("rect", {
      x: position.x, y: position.y, width: nodeWidth, height: nodeHeight, class: "node-card"
    }));

    const primary = svgNode("text", {
      x: position.x + 12, y: position.y + 20, class: "node-title"
    });
    primary.textContent = shortNodeLabel(page?.title || node, 38);
    const secondary = svgNode("text", {
      x: position.x + 12, y: position.y + 40, class: "node-url"
    });
    const meta = page
      ? shortNodeLabel(node, 42) + " · HTTP " + (page.status ?? "?")
      : shortNodeLabel(node, 46);
    secondary.textContent = meta;

    const tooltip = svgNode("title", {});
    tooltip.textContent = node +
      (matched ? "\nPinned matches: " + page.matches.join(", ") : "");
    group.append(primary, secondary, tooltip);

    const openTarget = () => {
      $("target").value = node;
      if (typeof updateLookupBreakdown === "function") updateLookupBreakdown();
      show("lookup");
    };
    group.addEventListener("click", openTarget);
    group.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openTarget();
      }
    });
    elements.push(group);
  });

  if (!visible.length) {
    const empty = svgNode("text", {
      x: 28, y: 100, class: "map-empty"
    });
    empty.textContent = search || matchesOnly
      ? "No URLs match these map filters."
      : "No relationship data has been saved in this case yet.";
    elements.push(empty);
  }

  svg.replaceChildren(...elements);
  const matchedCount = matchedNodes.size;
  $("map-summary").textContent =
    visible.length + " of " + nodes.length + " URLs shown · " +
    visibleLinks.length + " of " + currentMapData.links.length + " links · " +
    matchedCount + " pinned-match URLs";
}

$("map-search").addEventListener("input", () => {
  drawMap(currentMapData.links, currentMapData.pages);
  drawCaseTable(currentMapData.links, currentMapData.pages);
});
$("map-matches-only").addEventListener("change", () => {
  drawMap(currentMapData.links, currentMapData.pages);
  drawCaseTable(currentMapData.links, currentMapData.pages);
});
$("map-reset").onclick = () => {
  $("map-search").value = "";
  $("map-matches-only").checked = false;
  drawMap(currentMapData.links, currentMapData.pages);
  drawCaseTable(currentMapData.links, currentMapData.pages);
};


function drawCaseTable(links, pages = []) {
  const pageByUrl = new Map((pages || []).map(page => [String(page.url), page]));
  const nodes = new Set([
    ...pageByUrl.keys(),
    ...(links || []).flatMap(link => Array.isArray(link) ? link.map(String) : [])
  ]);
  const search = ($("map-search")?.value || "").trim().toLocaleLowerCase();
  const matchesOnly = Boolean($("map-matches-only")?.checked);
  const rows = [...nodes].map(value => {
    const page = pageByUrl.get(value);
    return {
      value,
      page,
      title: page?.title || value,
      depth: page ? Number(page.depth) || 0 : null,
      status: page?.status ?? "",
      matches: page?.matches || []
    };
  }).filter(row => {
    const hasMatch = row.matches.length > 0;
    const matchesQuery = !search ||
      (row.value + " " + row.title).toLocaleLowerCase().includes(search);
    return matchesQuery && (!matchesOnly || hasMatch);
  }).sort((a, b) => {
    const aMatch = a.matches.length ? 0 : 1;
    const bMatch = b.matches.length ? 0 : 1;
    return aMatch - bMatch ||
      (a.depth ?? 99) - (b.depth ?? 99) ||
      a.title.localeCompare(b.title);
  });

  const body = $("case-url-rows");
  body.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 6;
    td.className = "table-empty";
    td.textContent = nodes.size
      ? "No saved URLs or entities match the current filters."
      : "No URL or relationship data is saved in this case yet.";
    tr.append(td);
    body.append(tr);
  } else {
    rows.forEach(row => {
      const tr = document.createElement("tr");
      if (row.matches.length) tr.className = "case-row-matched";
      const level = document.createElement("td");
      level.textContent = row.depth === null ? "Related" : "Depth " + row.depth;
      const title = document.createElement("td");
      title.textContent = row.title;
      title.title = row.title;
      const status = document.createElement("td");
      status.textContent = row.status === "" ? "—" : "HTTP " + row.status;
      const hits = document.createElement("td");
      hits.textContent = row.matches.length ? row.matches.join(", ") : "—";
      const address = document.createElement("td");
      address.className = "case-url-cell";
      address.textContent = row.value;
      address.title = row.value;
      const action = document.createElement("td");
      const open = document.createElement("button");
      open.type = "button";
      open.className = "case-open-url";
      open.textContent = /^https?:\/\//i.test(row.value) ? "Browse" : "Lookup";
      open.onclick = () => {
        if (/^https?:\/\//i.test(row.value) && typeof window.openBrowserUrl === "function") {
          window.openBrowserUrl(row.value);
        } else {
          $("target").value = row.value;
          if (typeof updateLookupBreakdown === "function") updateLookupBreakdown();
          show("lookup");
        }
      };
      action.append(open);
      if (/^https?:\/\//i.test(row.value)) {
        const sqli = document.createElement("button");
        sqli.type = "button";
        sqli.className = "case-open-url";
        sqli.textContent = "SQLi";
        sqli.onclick = () => window.openSqliUrl(row.value);
        action.append(sqli);
      }
      tr.append(level, title, status, hits, address, action);
      body.append(tr);
    });
  }
  $("case-table-note").textContent =
    rows.length + " of " + nodes.size + " saved URLs / related entities shown" +
    (rows.some(row => row.matches.length) ? " · matched rows are highlighted" : "");
}

function setCaseDisplay(mode) {
  const tableMode = mode !== "graph";
  $("case-table-panel").hidden = !tableMode;
  $("case-graph-panel").hidden = tableMode;
  $("case-table-view").classList.toggle("selected", tableMode);
  $("case-graph-view").classList.toggle("selected", !tableMode);
}
$("case-table-view").onclick = () => setCaseDisplay("table");
$("case-graph-view").onclick = () => setCaseDisplay("graph");
setCaseDisplay("table");


function appendHighlightedText(parent, value, terms) {
  const text = String(value || "");
  const active = [...new Set((terms || []).filter(Boolean))].sort((a, b) => b.length - a.length);
  if (!text || !active.length) {
    parent.textContent = text;
    return;
  }
  const expression = new RegExp(active.map(term => term.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&")).join("|"), "giu");
  let cursor = 0, match;
  while ((match = expression.exec(text)) !== null) {
    parent.append(document.createTextNode(text.slice(cursor, match.index)));
    const mark = document.createElement("mark");
    mark.className = "watch-hit";
    mark.textContent = match[0];
    parent.append(mark);
    cursor = match.index + match[0].length;
    if (!match[0].length) expression.lastIndex++;
  }
  parent.append(document.createTextNode(text.slice(cursor)));
}

function renderPinnedTerms(terms, selectedCase) {
  const host = $("pinned-terms");
  host.replaceChildren();
  const input = $("pinnedword");
  if (!selectedCase) {
    host.textContent = "Choose or create an active case in the left sidebar before pinning words.";
    $("pinword").disabled = true;
    input.disabled = true;
    input.placeholder = "Select or create an active case first";
    return;
  }
  $("pinword").disabled = false;
  input.disabled = false;
  input.placeholder = "e.g. project name, email, person or keyword";
  if (!terms.length) {
    host.textContent = "No pinned words yet.";
    return;
  }
  terms.forEach(term => {
    const chip = document.createElement("span");
    chip.className = "pinned-term";
    const label = document.createElement("span");
    label.textContent = term;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.title = "Remove pinned word";
    remove.onclick = async () => {
      await api().unpin_term(selectedCase, term);
      await loadCase();
    };
    chip.append(label, remove);
    host.append(chip);
  });
}

function renderPage(page, terms) {
  const box = document.createElement("details");
  box.className = "url-page";
  const summary = document.createElement("summary");
  const title = page.title || page.url || "Untitled page";
  summary.textContent = title + " · depth " + page.depth + " · HTTP " + page.status +
    (page.matches?.length ? " · MATCH: " + page.matches.join(", ") : "");
  box.append(summary);

  const meta = document.createElement("p");
  meta.className = "page-meta";
  meta.textContent = page.url + (page.truncated ? " · stored source truncated" : "");
  box.append(meta);
  const pageActions = document.createElement("div");
  pageActions.className = "tools lookup-result-actions";
  const browse = intelActionButton("Open in Browser", () => window.openBrowserUrl(page.url));
  const assess = intelActionButton("Open in SQLi", () => window.openSqliUrl(page.url));
  pageActions.append(browse, assess);
  box.append(pageActions);

  if (page.matches?.length) {
    const hits = document.createElement("p");
    hits.className = "page-meta";
    hits.textContent = "Pinned-word matches: " + page.matches.join(", ");
    box.append(hits);
  }

  if (page.error) {
    const error = document.createElement("p");
    error.className = "missing";
    error.textContent = page.error;
    box.append(error);
  }

  if (page.text) {
    const bodyTitle = document.createElement("strong");
    bodyTitle.textContent = "Extracted page text";
    const body = document.createElement("pre");
    appendHighlightedText(body, page.text, terms);
    box.append(bodyTitle, body);
  }

  if (page.html) {
    const source = document.createElement("details");
    const sourceTitle = document.createElement("summary");
    sourceTitle.textContent = "Collected HTML source · " + page.html.length.toLocaleString() + " characters";
    const sourceBody = document.createElement("pre");
    appendHighlightedText(sourceBody, page.html, terms);
    source.append(sourceTitle, sourceBody);
    box.append(source);
  }
  return box;
}

let currentCaseSnapshot = null;

function formatBytes(value) {
  const bytes = Math.max(0, Number(value) || 0);
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(2) + " MB";
}

function appendCell(row, value, className = "") {
  const cell = document.createElement("td");
  cell.textContent = String(value ?? "—");
  if (className) cell.className = className;
  row.append(cell);
  return cell;
}

async function inspectEvidence(evidenceId) {
  const id = caseId();
  if (!id) return;
  const panel = $("evidence-detail-panel");
  const title = $("evidence-detail-title");
  const meta = $("evidence-detail-meta");
  const content = $("evidence-detail-content");
  panel.hidden = false;
  panel.open = true;
  title.textContent = "Loading evidence...";
  meta.textContent = "";
  content.textContent = "";
  try {
    const item = await api().evidence_detail(id, evidenceId);
    title.textContent = item.ref + " · " + item.source_tool + " · " + item.integrity.toUpperCase();
    meta.textContent = [
      "Target: " + item.target,
      "Collected: " + item.collected_at,
      "SHA-256: " + item.sha256,
      "Original size: " + formatBytes(item.byte_length),
      item.truncated ? "Preview truncated to 4 MiB; the complete compressed snapshot remains stored." : "Complete stored snapshot preview."
    ].join("\n");
    content.textContent = item.content || "(Empty evidence snapshot)";
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    title.textContent = "Evidence could not be opened";
    meta.textContent = error.message;
  }
}

function renderCaseIntelligence(data) {
  currentCaseSnapshot = data;
  const evidence = data.evidence || [];
  const entities = data.entities || [];
  const relationships = data.relationships || [];
  const events = data.events || [];

  $("evidence-summary").textContent =
    evidence.length + " immutable snapshot(s) · " +
    evidence.filter(item => item.integrity === "verified").length + " verified";
  $("case-evidence-rows").replaceChildren();
  if (!evidence.length) {
    const row = document.createElement("tr");
    appendCell(row, "No evidence has been collected in this case yet.", "table-empty");
    row.firstChild.colSpan = 8;
    $("case-evidence-rows").append(row);
  } else {
    evidence.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, item.ref, "mono");
      appendCell(row, item.source_tool);
      appendCell(row, item.target, "case-url-cell");
      appendCell(row, item.collected_at);
      appendCell(row, formatBytes(item.byte_length), "mono");
      const hash = appendCell(row, item.sha256.slice(0, 16) + "…", "mono");
      hash.title = item.sha256;
      const integrity = appendCell(row, item.integrity.toUpperCase(),
        item.integrity === "verified" ? "ok" : "missing");
      integrity.title = "SHA-256 integrity check against the preserved snapshot";
      const action = document.createElement("td");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Inspect";
      button.className = "case-open-url";
      button.onclick = () => inspectEvidence(item.id);
      action.append(button);
      row.append(action);
      $("case-evidence-rows").append(row);
    });
  }

  $("entity-summary").textContent =
    entities.length + " entities · " + relationships.length + " evidence-linked relationships";
  const search = ($("entity-search").value || "").trim().toLocaleLowerCase();
  const filtered = entities.filter(item =>
    !search || (item.entity_type + " " + item.value).toLocaleLowerCase().includes(search)
  );
  $("case-entity-rows").replaceChildren();
  if (!filtered.length) {
    const row = document.createElement("tr");
    appendCell(row, entities.length ? "No entities match this filter." : "No entities indexed yet.", "table-empty");
    row.firstChild.colSpan = 5;
    $("case-entity-rows").append(row);
  } else {
    filtered.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, item.entity_type.toUpperCase());
      appendCell(row, item.value, "case-url-cell");
      appendCell(row, item.observations, "mono");
      appendCell(row, item.first_seen);
      appendCell(row, item.last_seen);
      $("case-entity-rows").append(row);
    });
  }

  $("case-relationship-rows").replaceChildren();
  if (!relationships.length) {
    const row = document.createElement("tr");
    appendCell(row, "No relationships have been established from collected evidence yet.", "table-empty");
    row.firstChild.colSpan = 5;
    $("case-relationship-rows").append(row);
  } else {
    relationships.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, item.source_type + " · " + item.source_value, "case-url-cell");
      appendCell(row, item.relationship_type);
      appendCell(row, item.target_type + " · " + item.target_value, "case-url-cell");
      appendCell(row, "OW-E" + item.evidence_id, "mono");
      appendCell(row, Math.round(Number(item.confidence) * 100) + "%", "mono");
      $("case-relationship-rows").append(row);
    });
  }

  $("case-activity-summary").textContent = events.length + " recent event(s)";
  $("case-activity-list").replaceChildren();
  if (!events.length) {
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "Case creation, collection and watchword events will appear here.";
    $("case-activity-list").append(note);
  } else {
    events.forEach(item => {
      const row = document.createElement("div");
      row.className = "case-activity-row";
      const message = document.createElement("strong");
      message.textContent = item.message;
      const meta = document.createElement("span");
      meta.textContent = item.event_type + " · " + item.created_at;
      row.append(message, meta);
      $("case-activity-list").append(row);
    });
  }
}


let currentIntelData = null;
let selectedIntelEntityId = 0;
let intelGraphZoom = 1;
let caseMapZoom = 1;

function setCaseMapZoom(value) {
  caseMapZoom = Math.max(0.5, Math.min(2.2, Number(value) || 1));
  const svg = $("map");
  if (svg) svg.style.zoom = String(caseMapZoom);
  const reset = $("map-zoom-reset");
  if (reset) reset.textContent = Math.round(caseMapZoom * 100) + "%";
}
$("map-zoom-in").onclick = () => setCaseMapZoom(caseMapZoom + 0.1);
$("map-zoom-out").onclick = () => setCaseMapZoom(caseMapZoom - 0.1);
$("map-zoom-reset").onclick = () => setCaseMapZoom(1);

function setIntelGraphZoom(value) {
  intelGraphZoom = Math.max(0.5, Math.min(2.4, Number(value) || 1));
  $("intel-graph").style.zoom = String(intelGraphZoom);
  $("intel-graph-zoom-reset").textContent = Math.round(intelGraphZoom * 100) + "%";
}
$("intel-graph-zoom-in").onclick = () => setIntelGraphZoom(intelGraphZoom + 0.1);
$("intel-graph-zoom-out").onclick = () => setIntelGraphZoom(intelGraphZoom - 0.1);
$("intel-graph-zoom-reset").onclick = () => setIntelGraphZoom(1);

function setIntelView(mode) {
  const selected = ["entities", "relationships", "graph", "duplicates"].includes(mode) ? mode : "entities";
  $("intel-entities-panel").hidden = selected !== "entities";
  $("intel-relationships-panel").hidden = selected !== "relationships";
  $("intel-graph-panel").hidden = selected !== "graph";
  $("intel-duplicates-panel").hidden = selected !== "duplicates";
  document.querySelectorAll("[data-intel-view]").forEach(button =>
    button.classList.toggle("selected", button.dataset.intelView === selected)
  );
  if (selected === "graph") renderIntelGraph();
  if (selected === "duplicates") renderIntelDuplicates();
}
document.querySelectorAll("[data-intel-view]").forEach(button =>
  button.addEventListener("click", () => setIntelView(button.dataset.intelView))
);

function intelActionButton(label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "case-open-url";
  button.textContent = label;
  button.onclick = handler;
  return button;
}

function intelOpenEvidence(evidenceId) {
  show("cases");
  inspectEvidence(evidenceId);
}

function renderIntelTables() {
  const data = currentIntelData || { entities: [], relationships: [] };
  const entities = data.entities || [];
  const relationships = data.relationships || [];
  const queryText = ($("intel-search").value || "").trim().toLocaleLowerCase();
  const entityType = $("intel-entity-type").value;
  const relationType = $("intel-relation-type").value;
  const verificationStatus = $("intel-verification-status").value;

  $("intel-kpi-entities").textContent = Number(data.active_entity_count ?? entities.filter(item => !item.merged_into_id).length).toLocaleString();
  $("intel-kpi-relationships").textContent = Number(data.relationship_count ?? relationships.filter(item => Number(item.is_active) === 1).length).toLocaleString();
  $("intel-kpi-evidence").textContent = (data.evidence || []).length.toLocaleString();
  $("intel-kpi-types").textContent = new Set(entities.filter(item => !item.merged_into_id).map(item => item.entity_type)).size.toLocaleString();
  $("intel-kpi-verified").textContent = Number(data.verified_entity_count || 0).toLocaleString();
  $("intel-kpi-disputed").textContent = Number(data.disputed_entity_count || 0).toLocaleString();

  const relationChoices = [...new Set(relationships.map(item => item.relationship_type))].sort();
  const priorRelation = relationType;
  $("intel-relation-type").replaceChildren(
    new Option("All relationship types", ""),
    ...relationChoices.map(value => new Option(value.replaceAll("_", " "), value))
  );
  $("intel-relation-type").value = relationChoices.includes(priorRelation) ? priorRelation : "";
  const activeRelation = $("intel-relation-type").value;
  populateRelationshipReviewControls(relationships);

  const visibleEntities = entities.filter(item => {
    const matchesQuery = !queryText ||
      (item.entity_type + " " + item.value).toLocaleLowerCase().includes(queryText);
    const matchesStatus = !verificationStatus ||
      (verificationStatus === "merged" ? Boolean(item.merged_into_id) :
        !item.merged_into_id && item.verification_status === verificationStatus);
    return matchesQuery && (!entityType || item.entity_type === entityType) && matchesStatus;
  });
  $("intel-entity-summary").textContent =
    visibleEntities.length + " of " + entities.length + " records · " +
    Number(data.unverified_entity_count || 0) + " unverified · " +
    Number(data.disputed_entity_count || 0) + " disputed";
  $("intel-entity-rows").replaceChildren();
  if (!visibleEntities.length) {
    const row = document.createElement("tr");
    appendCell(row, entities.length ? "No entities match the current filters." : "No entities indexed. Run a lookup or crawl and save the result to the active case.", "table-empty");
    row.firstChild.colSpan = 9;
    $("intel-entity-rows").append(row);
  } else {
    visibleEntities.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, String(item.entity_type || "").toUpperCase());
      appendCell(row, item.value + (item.merged_into_value ? " · merged into " + item.merged_into_value : ""), "case-url-cell");
      const statusCell = appendCell(
        row,
        item.merged_into_id ? "MERGED" : String(item.verification_status || "unverified").toUpperCase(),
        "review-state " + (item.merged_into_id ? "merged" : item.verification_status || "unverified")
      );
      statusCell.title = item.verification_note || (item.verification_updated_at ? "Reviewed " + item.verification_updated_at : "Not yet reviewed");
      appendCell(row, item.observations, "mono");
      appendCell(row, item.evidence_count || 0, "mono");
      appendCell(row, item.relationship_count || 0, "mono");
      appendCell(row, item.first_seen);
      appendCell(row, item.last_seen);
      const actions = document.createElement("td");
      actions.append(intelActionButton("Details", () => inspectIntelEntity(item.id)));
      if (!item.merged_into_id) {
        actions.append(intelActionButton("Confirm", () => saveEntityVerification(item.id, "confirmed", item.verification_note || "")));
        actions.append(intelActionButton("Dispute", () => saveEntityVerification(item.id, "disputed", item.verification_note || "")));
        actions.append(intelActionButton("Graph", () => {
          selectedIntelEntityId = Number(item.id);
          setIntelView("graph");
        }));
      }
      if (item.entity_type === "url" || item.entity_type === "domain") {
        actions.append(intelActionButton("Browser", () => window.openBrowserUrl(item.value)));
        actions.append(intelActionButton("SQLi", () => window.openSqliUrl(item.value)));
      }
      row.append(actions);
      $("intel-entity-rows").append(row);
    });
  }

  const visibleRelationships = relationships.filter(item => {
    const text = [item.source_type, item.source_value, item.relationship_type,
      item.target_type, item.target_value, item.verification_status,
      item.origin, "OW-E" + item.evidence_id].join(" ").toLocaleLowerCase();
    return (!queryText || text.includes(queryText)) &&
      (!activeRelation || item.relationship_type === activeRelation);
  });
  $("intel-relationship-summary").textContent =
    visibleRelationships.length + " of " + relationships.length + " relationships shown";
  $("intel-relationship-rows").replaceChildren();
  if (!visibleRelationships.length) {
    const row = document.createElement("tr");
    appendCell(row, relationships.length ? "No relationships match the current filters." : "No evidence-backed relationships are indexed yet.", "table-empty");
    row.firstChild.colSpan = 9;
    $("intel-relationship-rows").append(row);
  } else {
    visibleRelationships.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, item.source_type + " · " + item.source_value, "case-url-cell");
      appendCell(row, String(item.relationship_type).replaceAll("_", " "));
      appendCell(row, item.target_type + " · " + item.target_value, "case-url-cell");
      appendCell(row, "OW-E" + item.evidence_id, "mono");
      appendCell(row, Math.round(Number(item.confidence) * 100) + "%", "mono");
      appendCell(row, String(item.verification_status || "unverified").toUpperCase(),
        "review-state " + (item.verification_status || "unverified"));
      appendCell(row, item.origin === "manual" ? "MANUAL" : "INFERRED", "mono");
      appendCell(row, item.created_at || "—");
      const action = document.createElement("td");
      action.append(intelActionButton("Inspect evidence", () => intelOpenEvidence(item.evidence_id)));
      if (Number(item.is_active) === 1) {
        action.append(intelActionButton("Confirm", () => saveRelationshipVerification(item.id, "confirmed", item.verification_note || "")));
        action.append(intelActionButton("Dispute", () => saveRelationshipVerification(item.id, "disputed", item.verification_note || "")));
        action.append(intelActionButton("Remove", () => setRelationshipActive(item.id, false)));
      } else if (!item.source_merged_into_id && !item.target_merged_into_id) {
        action.append(intelActionButton("Restore", () => setRelationshipActive(item.id, true)));
      } else {
        action.append(document.createTextNode("Merged alias"));
      }
      row.append(action);
      $("intel-relationship-rows").append(row);
    });
  }
  if (!$("intel-graph-panel").hidden) renderIntelGraph();
  renderIntelDuplicates();
}

function addIntelGraphNode(svg, item, x, y, width, height, selected = false) {
  const group = svgNode("g", {
    class: "intel-node" + (selected ? " selected" : ""),
    tabindex: 0,
    role: "button",
    "aria-label": item.entity_type + " " + item.value
  });
  group.append(svgNode("rect", { x, y, width, height }));
  const title = svgNode("text", { x: x + 12, y: y + 28, class: "intel-node-title" });
  title.textContent = shortNodeLabel(item.value, selected ? 34 : 27);
  const type = svgNode("text", { x: x + 12, y: y + 49, class: "intel-node-type" });
  type.textContent = String(item.entity_type || "").toUpperCase();
  group.append(title, type);
  group.addEventListener("click", () => inspectIntelEntity(item.id));
  group.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      inspectIntelEntity(item.id);
    }
  });
  svg.append(group);
}

function renderIntelGraph() {
  if (!currentIntelData) return;
  const entities = currentIntelData.entities || [];
  const relationships = (currentIntelData.relationships || []).filter(item => Number(item.is_active) === 1);
  const activeEntities = entities.filter(item => !item.merged_into_id);
  const selected = activeEntities.find(item => Number(item.id) === Number(selectedIntelEntityId)) ||
    activeEntities.find(item => Number(item.relationship_count) > 0) || activeEntities[0];
  const svg = $("intel-graph");
  svg.replaceChildren();
  setIntelGraphZoom(intelGraphZoom);
  if (!selected) {
    const note = svgNode("text", { x: 36, y: 52, class: "map-empty" });
    note.textContent = "No entity relationship data is available for this case.";
    svg.append(note);
    $("intel-graph-summary").textContent = "No entities indexed.";
    return;
  }
  selectedIntelEntityId = Number(selected.id);
  const edges = relationships.filter(item =>
    Number(item.source_id) === Number(selected.id) || Number(item.target_id) === Number(selected.id)
  );
  const neighbours = new Map();
  edges.forEach(edge => {
    const isSource = Number(edge.source_id) === Number(selected.id);
    const id = Number(isSource ? edge.target_id : edge.source_id);
    const value = isSource ? edge.target_value : edge.source_value;
    const type = isSource ? edge.target_type : edge.source_type;
    if (!neighbours.has(id)) neighbours.set(id, { id, value, entity_type: type, edges: [] });
    neighbours.get(id).edges.push(edge);
  });
  const neighbourList = [...neighbours.values()].slice(0, 16);
  const centre = { x: 520, y: 350 };
  const rootWidth = 280, rootHeight = 78, nodeWidth = 220, nodeHeight = 68;
  neighbourList.forEach((item, index) => {
    const angle = (-Math.PI / 2) + (Math.PI * 2 * index / Math.max(1, neighbourList.length));
    const point = { x: centre.x + Math.cos(angle) * 255, y: centre.y + Math.sin(angle) * 245 };
    const edge = item.edges[0];
    const line = svgNode("line", {
      x1: centre.x, y1: centre.y, x2: point.x, y2: point.y,
      class: "intel-edge"
    });
    svg.append(line);
    const label = svgNode("text", {
      x: (centre.x + point.x) / 2, y: (centre.y + point.y) / 2 - 6,
      class: "intel-edge-label", "text-anchor": "middle"
    });
    label.textContent = item.edges.map(value => value.relationship_type.replaceAll("_", " ")).join(" · ").slice(0, 42);
    svg.append(label);
    addIntelGraphNode(svg, item, point.x - nodeWidth / 2, point.y - nodeHeight / 2, nodeWidth, nodeHeight);
  });
  addIntelGraphNode(svg, selected, centre.x - rootWidth / 2, centre.y - rootHeight / 2,
    rootWidth, rootHeight, true);
  $("intel-graph-summary").textContent =
    selected.entity_type.toUpperCase() + " · " + selected.value + " · " +
    edges.length + " relation(s) to " + neighbours.size + " neighbour(s)" +
    (neighbours.size > neighbourList.length ? " · showing first " + neighbourList.length : "");
}

async function inspectIntelEntity(entityId) {
  const id = caseId();
  if (!id) return;
  const panel = $("intel-detail-panel");
  panel.hidden = false;
  $("intel-detail-title").textContent = "Loading entity...";
  $("intel-detail-meta").textContent = "";
  $("intel-detail-evidence").replaceChildren();
  $("intel-detail-relationships").replaceChildren();
  try {
    const detail = await api().entity_detail(id, Number(entityId));
    const entity = detail.entity;
    selectedIntelEntityId = Number(entity.id);
    $("intel-detail-title").textContent = entity.entity_type.toUpperCase() + " · " + entity.value;
    $("intel-detail-meta").textContent =
      entity.observations + " observation(s) · " + detail.evidence.length + " supporting evidence record(s) · " +
      entity.first_seen + " to " + entity.last_seen +
      (entity.merged_into_value ? " · merged into " + entity.merged_into_value : "") +
      " · " + String(entity.verification_status || "unverified").toUpperCase();
    $("intel-entity-review-status").value = entity.verification_status || "unverified";
    $("intel-entity-review-note").value = entity.verification_note || "";
    $("intel-entity-review-status").disabled = Boolean(entity.merged_into_id);
    $("intel-entity-review-note").disabled = Boolean(entity.merged_into_id);
    $("intel-entity-review-save").disabled = Boolean(entity.merged_into_id);
    $("intel-entity-review-message").textContent = entity.merged_into_value
      ? "This is a retained merge alias. Review the canonical entity instead."
      : (entity.verification_updated_at ? "Last reviewed: " + entity.verification_updated_at : "Automatically extracted entities begin as unverified.");
    populateManualRelationshipControls(entity);
    if (!detail.evidence.length) {
      const row = document.createElement("tr");
      appendCell(row, "No direct evidence observation is linked to this entity.", "table-empty");
      row.firstChild.colSpan = 6;
      $("intel-detail-evidence").append(row);
    } else {
      detail.evidence.forEach(item => {
        const row = document.createElement("tr");
        appendCell(row, item.ref, "mono");
        appendCell(row, item.source_tool);
        appendCell(row, item.target, "case-url-cell");
        appendCell(row, item.collected_at);
        appendCell(row, item.integrity.toUpperCase(), item.integrity === "verified" ? "ok" : "missing");
        const action = document.createElement("td");
        action.append(intelActionButton("Inspect", () => intelOpenEvidence(item.id)));
        row.append(action);
        $("intel-detail-evidence").append(row);
      });
    }
    if (!detail.relationships.length) {
      const row = document.createElement("tr");
      appendCell(row, "No connected relationships are recorded for this entity.", "table-empty");
      row.firstChild.colSpan = 7;
      $("intel-detail-relationships").append(row);
    } else {
      detail.relationships.forEach(item => {
        const row = document.createElement("tr");
        appendCell(row, item.source_type + " · " + item.source_value, "case-url-cell");
        appendCell(row, item.relationship_type.replaceAll("_", " "));
        appendCell(row, item.target_type + " · " + item.target_value, "case-url-cell");
        appendCell(row, "OW-E" + item.evidence_id, "mono");
        appendCell(row, Math.round(Number(item.confidence) * 100) + "%", "mono");
        appendCell(row, String(item.verification_status || "unverified").toUpperCase(),
          "review-state " + (item.verification_status || "unverified"));
        const action = document.createElement("td");
        action.append(intelActionButton("Inspect", () => intelOpenEvidence(item.evidence_id)));
        if (Number(item.is_active) === 1) {
          action.append(intelActionButton("Confirm", () => saveRelationshipVerification(item.id, "confirmed", item.verification_note || "")));
          action.append(intelActionButton("Dispute", () => saveRelationshipVerification(item.id, "disputed", item.verification_note || "")));
          action.append(intelActionButton("Remove", () => setRelationshipActive(item.id, false)));
        } else if (!item.source_merged_into_id && !item.target_merged_into_id) {
          action.append(intelActionButton("Restore", () => setRelationshipActive(item.id, true)));
        } else {
          action.append(document.createTextNode("Merged alias"));
        }
        row.append(action);
        $("intel-detail-relationships").append(row);
      });
    }
    if (!$("intel-graph-panel").hidden) renderIntelGraph();
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    $("intel-detail-title").textContent = "Entity details unavailable";
    $("intel-detail-meta").textContent = error.message;
  }
}


function populateRelationshipReviewControls(relationships) {
  const select = $("intel-relationship-review-id");
  if (!select) return;
  const priorId = select.value;
  const options = relationships.map(item => new Option(
    item.source_value + " → " + item.target_value + " · " +
    String(item.relationship_type).replaceAll("_", " ") + " · " +
    String(item.verification_status || "unverified").toUpperCase() +
    (Number(item.is_active) === 1 ? "" : " · REMOVED"),
    String(item.id)
  ));
  select.replaceChildren(new Option("Choose relationship to review", ""), ...options);
  const selected = relationships.find(item => String(item.id) === priorId) || relationships[0];
  select.value = selected ? String(selected.id) : "";
  $("intel-relationship-review-status").value = selected?.verification_status || "unverified";
  $("intel-relationship-review-note").value = selected?.verification_note || "";
  $("intel-relationship-review-status").disabled = !selected || Number(selected.is_active) !== 1;
  $("intel-relationship-review-note").disabled = !selected || Number(selected.is_active) !== 1;
  $("intel-relationship-review-save").disabled = !selected || Number(selected.is_active) !== 1;
  $("intel-relationship-review-message").textContent = selected
    ? (Number(selected.is_active) === 1
      ? "Origin: " + (selected.origin === "manual" ? "manually added" : "automatically inferred")
      : "Restore this relationship before changing its review status.")
    : "No relationships are available.";
}

$("intel-relationship-review-id").addEventListener("change", () => {
  populateRelationshipReviewControls(currentIntelData?.relationships || []);
});
$("intel-relationship-review-save").onclick = async () => {
  const relationshipId = Number($("intel-relationship-review-id").value);
  if (!relationshipId) return;
  try {
    await api().set_relationship_verification(
      caseId(), relationshipId,
      $("intel-relationship-review-status").value,
      $("intel-relationship-review-note").value
    );
    await refreshEntityReviewData(selectedIntelEntityId);
    $("intel-relationship-review-message").textContent = "Relationship review saved.";
  } catch (error) {
    $("intel-relationship-review-message").textContent = error.message;
  }
};

function populateManualRelationshipControls(entity) {
  const entities = (currentIntelData?.entities || []).filter(item =>
    !item.merged_into_id && Number(item.id) !== Number(entity.id)
  );
  const targetSelect = $("intel-link-target");
  const priorTarget = targetSelect.value;
  targetSelect.replaceChildren(
    new Option("Choose related entity", ""),
    ...entities.map(item => new Option(
      String(item.entity_type).toUpperCase() + " · " + item.value, String(item.id)
    ))
  );
  targetSelect.value = entities.some(item => String(item.id) === priorTarget)
    ? priorTarget : (entities[0] ? String(entities[0].id) : "");

  const evidence = (currentIntelData?.evidence || []).filter(item => item.integrity === "verified");
  const evidenceSelect = $("intel-link-evidence");
  const priorEvidence = evidenceSelect.value;
  evidenceSelect.replaceChildren(
    new Option("Choose supporting evidence", ""),
    ...evidence.map(item => new Option(
      item.ref + " · " + item.source_tool + " · " + item.collected_at, String(item.id)
    ))
  );
  evidenceSelect.value = evidence.some(item => String(item.id) === priorEvidence)
    ? priorEvidence : (evidence[0] ? String(evidence[0].id) : "");
  $("intel-link-create").disabled = !entities.length || !evidence.length || Boolean(entity.merged_into_id);
}

async function refreshEntityReviewData(selectedEntityId = 0) {
  const id = caseId();
  if (!id) return;
  currentIntelData = await api().case(id);
  renderIntelTables();
  if (selectedEntityId) await inspectIntelEntity(selectedEntityId);
}

async function saveEntityVerification(entityId, status, note = "") {
  const id = caseId();
  if (!id) return;
  try {
    await api().set_entity_verification(id, Number(entityId), status, note);
    await refreshEntityReviewData(Number(entityId));
  } catch (error) {
    $("intel-case-status").textContent = "Entity review failed: " + error.message;
  }
}

async function saveRelationshipVerification(relationshipId, status, note = "") {
  const id = caseId();
  if (!id) return;
  try {
    await api().set_relationship_verification(id, Number(relationshipId), status, note);
    await refreshEntityReviewData(selectedIntelEntityId);
  } catch (error) {
    $("intel-case-status").textContent = "Relationship review failed: " + error.message;
  }
}

async function setRelationshipActive(relationshipId, active) {
  const id = caseId();
  if (!id) return;
  if (!active && !window.confirm("Remove this relationship from the active map? The evidence-backed record will be retained and can be restored.")) return;
  try {
    await api().set_relationship_active(id, Number(relationshipId), Boolean(active));
    await refreshEntityReviewData(selectedIntelEntityId);
  } catch (error) {
    $("intel-case-status").textContent = "Relationship update failed: " + error.message;
  }
}

function renderIntelDuplicates() {
  const data = currentIntelData || {};
  const candidates = data.duplicate_suggestions || [];
  const body = $("intel-duplicate-rows");
  if (!body) return;
  $("intel-duplicate-summary").textContent = candidates.length
    ? candidates.length + " possible pair(s) · review evidence before merging"
    : "No high-similarity candidates found.";
  body.replaceChildren();
  if (!candidates.length) {
    const row = document.createElement("tr");
    appendCell(row, "No candidate pairs meet the conservative similarity threshold.", "table-empty");
    row.firstChild.colSpan = 6;
    body.append(row);
  } else {
    candidates.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, String(item.entity_a_type || "").toUpperCase());
      appendCell(row, item.entity_a_value, "case-url-cell");
      appendCell(row, item.entity_b_value, "case-url-cell");
      appendCell(row, (Number(item.similarity) * 100).toFixed(1) + "%", "mono");
      appendCell(row, (item.entity_a_evidence_count || 0) + " / " + (item.entity_b_evidence_count || 0), "mono");
      const actions = document.createElement("td");
      actions.append(intelActionButton("Inspect A", () => inspectIntelEntity(item.entity_a_id)));
      actions.append(intelActionButton("Inspect B", () => inspectIntelEntity(item.entity_b_id)));
      actions.append(intelActionButton("Merge A → B", () => confirmEntityMerge(item.entity_a_id, item.entity_b_id, item.entity_a_value, item.entity_b_value)));
      actions.append(intelActionButton("Merge B → A", () => confirmEntityMerge(item.entity_b_id, item.entity_a_id, item.entity_b_value, item.entity_a_value)));
      row.append(actions);
      body.append(row);
    });
  }

  const mergeBody = $("intel-merge-rows");
  const history = data.merge_history || [];
  mergeBody.replaceChildren();
  if (!history.length) {
    const row = document.createElement("tr");
    appendCell(row, "No entity merges have been performed in this case.", "table-empty");
    row.firstChild.colSpan = 5;
    mergeBody.append(row);
  } else {
    history.forEach(item => {
      const row = document.createElement("tr");
      appendCell(row, item.source_value, "case-url-cell");
      appendCell(row, item.target_value, "case-url-cell");
      appendCell(row, item.merged_at || "—");
      appendCell(row, item.undone_at ? "UNDONE" : "ACTIVE", "review-state " + (item.undone_at ? "unverified" : "confirmed"));
      const actions = document.createElement("td");
      if (item.can_undo) {
        actions.append(intelActionButton("Undo merge", () => undoEntityMerge(item.id, item.source_value, item.target_value)));
      } else {
        actions.textContent = item.undone_at ? "Audit retained" : "Undo newer merge first";
      }
      row.append(actions);
      mergeBody.append(row);
    });
  }
}

async function confirmEntityMerge(sourceId, targetId, sourceValue, targetValue) {
  if (!window.confirm(
    "Merge " + sourceValue + " into " + targetValue + "?\n\n" +
    "Evidence observations and relationships will be copied or rewired to the canonical entity. " +
    "The original entity and evidence records will be retained, and this merge can be undone."
  )) return;
  try {
    const result = await api().merge_entities(caseId(), Number(sourceId), Number(targetId));
    await refreshEntityReviewData(Number(targetId));
    $("intel-case-status").textContent = "Merge recorded · " + result.rewired_relationship_count +
      " relationship(s) reviewed. Original records retained.";
  } catch (error) {
    $("intel-case-status").textContent = "Entity merge failed: " + error.message;
  }
}

async function undoEntityMerge(mergeId, sourceValue, targetValue) {
  if (!window.confirm("Undo merge of " + sourceValue + " into " + targetValue + "? Original relationship states and evidence links will be restored.")) return;
  try {
    await api().undo_entity_merge(caseId(), Number(mergeId));
    await refreshEntityReviewData();
    $("intel-case-status").textContent = "Merge undone. Original entity and relationship records restored.";
  } catch (error) {
    $("intel-case-status").textContent = "Undo failed: " + error.message;
  }
}

$("intel-entity-review-save").onclick = async () => {
  if (!selectedIntelEntityId) return;
  const status = $("intel-entity-review-status").value;
  const note = $("intel-entity-review-note").value;
  try {
    await api().set_entity_verification(caseId(), selectedIntelEntityId, status, note);
    $("intel-entity-review-message").textContent = "Review saved.";
    await refreshEntityReviewData(selectedIntelEntityId);
  } catch (error) {
    $("intel-entity-review-message").textContent = error.message;
  }
};

$("intel-link-create").onclick = async () => {
  const sourceId = Number(selectedIntelEntityId);
  const targetId = Number($("intel-link-target").value);
  const evidenceId = Number($("intel-link-evidence").value);
  const type = $("intel-link-type").value;
  const note = $("intel-link-note").value;
  if (!sourceId || !targetId || !evidenceId) {
    $("intel-link-message").textContent = "Choose a target entity and verified supporting evidence.";
    return;
  }
  try {
    await api().create_manual_relationship(caseId(), sourceId, targetId, type, evidenceId, note);
    $("intel-link-message").textContent = "Confirmed relationship created and linked to evidence.";
    $("intel-link-note").value = "";
    await refreshEntityReviewData(sourceId);
  } catch (error) {
    $("intel-link-message").textContent = error.message;
  }
};

$("intel-link-target").addEventListener("change", () => {});
$("intel-detail-close").onclick = () => { $("intel-detail-panel").hidden = true; };
$("intel-search").addEventListener("input", renderIntelTables);
$("intel-entity-type").addEventListener("change", renderIntelTables);
$("intel-relation-type").addEventListener("change", renderIntelTables);
$("intel-verification-status").addEventListener("change", renderIntelTables);

async function loadEntityIntelligence() {
  const id = caseId();
  $("intel-case-status").textContent = id ? "Loading active case..." : "Choose an active case.";
  $("intel-detail-panel").hidden = true;
  selectedIntelEntityId = 0;
  currentIntelData = id ? await api().case(id) : {
    evidence: [], entities: [], relationships: [], events: []
  };
  $("intel-case-status").textContent = id
    ? $("case").selectedOptions[0]?.textContent || ("Case " + id)
    : "Choose or create a case in the left sidebar.";
  renderIntelTables();
  setIntelView("entities");
}
window.loadEntityIntelligence = loadEntityIntelligence;

async function loadCase() {
  const id = caseId();
  const data = id ? await api().case(id) :
    { findings: [], links: [], pages: [], pinned_terms: [], matched_pages: 0,
      evidence: [], entities: [], relationships: [], events: [] };
  const pages = data.pages || [];
  const terms = data.pinned_terms || [];
  $("casenote").textContent = id
    ? `${data.findings.length} saved results · ${pages.length} crawled URLs · ${data.matched_pages || 0} pages match pinned words. Matched URL nodes are highlighted on the map.`
    : "Choose or create a case first.";
  $("export").disabled = !id;
  renderPinnedTerms(terms, id);
  drawMap(data.links || [], pages);
  drawCaseTable(data.links || [], pages);
  renderCaseIntelligence(data);
  $("evidence-detail-panel").hidden = true;
  $("evidence-detail-panel").open = false;

  $("findings").replaceChildren(...data.findings.map(f => {
    const box = document.createElement("section");
    const title = document.createElement("strong");
    title.textContent = `${f.tool}: ${f.target} (${f.found})`;
    box.append(title);
    if (f.tool === "page") {
      const note = document.createElement("p");
      note.textContent = f.output + " Open the Crawled URLs section below to inspect HTML and pinned-word matches.";
      box.append(note);
    } else {
      const out = document.createElement("pre");
      out.textContent = f.output;
      box.append(out);
    }
    return box;
  }));

  const pageHost = $("case-pages");
  pageHost.replaceChildren();
  if (pages.length) {
    const section = document.createElement("section");
    const heading = document.createElement("strong");
    heading.textContent = "Crawled URLs · " + pages.length;
    section.append(heading);
    pages.forEach(page => section.append(renderPage(page, terms)));
    pageHost.append(section);
  }
}

$("entity-search").addEventListener("input", () => {
  if (currentCaseSnapshot && !$("cases").hidden) {
    renderCaseIntelligence(currentCaseSnapshot);
  }
});

$("case").onchange = () => {
  if (!$("cases").hidden) loadCase();
  if (!$("intelligence").hidden) loadEntityIntelligence();
  if (!$("changes").hidden && typeof window.loadChangeHistory === "function") loadChangeHistory();
  if (!$("browser").hidden && typeof window.refreshBrowserCasePanel === "function") {
    window.refreshBrowserCasePanel();
  }
};
$("addcase").onclick = async () => {
  if (!$("casename").value.trim()) return $("casename").focus();
  const id = await api().new_case($("casename").value);
  $("casename").value = "";
  await loadCases(id);
  if (!$("cases").hidden) loadCase();
  if (!$("intelligence").hidden) loadEntityIntelligence();
  if (!$("changes").hidden && typeof window.loadChangeHistory === "function") loadChangeHistory();
  if (!$("browser").hidden && typeof window.refreshBrowserCasePanel === "function") {
    window.refreshBrowserCasePanel();
  }
};
$("pinword").onclick = async () => {
  if (!caseId()) return $("casenote").textContent = "Select or create a case before pinning words.";
  const term = $("pinnedword").value.trim();
  if (!term) return $("pinnedword").focus();
  await api().pin_term(caseId(), term);
  $("pinnedword").value = "";
  await loadCase();
};
$("pinnedword").addEventListener("keydown", event => {
  if (event.key === "Enter") $("pinword").click();
});
$("export").onclick = async () => {
  $("casenote").textContent = "Saving case report...";
  try {
    $("casenote").textContent = "Saved to " + await api().export(caseId());
  } catch (error) {
    $("casenote").textContent = "Export failed: " + error.message;
  }
};
$("all").onclick = () => ["dns", "whois", "mail", "headers", "subdomains", "page"].forEach(tool =>
  document.querySelector(`[data-tool="${tool}"]`).click());

if (window.pywebview && window.pywebview.api) loadCases(0);
else window.addEventListener("pywebviewready", () => loadCases(0));
