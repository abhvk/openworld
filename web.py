import os
import webview

webview.create_window("OpenWorld", os.path.abspath("index.html"), width=1200, height=800)
webview.start(private_mode=False, http_server=True, http_port=23948)
