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

function shortNodeLabel(value) {
  try {
    const url = new URL(value);
    const label = url.host + url.pathname;
    return label.length > 34 ? label.slice(0, 31) + "…" : label;
  } catch {
    return value.length > 34 ? value.slice(0, 31) + "…" : value;
  }
}

function drawMap(links, pages = []) {
  const pageByUrl = new Map(pages.map(page => [page.url, page]));
  const nodes = [...new Set([...links.flat(), ...pages.map(page => page.url)])];
  const sources = new Set(links.map(link => link[0]));
  const levels = new Map();
  nodes.forEach(node => {
    const page = pageByUrl.get(node);
    levels.set(node, page ? Math.max(0, Math.min(3, Number(page.depth) || 0)) : (sources.has(node) ? 0 : 1));
  });
  const rings = new Map();
  nodes.forEach(node => {
    const level = levels.get(node);
    if (!rings.has(level)) rings.set(level, []);
    rings.get(level).push(node);
  });

  const positions = new Map();
  for (const [level, ring] of rings.entries()) {
    if (level === 0 && ring.length === 1) {
      positions.set(ring[0], [550, 380]);
      continue;
    }
    const radius = level === 0 ? 82 : 112 + (level - 1) * 92;
    ring.forEach((node, index) => {
      const angle = (2 * Math.PI * index / ring.length) - Math.PI / 2;
      positions.set(node, [550 + radius * Math.cos(angle), 380 + radius * Math.sin(angle)]);
    });
  }

  const lines = [];
  links.forEach(([source, target]) => {
    const a = positions.get(source), b = positions.get(target);
    if (a && b) lines.push(svgNode("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }));
  });
  const dots = nodes.map(node => {
    const [x, y] = positions.get(node);
    const page = pageByUrl.get(node);
    const matched = Boolean(page?.matches?.length);
    const isRoot = page ? Number(page.depth) === 0 : sources.has(node);
    const group = svgNode("g", {});
    const rectClass = [isRoot ? "main" : "", matched ? "matched" : ""].filter(Boolean).join(" ");
    group.append(svgNode("rect", { x: x - 5, y: y - 5, width: 10, height: 10, class: rectClass }));
    const text = svgNode("text", { x: x + 9, y: y + 4 });
    text.textContent = shortNodeLabel(node);
    group.append(text);
    const tooltip = svgNode("title", {});
    tooltip.textContent = node + (matched ? "\\nPinned matches: " + page.matches.join(", ") : "");
    group.append(tooltip);
    group.onclick = () => {
      $("target").value = node;
      if (typeof updateLookupBreakdown === "function") updateLookupBreakdown();
      show("lookup");
    };
    return group;
  });
  $("map").replaceChildren(...lines, ...dots);
}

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

async function loadCase() {
  const id = caseId();
  const data = id ? await api().case(id) :
    { findings: [], links: [], pages: [], pinned_terms: [], matched_pages: 0 };
  const pages = data.pages || [];
  const terms = data.pinned_terms || [];
  $("casenote").textContent = id
    ? `${data.findings.length} saved results · ${pages.length} crawled URLs · ${data.matched_pages || 0} pages match pinned words. Matched URL nodes are highlighted on the map.`
    : "Choose or create a case first.";
  $("export").disabled = !id;
  renderPinnedTerms(terms, id);
  drawMap(data.links || [], pages);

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

$("case").onchange = () => { if (!$("cases").hidden) loadCase(); };
$("addcase").onclick = async () => {
  if (!$("casename").value.trim()) return $("casename").focus();
  const id = await api().new_case($("casename").value);
  $("casename").value = "";
  await loadCases(id);
  if (!$("cases").hidden) loadCase();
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
