import http.server, functools, sys
class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-cache"); super().end_headers()
http.server.test(functools.partial(H, directory=sys.path[0]), port=8140, bind="127.0.0.1")
