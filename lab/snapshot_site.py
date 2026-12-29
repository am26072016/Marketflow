"""View-only copy of the whole tool in docs/, for GitHub Pages.
With app.py running: python -m lab.snapshot_site, browse http://localhost:8811 through everything you want
to share, then press Ctrl+C. Broker routes (/api/rt/...) are never forwarded or saved."""
import re, shutil, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS, API = ROOT / "docs", ROOT / "docs" / "api"
APP = "http://localhost:8810"
name = lambda path: re.sub(r"[^A-Za-z0-9]+", "_", path)[:180] + ".json"

SHIM = """<script>
if (!window.__snap) {
  window.__snap = true;
  const real = window.fetch.bind(window);
  window.fetch = (u, o) => {
    if (typeof u !== "string" || !u.startsWith("/")) return real(u, o);
    const p = new URL(u, "http://x"), page = p.pathname.slice(1).replace(/\\.html$/, "");
    if (["lab", "sector", "smart"].includes(page)) return real(page + ".html");
    const file = "api/" + (p.pathname + p.search).replace(/[^A-Za-z0-9]+/g, "_").slice(0, 180) + ".json";
    const none = () => new Response('{"error":"not included in this view-only copy"}', {status: 404});
    if ((o && o.method === "POST") || p.pathname.startsWith("/api/rt/")) return Promise.resolve(none());
    return real(file).then(r => r.ok ? r : none());
  };
  window.EventSource = class { addEventListener() {} close() {} };
  addEventListener("DOMContentLoaded", () => document.body.insertAdjacentHTML("afterbegin",
    '<div style="padding:6px;text-align:center;background:#8883">View-only snapshot, not live. Educational only, not investment advice.</div>'));
}
</script>"""


class Recorder(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/rt/"):
            return self.send_error(404)
        try:
            with urllib.request.urlopen(APP + self.path, timeout=120) as r:
                code, kind, body = r.status, r.headers.get("Content-Type"), r.read()
        except urllib.error.HTTPError as x:
            code, kind, body = x.code, x.headers.get("Content-Type"), x.read()
        except OSError:
            return self.send_error(502, "Is app.py running?")
        if code == 200 and self.path.startswith("/api/"):
            (API / name(self.path)).write_bytes(body)
            print("saved", self.path, flush=True)
        self.send_response(code)
        self.send_header("Content-Type", kind or "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def pages():
    for p in (ROOT / "web").glob("*.html"):
        s = p.read_text(encoding="utf-8")
        s, n = re.subn(r"<head[^>]*>", lambda m: m.group(0) + SHIM, s, count=1)
        (DOCS / p.name).write_text(s if n else SHIM + s, encoding="utf-8")
    (DOCS / ".nojekyll").touch()


if __name__ == "__main__":
    shutil.rmtree(API, ignore_errors=True)
    API.mkdir(parents=True)
    pages()
    print("Browse http://localhost:8811 , then press Ctrl+C", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", 8811), Recorder).serve_forever()
    except KeyboardInterrupt:
        print(f"saved {len(list(API.iterdir()))} data files in docs")
