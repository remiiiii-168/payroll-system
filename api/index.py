import base64, hmac, os, sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from server import Handler, initialize

ready = False

class handler(Handler):
    def parse_request(self):
        global ready
        if not super().parse_request(): return False
        # vercel.json passes the original address in ?path=
        query = parse_qs(urlparse(self.path).query)
        if "path" in query:
            extra = "&".join(f"{k}={v[0]}" for k, v in query.items() if k != "path")
            self.path = query["path"][0] + ("?" + extra if extra else "")
        # block other websites from changing data with your saved login
        origin = self.headers.get("Origin")
        if self.command != "GET" and origin and urlparse(origin).netloc != self.headers.get("Host"):
            self.send_error(403)
            return False
        password = os.environ.get("APP_PASSWORD", "")
        expected = b"Basic " + base64.b64encode(f"admin:{password}".encode())
        given = self.headers.get("Authorization", "").encode()
        if not password or not hmac.compare_digest(given, expected):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Payroll"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        if not os.environ.get("DATABASE_URL"):
            self.send_error(500, "DATABASE_URL is not set")
            return False
        if not ready:
            initialize(); ready = True
        return True
