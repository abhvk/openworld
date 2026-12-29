const browserPage = { snapshot: null, busy: false };

function normalizeBrowserUrl(raw) {
  let value = String(raw || "").trim();
  if (!value) throw new Error("Enter a website address.");
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(value)) value = "https://" + value;
  const url = new URL(value);
  if (!["http:", "https:"].includes(url.protocol)) {
    throw new Error("Only HTTP and HTTPS websites can be opened here.");
  }
  if (!url.hostname || url.username || url.password) {
    throw new Error("Enter a valid website address without embedded credentials.");
  }
  return url.href;
}

function browserSetStatus(message) {
  $("browser-status").textContent = message;
}

function browserFieldName(field) {
  return field.label || field.name || field.id || field.placeholder || "(unnamed control)";
}

function renderPageInventory(analysis) {
  if (!analysis) return;
  const counts = analysis.counts || {};
  $("browser-page-url").textContent = analysis.url || "No page loaded.";
  $("browser-form-count").textContent = String(counts.forms || 0);
  $("browser-input-count").textContent = String(counts.inputs || 0);
  $("browser-visible-count").textContent = String(counts.visible_inputs || 0);
  $("browser-hidden-count").textContent = String(counts.hidden_inputs || 0);

  const forms = Array.isArray(analysis.forms_detail) ? analysis.forms_detail : [];
  const formHost = $("browser-form-list");
  if (!forms.length) {
    formHost.textContent = "No forms detected on this page.";
  } else {
    formHost.replaceChildren(...forms.map(form => {
      const line = document.createElement("div");
      line.className = "browser-form-row";
      const title = document.createElement("strong");
      title.textContent = "Form " + (form.index + 1) + " · " + form.method +
        " · " + form.fields.length + " control(s)";
      const action = document.createElement("span");
      action.textContent = form.action_display || form.action || "(current page)";
      const flags = document.createElement("small");
      flags.textContent = form.safe_get_candidate
        ? "Same-origin GET · " + form.fields.filter(field => field.testable).length + " eligible field(s)"
        : form.method !== "GET" ? "Inventory only · form is not GET"
          : !form.same_origin ? "Inventory only · cross-origin action"
            : form.sensitive_action || form.sensitive_hidden_count || form.required_hidden_count
              ? "Inventory only · sensitive/required hidden token"
              : "Inventory only · no eligible GET fields";
      line.append(title, action, flags);
      return line;
    }));
  }

  const fields = Array.isArray(analysis.fields) ? analysis.fields : [];
  $("browser-field-rows").replaceChildren(...fields.map(field => {
    const tr = document.createElement("tr");
    const formCell = tr.insertCell();
    formCell.textContent = field.form_index >= 0 ? String(field.form_index + 1) : "—";
    const nameCell = tr.insertCell();
    nameCell.textContent = browserFieldName(field);
    nameCell.title = field.id ? "id=" + field.id : field.name || "";
    tr.insertCell().textContent = field.type || field.tag || "";
    const visibility = tr.insertCell();
    visibility.textContent = field.visible ? "Visible" : "Hidden";
    visibility.className = field.visible ? "ok" : "muted";
    const flags = [];
    if (field.required) flags.push("required");
    if (field.disabled) flags.push("disabled");
    if (field.readonly) flags.push("readonly");
    if (field.testable) flags.push("GET testable");
    tr.insertCell().textContent = flags.join(" · ") || "—";
    return tr;
  }));
}

function applyBrowserSnapshot(snapshot, options = {}) {
  if (!snapshot) return;
  browserPage.snapshot = snapshot;
  if (snapshot.screenshot) {
    $("browser-shot").src = snapshot.screenshot;
    $("sqli-browser-shot").src = snapshot.screenshot;
  }
  if (snapshot.url) $("browser-address").value = snapshot.url;
  browserSetStatus(snapshot.title ? snapshot.title + " · " + snapshot.url : (snapshot.url || "Ready"));
  $("sqli-browser-status").textContent =
    (snapshot.title || "Page loaded") + " · " + (snapshot.url || "");
  renderPageInventory(snapshot.analysis);
  $("browser-back").disabled = !snapshot.can_back;
  $("browser-forward").disabled = false;
}

async function withBrowserAction(action, statusText) {
  if (browserPage.busy) return;
  browserPage.busy = true;
  if (statusText) browserSetStatus(statusText);
  try {
    const snapshot = await action();
    applyBrowserSnapshot(snapshot);
  } catch (error) {
    browserSetStatus("Browser error: " + error.message);
  } finally {
    browserPage.busy = false;
  }
}

function navigateBrowser(raw) {
  let url;
  try {
    url = normalizeBrowserUrl(raw);
  } catch (error) {
    browserSetStatus(error.message);
    $("browser-address").focus();
    return;
  }
  $("browser-address").value = url;
  withBrowserAction(() => window.pywebview.api.browser_navigate(url), "Loading with Playwright...");
}

window.openBrowserUrl = url => {
  show("browser");
  $("browser-address").value = url;
  navigateBrowser(url);
};

$("browser-go").onclick = () => navigateBrowser($("browser-address").value);
$("browser-address").addEventListener("keydown", event => {
  if (event.key === "Enter") navigateBrowser($("browser-address").value);
});
$("browser-back").onclick = () => withBrowserAction(
  () => window.pywebview.api.browser_back(), "Going back..."
);
$("browser-forward").onclick = () => withBrowserAction(
  () => window.pywebview.api.browser_forward(), "Going forward..."
);
$("browser-reload").onclick = () => withBrowserAction(
  () => window.pywebview.api.browser_reload(), "Reloading..."
);
$("browser-open-external").onclick = async () => {
  const url = $("browser-address").value.trim();
  try {
    const result = await window.pywebview.api.open_external_url(url);
    browserSetStatus(result.opened ? "Opened in your default browser." : "The external browser did not open the URL.");
  } catch (error) {
    browserSetStatus("Could not open externally: " + error.message);
  }
};
$("browser-use-lookup").onclick = () => {
  const target = $("target").value.trim();
  if (!target) {
    browserSetStatus("Enter a URL in Lookup first.");
    return;
  }
  navigateBrowser(target);
};

const browserSurface = $("browser-surface");
browserSurface.addEventListener("click", event => {
  if (!browserPage.snapshot?.screenshot || browserPage.busy) return;
  const rect = $("browser-shot").getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  browserPage.busy = true;
  browserSetStatus("Interacting with page...");
  window.pywebview.api.browser_click(x, y, rect.width, rect.height)
    .then(snapshot => applyBrowserSnapshot(snapshot))
    .catch(error => browserSetStatus("Page interaction failed: " + error.message))
    .finally(() => { browserPage.busy = false; });
});
browserSurface.addEventListener("wheel", event => {
  if (!browserPage.snapshot?.screenshot || browserPage.busy) return;
  event.preventDefault();
  browserPage.busy = true;
  window.pywebview.api.browser_scroll(event.deltaX, event.deltaY)
    .then(snapshot => applyBrowserSnapshot(snapshot))
    .catch(error => browserSetStatus("Scroll failed: " + error.message))
    .finally(() => { browserPage.busy = false; });
}, { passive: false });
browserSurface.addEventListener("keydown", event => {
  if (!browserPage.snapshot?.screenshot || browserPage.busy) return;
  if (event.ctrlKey || event.altKey || event.metaKey) return;
  if (event.key.length === 1) {
    event.preventDefault();
    browserPage.busy = true;
    window.pywebview.api.browser_type(event.key)
      .then(snapshot => applyBrowserSnapshot(snapshot))
      .catch(error => browserSetStatus("Typing failed: " + error.message))
      .finally(() => { browserPage.busy = false; });
  } else if (["Enter", "Backspace", "Tab", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Delete", "Home", "End", "PageUp", "PageDown", "Space"].includes(event.key)) {
    event.preventDefault();
    browserPage.busy = true;
    const key = event.key === " " ? "Space" : event.key;
    window.pywebview.api.browser_press(key)
      .then(snapshot => applyBrowserSnapshot(snapshot))
      .catch(error => browserSetStatus("Key action failed: " + error.message))
      .finally(() => { browserPage.busy = false; });
  }
});

function renderBrowserSideList(host, values, emptyText, onClick, className) {
  host.replaceChildren();
  if (!values.length) {
    host.textContent = emptyText;
    return;
  }
  values.forEach(value => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = value;
    button.title = value;
    button.onclick = () => onClick(value);
    host.append(button);
  });
}

async function refreshBrowserCasePanel() {
  const selected = Number($("case").value) || 0;
  const caseName = selected ? $("case").selectedOptions[0]?.textContent || "Active case" : "No case selected";
  $("browser-case-name").textContent = caseName;
  if (!selected) {
    $("browser-pinned-count").textContent = "0";
    $("browser-link-count").textContent = "0";
    $("browser-page-count").textContent = "0";
    $("browser-match-count").textContent = "0";
    renderBrowserSideList($("browser-pinned-list"), [], "No pinned words.", () => {}, "browser-chip");
    renderBrowserSideList($("browser-linked-list"), [], "No linked URLs.", () => {}, "browser-link");
    return;
  }
  try {
    const data = await window.pywebview.api.case(selected);
    const terms = Array.isArray(data.pinned_terms) ? data.pinned_terms : [];
    const pages = Array.isArray(data.pages) ? data.pages : [];
    const urls = new Set(pages.map(page => page.url).filter(Boolean));
    (data.links || []).flat().forEach(value => {
      const candidate = String(value || "");
      if (/^https?:\/\//i.test(candidate)) urls.add(candidate);
    });
    const linkedUrls = [...urls].sort((a, b) => a.localeCompare(b));
    $("browser-pinned-count").textContent = String(terms.length);
    $("browser-link-count").textContent = String(linkedUrls.length);
    $("browser-page-count").textContent = String(pages.length);
    $("browser-match-count").textContent = String(data.matched_pages || 0);
    renderBrowserSideList(
      $("browser-pinned-list"), terms, "No pinned words.",
      () => {
        $("map-search").value = "";
        $("map-matches-only").checked = true;
        show("cases");
      },
      "browser-chip"
    );
    renderBrowserSideList(
      $("browser-linked-list"), linkedUrls.slice(0, 80), "No linked URLs in this case.",
      url => navigateBrowser(url),
      "browser-link"
    );
    if (linkedUrls.length > 80) {
      const note = document.createElement("p");
      note.className = "browser-side-note";
      note.textContent = "Showing first 80 of " + linkedUrls.length + " URLs.";
      $("browser-linked-list").append(note);
    }
  } catch (error) {
    $("browser-case-name").textContent = caseName + " · " + error.message;
  }
}

window.refreshBrowserCasePanel = refreshBrowserCasePanel;
window.renderSqliBrowserSnapshot = snapshot => {
  browserPage.snapshot = snapshot;
  applyBrowserSnapshot(snapshot);
};
window.renderPageInventory = renderPageInventory;
