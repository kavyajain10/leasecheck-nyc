# LeaseCheck NYC: final project code (Team 6)

Everything you need to build the database and the executive dashboard from scratch.

```
final/
├── pipeline/
│   ├── leasecheck_pipeline.ipynb   ← run this: builds the database, loads HPD data, builds the views
│   ├── reporting_views.sql         ← Checkpoint 5 views, roles, indexes (the notebook runs it for you)
│   ├── leasecheck_schema.sql       ← Checkpoint 3 schema (the notebook has the same SQL inside)
│   ├── leasecheck_tests.sql        ← 10 constraint tests (Checkpoint 3)
│   └── analyst_examples.sql        ← 7 example analyst queries (Checkpoint 5)
└── dashboard/
    ├── docker-compose.yml          ← starts Metabase
    ├── build_dashboard.py          ← builds the whole Metabase dashboard for you
    └── dashboard_screenshot.png    ← what it looks like on the full data
```

## What you need installed

1. **PostgreSQL 16** (you already have it from the earlier checkpoints) and its password.
2. **Python with Jupyter**, plus: `pip install pandas requests psycopg2-binary`
3. **Docker Desktop** (free): https://www.docker.com/products/docker-desktop/ . Install it and open it once so it is running.

## Step 1: build the database (about 5 minutes for a test, 40 for everything)

1. Open `pipeline/leasecheck_pipeline.ipynb` in Jupyter (VS Code works too).
2. In section 1, put your Postgres password in `DB_PASSWORD` (replace the `""`).
3. Pick how much to load: `LOAD = "test"` (last month only, a few minutes) or `LOAD = "full"` (all 2.8M violations since 2024, about 40 minutes). Do "test" first to check it works.
4. Click **Run All**.

The last cell prints row counts and the headline numbers. If you ran "test" and want everything later, drop the database in pgAdmin (`DROP DATABASE leasecheck;`), set `LOAD = "full"` and Run All again.

Running the notebook again later is safe: it only pulls what HPD changed since the last run, then rebuilds the report card. That is the daily refresh.

## Step 2: start Metabase (2 minutes)

Open a terminal in the `dashboard` folder and run:

```
docker compose up -d
```

The first time, it downloads Metabase (about 500 MB). Wait about a minute until http://localhost:3000 opens in your browser. **Don't click through the Metabase welcome screens**: the next step does that for you.

## Step 3: build the dashboard (1 minute)

In the same terminal:

```
python build_dashboard.py
```

It creates the Metabase admin login, connects Metabase to the database as the read-only `metabase_user` (the executive role from Checkpoint 5), and builds the dashboard with 12 cards and 7 filters. At the end it prints the link, for example http://localhost:3000/dashboard/2 .

Log in with **admin@leasecheck.nyc / LeaseCheck2026!** (change them at the top of the script if you want).

You can run the script again at any time; it replaces the old dashboard with a fresh one.

## What's on the dashboard (matches the Checkpoint 5 plan)

- **4 headline numbers:** open Class C, overdue Class C, buildings with open Class C, median days to close Class C.
- **Trends:** new violations per month by class; heat and hot water violations per month (winter heat season).
- **Rankings:** neighborhoods by open Class C per 1,000 apartments; days to close Class C by borough; open rent-impairing violations by council district; worst buildings per apartment.
- **Renter report card:** type part of an address in the Address filter (e.g. `GRAND CONCOURSE`) to see what LeaseCheck would show a renter.
- **Data freshness:** when the ETL last ran (R11).
- **Filters:** Borough, Neighborhood, Inspected from / to, Class, and "Exclude bedbug-report orders" (on by default: HPD order 1507, the yearly "file annual bedbug report" paperwork that causes the spring Class A spikes).

To edit a card by hand: click the pencil icon on the dashboard, or open any card and click "Open editor" to see its SQL.

**Weekly email (from the plan):** Metabase can email the dashboard every Monday (clock icon on the dashboard), but it needs an email server set up under Admin > Settings > Email. For the class demo, describe it rather than set it up.

## If something goes wrong

| Problem | Fix |
|---|---|
| Notebook: `password authentication failed` | Wrong `DB_PASSWORD` in section 1. |
| Notebook: download error from NYC Open Data | It retries 5 times by itself. If it still fails, run the notebook again: finished pages are kept. |
| `docker: command not found` or `Cannot connect to the Docker daemon` | Open Docker Desktop and wait until it says it is running. |
| `build_dashboard.py`: `Metabase said 400 ... connection refused` / `Connection to host.docker.internal refused` | Metabase can't reach your Postgres. In pgAdmin run `SHOW listen_addresses;`. If it says `localhost`, open `postgresql.conf`, set `listen_addresses = '*'`, add this line to `pg_hba.conf`: `host all all 172.16.0.0/12 scram-sha-256` (Docker's network), and restart PostgreSQL. |
| `build_dashboard.py`: `Metabase said 401` | The Metabase welcome screens were already clicked through with another login. Put that email and password in `MB_ADMIN_EMAIL` / `MB_ADMIN_PASSWORD` at the top of the script. |
| No Docker at all | Install Java 21, download `metabase.jar` from metabase.com, run `java -jar metabase.jar`, then `LC_DB_HOST=localhost python build_dashboard.py` (Windows: `set LC_DB_HOST=localhost` first). |

Stop Metabase with `docker compose down` (the dashboard is kept for next time).

## Tested

Built from an empty PostgreSQL 16 on December 1, 2026: the notebook loaded every HPD violation inspected since January 1, 2024, built the reporting schema, and `build_dashboard.py` built the dashboard in Metabase v0.56.9 with every card returning data.
