"""Company payroll: API and web server (Postgres online, SQLite on your computer)."""
import json, math, os, sqlite3
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import payroll

ROOT = Path(__file__).resolve().parent
DB = ROOT / "payroll.db"

class Row(dict):
    def __getitem__(self, k): return list(self.values())[k] if isinstance(k, int) else super().__getitem__(k)

class Postgres:
    """Gives a psycopg connection the few sqlite3 methods this app uses."""
    def __init__(self, url):
        import psycopg
        self.db = psycopg.connect(url, row_factory=lambda cur: lambda values: Row(zip([c.name for c in cur.description or []], values)))
    def __enter__(self): return self
    def __exit__(self, error, *rest):
        self.db.rollback() if error else self.db.commit()
        self.db.close()
    def execute(self, sql, args=()):
        insert = sql.startswith("INSERT") and "tax_profiles" not in sql
        cur = self.db.execute(sql.replace("?", "%s") + (" RETURNING id" if insert else ""), list(args))
        if not insert: return cur
        result = type("Result", (), {})(); result.lastrowid = cur.fetchone()["id"]; return result
    def executemany(self, sql, rows):
        self.db.cursor().executemany(sql.replace("?", "%s"), rows)
    def executescript(self, sql):
        self.db.execute("SELECT pg_advisory_xact_lock(1)")
        self.db.execute(sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY").replace("REAL", "DOUBLE PRECISION"))

def connect():
    if os.environ.get("DATABASE_URL"): return Postgres(os.environ["DATABASE_URL"])
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    return db

# Sections saved in the shared "records" table, with their allowed fields
SECTIONS = {"projects": ["name","owner","status","due"], "tasks": ["title","assignee","status","due"],
            "time": ["employee","date","hours","note"], "benefits": ["employee","benefit","start","note"]}

def initialize():
    with connect() as db:
        db.executescript("CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL, department TEXT NOT NULL, role TEXT NOT NULL, salary REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Active', initials TEXT NOT NULL, color TEXT NOT NULL)")
        db.executescript("CREATE TABLE IF NOT EXISTS payroll_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, period TEXT NOT NULL, pay_date TEXT NOT NULL, employees INTEGER NOT NULL, gross REAL NOT NULL, deductions REAL NOT NULL, net REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Paid')")
        db.executescript("CREATE TABLE IF NOT EXISTS records (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, data TEXT NOT NULL)")
        payroll.tables(db)

def clean_employee(data):
    text = {k: str(data[k]).strip() for k in ("name","email","department","role","status")}
    salary = float(data["salary"])
    if not all(text.values()) or text["status"] not in ("Active","Inactive") or not math.isfinite(salary) or salary < 0: raise ValueError
    return {**text, "salary": salary, "initials": "".join(w[0] for w in text["name"].split()[:2]).upper(), "color": "#dce9df"}

class Handler(BaseHTTPRequestHandler):
    def send(self, body, status=200, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()

    def do_GET(self):
        url = urlparse(self.path); path = url.path
        if path == "/":
            return self.send((ROOT / "index.html").read_text(encoding="utf-8").replace("{{COMPANY}}", escape(payroll.COMPANY)), kind="text/html")
        with connect() as db:
            if path == "/payslips":
                sid = parse_qs(url.query).get("id", [""])[0]
                return self.send(payroll.payslips_page(db, int(sid) if sid.isdigit() else None), kind="text/html")
            if path == "/api/data":
                out = {"employees": [dict(r) for r in db.execute("SELECT * FROM employees ORDER BY name").fetchall()],
                       "payroll": [dict(r) for r in db.execute("SELECT * FROM payroll_runs ORDER BY id DESC").fetchall()]}
                for kind in SECTIONS: out[kind] = []
                for r in db.execute("SELECT * FROM records ORDER BY id DESC").fetchall():
                    out[r["kind"]].append({**json.loads(r["data"]), "id": r["id"]})
                return self.send(out)
        self.send({"error": "Not found"}, 404)

    def change(self, method):
        parts = urlparse(self.path).path.strip("/").split("/")
        try:
            if parts == ["tax-profile"]:
                form = parse_qs(self.body())
                with connect() as db: payroll.save_profile(db, form)
                self.send_response(303); self.send_header("Location", "/payslips"); self.send_header("Content-Length", "0")
                return self.end_headers()
            kind = parts[1]; rid = int(parts[2]) if len(parts) > 2 else None
            with connect() as db:
                if kind == "payroll":
                    if method == "DELETE" and rid:
                        db.execute("DELETE FROM payslips WHERE run_id=?", (rid,)); db.execute("DELETE FROM payroll_runs WHERE id=?", (rid,))
                    elif method == "POST":
                        if not db.execute("SELECT 1 FROM employees WHERE status='Active'").fetchone(): return self.send({"error": "Add an active employee first"}, 400)
                        if not payroll.run(db): return self.send({"error": "Payroll for this month already exists"}, 409)
                    else: raise ValueError
                elif kind == "employees":
                    if method == "DELETE": db.execute("DELETE FROM employees WHERE id=?", (rid,))
                    else:
                        e = clean_employee(json.loads(self.body()))
                        if rid: db.execute("UPDATE employees SET " + ",".join(f"{k}=?" for k in e) + " WHERE id=?", [*e.values(), rid])
                        else: db.execute("INSERT INTO employees(" + ",".join(e) + ") VALUES(" + ",".join("?" * len(e)) + ")", list(e.values()))
                elif kind in SECTIONS:
                    if method == "DELETE": db.execute("DELETE FROM records WHERE id=? AND kind=?", (rid, kind))
                    else:
                        data = json.loads(self.body())
                        value = json.dumps({k: str(data.get(k, ""))[:300] for k in SECTIONS[kind]})
                        if rid: db.execute("UPDATE records SET data=? WHERE id=? AND kind=?", (value, rid, kind))
                        else: db.execute("INSERT INTO records(kind,data) VALUES(?,?)", (kind, value))
                else: return self.send({"error": "Not found"}, 404)
            self.send({"ok": True})
        except (ValueError, KeyError, TypeError, IndexError):
            self.send({"error": "Please check the information you entered"}, 400)

    def do_POST(self): self.change("POST")
    def do_PUT(self): self.change("PUT")
    def do_DELETE(self): self.change("DELETE")

if __name__ == "__main__":
    initialize()
    print("Payroll: http://localhost:8000")
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
