# LeaseCheck NYC

PostgreSQL database and Metabase dashboard that track NYC HPD housing violations so renters and analysts can check building conditions. APAN 5310 term project (Team 6).

## Overview

LeaseCheck pulls HPD housing violation data from NYC Open Data into a normalized (3NF) PostgreSQL database, exposes it to analysts through read-only SQL views, and to executives through a Metabase dashboard.

```
NYC Open Data (HPD violations) → Python ETL (Jupyter) → PostgreSQL → reporting views → Metabase dashboard
```

## Repository structure

```
pipeline/
├── leasecheck_pipeline.ipynb   ETL: creates the database, loads HPD data, builds the reporting views
├── leasecheck_schema.sql       Table definitions, keys, constraints and triggers
├── reporting_views.sql         Reporting views, read-only roles and indexes
├── leasecheck_tests.sql        10 constraint tests
└── analyst_examples.sql        7 example analyst queries
dashboard/
├── docker-compose.yml          Runs Metabase in Docker
└── build_dashboard.py          Builds the dashboard through the Metabase API
```

## Features

- **Data model:** 13-table 3NF schema: 10 data tables (borough, neighborhood, building, building_bin, unit, notice, violation, violation_class, order_type, status) plus 3 ETL log tables (etl_run, table_refresh, etl_reject), with CHECK constraints and triggers that reject invalid rows.
- **ETL:** downloads violations month by month, cleans placeholders, handles buildings with multiple BINs, upserts rows and logs each run. Re-running pulls only records changed since the last successful run (via `:updated_at`), so it can be scheduled to run daily.
- **Analyst access:** read-only `analyst` role querying the reporting views directly; example queries in `analyst_examples.sql`.
- **Executive reporting:** Metabase dashboard connected as the read-only `metabase_user`, with 6 tabs, 20 cards and 7 filters.
- **Performance:** indexes on the dashboard query paths and a materialized renter report card.

## Requirements

- PostgreSQL 16 (installed or in Docker)
- Python 3 with Jupyter: `pip install pandas requests psycopg2-binary jupyter`
- Docker Desktop (for Metabase)

## Setup

### 1. Build and load the database

1. Make sure PostgreSQL is running (`pg_isready`).
2. Open `pipeline/leasecheck_pipeline.ipynb` and set `DB_USER` / `DB_PASSWORD` in the first cell.
3. Choose the load size:
   - `LOAD = "test"` loads the last month (a few minutes).
   - `LOAD = "full"` loads all violations since 2024-01-01 (~2.8M rows, about an hour).
4. Run all cells. The final cell prints row counts and headline numbers.

To switch from a test load to a full load, drop the `leasecheck` database first, then run again.

### 2. Start Metabase

```bash
cd dashboard
docker compose up -d
```

Wait until http://localhost:3000 loads. Do not complete the Metabase welcome screens manually.

### 3. Build the dashboard

```bash
python build_dashboard.py
```

The script creates the admin account, connects Metabase to PostgreSQL as `metabase_user`, builds the dashboard and prints its URL. Open http://localhost:3000 and sign in. Demo logins:

| Login | Password | Access |
|---|---|---|
| admin@leasecheck.nyc | LeaseCheck2026! | Everything |
| analyst@leasecheck.nyc | Analyst2026! | Writes SQL on every table and view (as the `analyst1` PostgreSQL login) |
| executive@leasecheck.nyc | Executive2026! | Dashboard only |

Re-running replaces the dashboard.

Stop Metabase with `docker compose down`.

## Dashboard contents

Six tabs, each answering one question:

1. **The big picture:** open and overdue Class C, buildings affected, median days to close, data freshness.
2. **Where are the hazards?** Neighborhoods and boroughs by open Class C per 1,000 apartments (P5), fastest-worsening neighborhoods (P7), rent-impairing violations by council district (P10).
3. **How fast are repairs?** Median days to close by class and borough (P2), buildings with the most overdue Class C (P1).
4. **When do problems spike?** Violations per month by class, heat and hot water by month (P4).
5. **Worst buildings:** open violations per apartment with borough percentile (P8), repeat problems (P3).
6. **Check a building:** renter report card (P9) and comparison with its neighborhood and borough (P6).

**Filters:** Borough, Neighborhood, Inspection date range, Class, and an option to exclude HPD order 1507 (annual bedbug report filings).

## Testing

Run `pipeline/leasecheck_tests.sql` against the loaded database. Each test attempts an invalid insert and confirms the constraint or trigger blocks it.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Connection refused` on port 5432 | PostgreSQL is not running. Start it (Postgres.app, or `brew services start postgresql@16`). |
| `password authentication failed` | Check `DB_USER` / `DB_PASSWORD` in the notebook. |
| `No successful run yet` | A previous run failed partway. Drop the `leasecheck` database and run again with a fresh kernel. |
| `Cannot connect to the Docker daemon` | Open Docker Desktop and wait for the engine to start. |
| Metabase cannot reach PostgreSQL | Set `listen_addresses = '*'` in `postgresql.conf`, add `host all all 172.16.0.0/12 scram-sha-256` to `pg_hba.conf`, and restart PostgreSQL. |
| `Metabase said 401` | Metabase was already set up with another login. Set `MB_ADMIN_EMAIL` / `MB_ADMIN_PASSWORD` in `build_dashboard.py`. |

## Data source

NYC Department of Housing Preservation and Development (HPD) Housing Maintenance Code Violations, via NYC Open Data.
