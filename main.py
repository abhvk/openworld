import webview
from backend import Api

webview.create_window("OpenWorld", "index.html", js_api=Api(), width=1200, height=800)
webview.start(private_mode=False, http_server=True, http_port=23948)
