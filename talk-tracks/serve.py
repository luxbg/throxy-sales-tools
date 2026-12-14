# Serves dist/ at http://localhost:8787 (run at login by com.example.talktracks). 8765 is the automute bridge: don't use it.
import http.server, functools, pathlib
class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-cache"); super().end_headers()
http.server.test(functools.partial(H, directory=str(pathlib.Path(__file__).parent / "dist")), port=8787, bind="127.0.0.1")
