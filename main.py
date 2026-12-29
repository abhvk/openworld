import webview
from backend import Api

api = Api()
window = webview.create_window("OpenWorld", "index.html", js_api=api, width=1200, height=800)
window.events.closed += api.shutdown
webview.start(private_mode=False, http_server=True, http_port=23948)
