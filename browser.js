const browserHistory = [];
let browserHistoryIndex = -1;
let browserLoadTimer = null;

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

function updateBrowserHistoryControls() {
  $("browser-back").disabled = browserHistoryIndex <= 0;
  $("browser-forward").disabled = browserHistoryIndex < 0 ||
    browserHistoryIndex >= browserHistory.length - 1;
}

function navigateBrowser(raw, addHistory = true) {
  let url;
  try {
    url = normalizeBrowserUrl(raw);
  } catch (error) {
    $("browser-status").textContent = error.message;
    $("browser-address").focus();
    return false;
  }

  if (addHistory) {
    browserHistory.splice(browserHistoryIndex + 1);
    browserHistory.push(url);
    browserHistoryIndex = browserHistory.length - 1;
  }
  $("browser-address").value = url;
  $("browser-status").textContent = "Loading " + url;
  $("browser-frame").src = url;
  updateBrowserHistoryControls();
  return true;
}

window.openBrowserUrl = url => {
  show("browser");
  $("browser-address").value = url;
  navigateBrowser(url, true);
};

$("browser-go").onclick = () => navigateBrowser($("browser-address").value, true);
$("browser-address").addEventListener("keydown", event => {
  if (event.key === "Enter") navigateBrowser($("browser-address").value, true);
});
$("browser-back").onclick = () => {
  if (browserHistoryIndex <= 0) return;
  browserHistoryIndex--;
  navigateBrowser(browserHistory[browserHistoryIndex], false);
};
$("browser-forward").onclick = () => {
  if (browserHistoryIndex >= browserHistory.length - 1) return;
  browserHistoryIndex++;
  navigateBrowser(browserHistory[browserHistoryIndex], false);
};
$("browser-reload").onclick = () => {
  if (browserHistoryIndex < 0) return;
  $("browser-status").textContent = "Reloading...";
  $("browser-frame").src = browserHistory[browserHistoryIndex];
};
$("browser-frame").addEventListener("load", () => {
  if (browserLoadTimer) clearTimeout(browserLoadTimer);
  $("browser-status").textContent =
    "Frame loaded. A blank or blocked page may restrict embedded viewing.";
});
$("browser-open-external").onclick = async () => {
  const url = $("browser-address").value.trim();
  try {
    const result = await window.pywebview.api.open_external_url(url);
    $("browser-status").textContent = result.opened
      ? "Opened in your default browser."
      : "The external browser did not open the URL.";
  } catch (error) {
    $("browser-status").textContent = "Could not open externally: " + error.message;
  }
};
$("browser-use-lookup").onclick = () => {
  const target = $("target").value.trim();
  if (!target) {
    $("browser-status").textContent = "Enter a URL in Lookup first.";
    return;
  }
  navigateBrowser(target, true);
};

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
      url => navigateBrowser(url, true),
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
