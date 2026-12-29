window.openBrowserUrl = url => {
  show("browser");
  return window.pywebview.api.open_browser_url(String(url || ""));
};
