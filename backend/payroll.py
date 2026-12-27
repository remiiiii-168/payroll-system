"""Monthly payroll with Cambodian salary tax and NSSF pension, plus payslips."""
import os
from datetime import date
from html import escape

RATE = float(os.environ.get("KHR_RATE", "4000"))  # riel per US dollar
COMPANY = os.environ.get("COMPANY_NAME", "My Company")

def calculate(yearly_usd, dependents=0, resident=True):
    gross = round(yearly_usd / 12 * RATE)
    if resident:
        taxable = max(gross - 150000 * dependents, 0)
        for limit, rate, subtract in ((1500000,0,0),(2000000,.05,75000),(8500000,.10,175000),(12500000,.15,600000),(float("inf"),.20,1225000)):
            if taxable <= limit: break
        tax = round(taxable * rate - subtract)
    else:
        tax = round(gross * .20)
    nssf = round(min(max(gross, 600000), 1500000) * .02)
    return gross, tax, nssf, gross - tax - nssf

def tables(db):
    db.executescript("CREATE TABLE IF NOT EXISTS tax_profiles (employee_id INTEGER PRIMARY KEY, dependents INTEGER NOT NULL, resident INTEGER NOT NULL)")
    db.executescript("CREATE TABLE IF NOT EXISTS payslips (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, period TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, rate REAL NOT NULL, gross REAL NOT NULL, tax REAL NOT NULL, nssf REAL NOT NULL, net REAL NOT NULL)")

def profiles(db):
    return {r["employee_id"]: (r["dependents"], r["resident"]) for r in db.execute("SELECT * FROM tax_profiles")}

def run(db):
    """Create this month's payroll. Returns the new run id, or None if it already exists."""
    now = date.today(); period = now.strftime("%B %Y")
    if db.execute("SELECT 1 FROM payroll_runs WHERE period=?", (period,)).fetchone(): return None
    saved = profiles(db)
    slips = [(e, calculate(e["salary"], *saved.get(e["id"], (0, 1)))) for e in db.execute("SELECT * FROM employees WHERE status='Active'").fetchall()]
    gross, net = (round(sum(s[1][i] for s in slips) / RATE, 2) for i in (0, 3))
    run_id = db.execute("INSERT INTO payroll_runs(period,pay_date,employees,gross,deductions,net,status) VALUES(?,?,?,?,?,?,?)",
        (period, now.strftime("%b %d, %Y"), len(slips), gross, round(gross - net, 2), net, "Processing")).lastrowid
    for e, amounts in slips:
        db.execute("INSERT INTO payslips(run_id,period,name,role,rate,gross,tax,nssf,net) VALUES(?,?,?,?,?,?,?,?,?)", (run_id, period, e["name"], e["role"], RATE, *amounts))
    return run_id

STYLE = "<style>body{font:14px system-ui;max-width:860px;margin:auto;padding:24px;color:#1d2b24}table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ddd;text-align:left}input[type=number]{width:60px}.wrap{overflow-x:auto}@media print{.no-print{display:none}}</style>"

def page(title, body):
    return f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{escape(title)}</title>{STYLE}<h2>{escape(COMPANY)}</h2>{body}"

def table(head, rows):
    return "<div class=wrap><table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>"

def payslips_page(db, slip_id=None):
    if slip_id:
        s = db.execute("SELECT * FROM payslips WHERE id=?", (slip_id,)).fetchone()
        if not s: return page("Not found", "<p>Payslip not found.</p>")
        money = lambda v: f"{v:,.0f} KHR (${v / s['rate']:,.2f})"
        rows = [("Gross salary", money(s["gross"])), ("Tax on salary", money(s["tax"])), ("NSSF pension (2%)", money(s["nssf"])), ("<b>Net pay</b>", f"<b>{money(s['net'])}</b>")]
        return page(f"Payslip {s['name']}", f"<h3>Payslip, {escape(s['period'])}</h3><p>{escape(s['name'])}, {escape(s['role'])}<br>Exchange rate: {s['rate']:,.0f} KHR = $1</p>{table(['Item','Amount'], rows)}<p class=no-print>Press Ctrl+P to print or save as PDF. <a href=/payslips>Back</a></p>")
    slips = [(escape(s["period"]), escape(s["name"]), f"{s['net']:,.0f}", f"<a href='/payslips?id={int(s['id'])}'>Open</a>") for s in db.execute("SELECT * FROM payslips ORDER BY run_id DESC, name").fetchall()]
    saved = profiles(db); staff = []
    for e in db.execute("SELECT * FROM employees ORDER BY name").fetchall():
        dep, res = saved.get(e["id"], (0, 1))
        staff.append((escape(e["name"]), f"<form method=post action=/tax-profile><input type=hidden name=id value={int(e['id'])}><input type=number name=dependents min=0 max=20 value={int(dep)}> dependents <label><input type=checkbox name=resident {'checked' if res else ''}> resident</label> <button>Save</button></form>"))
    return page("Payslips", "<p><a href=/>Back to dashboard</a></p><h3>Payslips</h3>" + (table(["Month","Employee","Net (KHR)",""], slips) if slips else "<p>No payslips yet. Run payroll on the dashboard.</p>") + "<h3>Tax details</h3>" + table(["Employee","Settings"], staff))

def save_profile(db, form):
    eid, dep = int(form["id"][0]), min(max(int(form["dependents"][0]), 0), 20)
    db.execute("DELETE FROM tax_profiles WHERE employee_id=?", (eid,))
    db.execute("INSERT INTO tax_profiles(employee_id,dependents,resident) VALUES(?,?,?)", (eid, dep, int("resident" in form)))
