# How to run LeaseCheck NYC (only these two folders needed)

Put the `pipeline` and `dashboard` folders anywhere on your laptop, side by side. Nothing else is needed.

## 0. Install once
- PostgreSQL 16 (you have it) and its password
- Python + Jupyter, then in a terminal: `pip install pandas requests psycopg2-binary`
- Docker Desktop (open it once so it's running)

## 1. Build the database (pipeline folder)
1. Open `pipeline/leasecheck_pipeline.ipynb` in Jupyter or VS Code.
2. Section 1: set `DB_PASSWORD = "your postgres password"`.
3. Set `LOAD = "test"` (one month, a few minutes) or `LOAD = "full"` (2024 to now, about an hour).
4. Run All. The last cell prints row counts and the headline numbers.

Keep `reporting_views.sql` in the same folder as the notebook; the notebook runs it for you.

## 2. Start Metabase (dashboard folder)
```
cd dashboard
docker compose up -d
```
Wait about a minute until http://localhost:3000 opens. Don't click through Metabase's welcome screens.

## 3. Build the dashboard (dashboard folder)
```
python build_dashboard.py
```
It prints the dashboard link. Login: admin@leasecheck.nyc / LeaseCheck2026!

## Stop
`docker compose down` in the dashboard folder (the dashboard is kept for next time).
