/* Local pywebview-compatible promise API backed by Qt WebChannel.
   Remote browser tabs do not load this file and never receive this bridge. */
(() => {
  const pending = new Map();
  const queued = [];
  let sequence = 0;
  let host = null;
  let ready = false;

  function finish(requestId, payloadText) {
    const item = pending.get(String(requestId));
    if (!item) return;
    pending.delete(String(requestId));
    let payload;
    try { payload = JSON.parse(payloadText); }
    catch {
      item.reject(new Error("OpenWorld returned an invalid bridge response."));
      return;
    }
    if (payload.ok) item.resolve(payload.value);
    else item.reject(new Error(payload.error || "OpenWorld action failed."));
  }

  function send(item) {
    pending.set(item.id, item);
    host.invoke(item.id, item.method, JSON.stringify(item.args));
  }

  function invoke(method, args) {
    return new Promise((resolve, reject) => {
      const item = { id: String(++sequence), method, args, resolve, reject };
      if (ready && host) send(item);
      else queued.push(item);
    });
  }

  window.pywebview = {
    api: new Proxy({}, {
      get(_target, property) {
        if (typeof property !== "string" || property.startsWith("_")) return undefined;
        return (...args) => invoke(property, args);
      }
    })
  };

  if (typeof QWebChannel !== "function" || !window.qt?.webChannelTransport) {
    console.error("OpenWorld Qt WebChannel is not available.");
    return;
  }

  new QWebChannel(window.qt.webChannelTransport, channel => {
    host = channel.objects.openworld;
    host.requestFinished.connect(finish);
    ready = true;
    while (queued.length) send(queued.shift());
    window.dispatchEvent(new Event("pywebviewready"));
  });
})();
