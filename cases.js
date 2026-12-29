const api = () => window.pywebview.api;
const caseId = () => Number($("case").value) || 0;

async function loadCases(selected = caseId()) {
  const list = await api().cases();
  $("case").replaceChildren(new Option("No case (not saved)", 0), ...list.map(c => new Option(c.name, c.id)));
  $("case").value = selected;
}

function drawMap(links) {
  const nodes = [...new Set(links.flat())];
  const sources = new Set(links.map(l => l[0]));
  const at = {};
  [nodes.filter(n => sources.has(n)), nodes.filter(n => !sources.has(n))].forEach((ring, level) =>
    ring.forEach((n, i) => {
      const angle = 2 * Math.PI * i / ring.length;
      const radius = level ? 270 : ring.length > 1 ? 110 : 0;
      at[n] = [450 + radius * 1.4 * Math.cos(angle), 320 + radius * Math.sin(angle)];
    }));
  const make = (tag, attrs) => {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return el;
  };
  const lines = links.map(([a, b]) => make("line", { x1: at[a][0], y1: at[a][1], x2: at[b][0], y2: at[b][1] }));
  const dots = nodes.map(n => {
    const [x, y] = at[n], g = make("g", {});
    const text = make("text", { x: x + 8, y: y + 4 });
    text.textContent = n;
    g.append(make("rect", { x: x - 5, y: y - 5, width: 10, height: 10, class: sources.has(n) ? "main" : "" }), text);
    g.onclick = () => { $("target").value = n; show("lookup"); };
    return g;
  });
  $("map").replaceChildren(...lines, ...dots);
}

async function loadCase() {
  const id = caseId();
  const data = id ? await api().case(id) : { findings: [], links: [] };
  $("casenote").textContent = id ? `${data.findings.length} saved results. Click a node to look it up.` : "Choose or create a case first.";
  $("export").disabled = !id;
  drawMap(data.links);
  $("findings").replaceChildren(...data.findings.map(f => {
    const box = document.createElement("section");
    const title = document.createElement("strong");
    const out = document.createElement("pre");
    title.textContent = `${f.tool}: ${f.target} (${f.found})`;
    out.textContent = f.output;
    box.append(title, out);
    return box;
  }));
}

$("case").onchange = () => { if (!$("cases").hidden) loadCase(); };
$("addcase").onclick = async () => {
  if (!$("casename").value.trim()) return $("casename").focus();
  const id = await api().new_case($("casename").value);
  $("casename").value = "";
  await loadCases(id);
  if (!$("cases").hidden) loadCase();
};
$("export").onclick = async () => $("casenote").textContent = "Saved to " + await api().export(caseId());
$("all").onclick = () => ["dns", "whois", "mail", "headers", "subdomains"].forEach(t =>
  document.querySelector(`[data-tool="${t}"]`).click());
if (window.pywebview && window.pywebview.api) loadCases(0);
else window.addEventListener("pywebviewready", () => loadCases(0));
