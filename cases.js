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
