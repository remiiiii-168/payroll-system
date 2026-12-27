# Company Payroll

Run on your computer: `cd backend`, then `python server.py`, and open http://localhost:8000.

Online (Vercel): connect a Postgres database (`DATABASE_URL`) and set `APP_PASSWORD`, `COMPANY_NAME` and `KHR_RATE` (default 4000). Log in as `admin`.

Salary tax and NSSF rules are in `backend/payroll.py`. Have an accountant check them before real use.
