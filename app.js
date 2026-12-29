const $ = id => document.getElementById(id);
const commands = ["ping", "nslookup", "tracert"];
let history = JSON.parse(localStorage.getItem("history") || "[]");

function drawHistory() {
  $("history").replaceChildren(...history.map(t => {
    const li = document.createElement("li");
    li.textContent = t;
    li.onclick = () => $("target").value = t;
    return li;
  }));
  localStorage.setItem("history", JSON.stringify(history));
}

async function run(tool, label) {
  const target = $("target").value.trim();
  if (!target) return $("target").focus();
  const card = document.createElement("section");
  const title = document.createElement("strong");
  const out = document.createElement("pre");
  title.textContent = `${label}: ${target} (${new Date().toLocaleString()})`;
  out.textContent = "Working...";
  card.append(title, out);
  $("results").prepend(card);
  try {
    const api = window.pywebview.api;
    out.textContent = commands.includes(tool) ? await api.command(tool, target) : await api[tool](target);
    history = [target, ...history.filter(t => t !== target)].slice(0, 20);
    drawHistory();
  } catch (e) {
    out.textContent = "Failed: " + e.message;
  }
}

document.querySelectorAll("[data-tool]").forEach(b => b.onclick = () => run(b.dataset.tool, b.textContent));
$("clear").onclick = () => { history = []; drawHistory(); };
drawHistory();
