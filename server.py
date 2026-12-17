from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import webbrowser
import sys
from agent import ROOT, ask

HOST = "127.0.0.1"
PORT = 8799
BASE = f"http://{HOST}:{PORT}"

class Chat(BaseHTTPRequestHandler):
    def send(self, content, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != BASE[7:]:
            return self.send_error(404)
        self.send((ROOT/"index.html").read_bytes(), "text/html")

    def do_POST(self):
        if (self.path != "/chat" or self.headers.get("Host") != BASE[7:]
                or self.headers.get("Origin", BASE) != BASE
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n <= 50000:
                raise ValueError()
            history = json.loads(self.rfile.read(n))
            if not isinstance(history,list) or not history or history[-1]["role"] != "user":
                raise ValueError()
            history = [dict(role=m["role"],content=m["content"][:1000]) for m in history
                       if m["role"] in ("user","assistant") and isinstance(m["content"],str)]
        except (ValueError,TypeError,KeyError):
            return self.send_error(400)
        self.send(json.dumps(ask(history)).encode(), "application/json")

if __name__ == "__main__":
    with ThreadingHTTPServer((HOST,PORT),Chat) as server:
        print(BASE, flush=True)
        if "--quiet" not in sys.argv:
            webbrowser.open(BASE)
        server.serve_forever()
