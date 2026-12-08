"""
LeaseCheck NYC: builds the executive dashboard in Metabase automatically.

What it does (safe to run again; it replaces the old dashboard):
  1. finishes Metabase's first-time setup (creates the admin login below), or logs in
  2. connects Metabase to the leasecheck database as metabase_user (executive role)
  3. creates 20 cards (questions) and a 6-tab dashboard that tells the story of our
     proposal in order, with filters
  4. makes two demo logins:
       Analyst   - writes and runs its own SQL (New > SQL query) on every table, as the
                   analyst1 PostgreSQL login, and starts with saved example questions
       Executive - sees the dashboard only; can't write queries or see raw tables

Run it after:  the pipeline notebook has run, and  `docker compose up -d`  has started Metabase.
    python build_dashboard.py
Needs only the requests package (pip install requests).
"""
import os
import sys
import time
import uuid

import requests

# ---- Settings: change these if yours are different -------------------------------
METABASE_URL = os.environ.get("METABASE_URL", "http://localhost:3000")
ADMIN_EMAIL = os.environ.get("MB_ADMIN_EMAIL", "admin@leasecheck.nyc")      # your Metabase login
ADMIN_PASSWORD = os.environ.get("MB_ADMIN_PASSWORD", "LeaseCheck2026!")      # (made on first run)

# How Metabase (inside Docker) reaches PostgreSQL on your laptop
DB_HOST = os.environ.get("LC_DB_HOST", "host.docker.internal")
DB_PORT = int(os.environ.get("LC_DB_PORT", "5432"))
DB_NAME = "leasecheck"
DB_USER = "metabase_user"                                                     # made by the notebook
DB_PASSWORD = os.environ.get("METABASE_DB_PASSWORD", "metabase")             # same as in the notebook
ANALYST_DB_USER = "analyst1"                                                  # made by the notebook
ANALYST_DB_PASSWORD = os.environ.get("ANALYST_DB_PASSWORD", "analyst")       # same as in the notebook

# The two demo logins (made on every run if missing)
ANALYST_EMAIL, ANALYST_PASSWORD = "analyst@leasecheck.nyc", "Analyst2026!"
EXEC_EMAIL, EXEC_PASSWORD = "executive@leasecheck.nyc", "Executive2026!"
ANALYST_DB_NAME = "LeaseCheck NYC (analyst SQL)"
ANALYST_COLLECTION = "Analyst workspace"

DASHBOARD_NAME = "LeaseCheck NYC: Housing conditions overview"
BOROUGHS = ["Manhattan", "Bronx", "Brooklyn", "Queens", "Staten Island"]
# HPD order 1507 = "file the annual bedbug report". Every spring HPD issues a batch of these
# paperwork orders as Class A violations, which hides the real trend (Checkpoint 5).
BEDBUG_ORDER = "1507"
# -----------------------------------------------------------------------------------

s = requests.Session()


def api(method, path, **kw):
    r = s.request(method, METABASE_URL + "/api" + path, timeout=120, **kw)
    if r.status_code >= 400:
        sys.exit(f"Metabase said {r.status_code} for {method} {path}:\n{r.text[:1000]}")
    return r.json() if r.text else None


# 1. Wait for Metabase, then set it up or log in ------------------------------------
print("Waiting for Metabase at", METABASE_URL, "(the first start takes about a minute) ...")
for _ in range(90):
    try:
        if requests.get(METABASE_URL + "/api/health", timeout=5).json().get("status") == "ok":
            break
    except Exception:
        pass
    time.sleep(5)
else:
    sys.exit("Metabase didn't start. Is Docker running? Try: docker compose up -d")

props = api("GET", "/session/properties")
if props.get("setup-token") and not props.get("has-user-setup"):
    print("First run: creating the Metabase admin login", ADMIN_EMAIL)
    res = api("POST", "/setup", json={
        "token": props["setup-token"],
        "user": {"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
                 "first_name": "LeaseCheck", "last_name": "Admin", "site_name": "LeaseCheck NYC"},
        "prefs": {"site_name": "LeaseCheck NYC", "site_locale": "en", "allow_tracking": False},
    })
    s.headers["X-Metabase-Session"] = res["id"]
else:
    res = api("POST", "/session", json={"username": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    s.headers["X-Metabase-Session"] = res["id"]
print("Logged in to Metabase")

# 2. Connect the leasecheck database (as the read-only executive login) --------------
dbs = api("GET", "/database")
dbs = dbs.get("data", dbs) if isinstance(dbs, dict) else dbs
db = next((d for d in dbs if d["name"] == "LeaseCheck NYC"), None)
details = {"host": DB_HOST, "port": DB_PORT, "dbname": DB_NAME, "user": DB_USER,
           "password": DB_PASSWORD, "ssl": False,
           "schema-filters-type": "inclusion", "schema-filters-patterns": "reporting"}
if db is None:
    db = api("POST", "/database", json={"engine": "postgres", "name": "LeaseCheck NYC",
                                        "details": details})
    print("Connected Metabase to the leasecheck database")
else:
    api("PUT", f"/database/{db['id']}", json={"details": details})
DB_ID = db["id"]


def connect(name, details):
    """Add a Metabase connection to the leasecheck database, or update it if it exists."""
    found = next((d for d in dbs if d["name"] == name), None)
    if found is None:
        return api("POST", "/database", json={"engine": "postgres", "name": name,
                                              "details": details})["id"]
    api("PUT", f"/database/{found['id']}", json={"details": details})
    return found["id"]


# A second connection for analysts, as the analyst1 login: every table, view and the sandbox
ANALYST_DB_ID = connect(ANALYST_DB_NAME, {
    "host": DB_HOST, "port": DB_PORT, "dbname": DB_NAME, "user": ANALYST_DB_USER,
    "password": ANALYST_DB_PASSWORD, "ssl": False,
    "schema-filters-type": "inclusion", "schema-filters-patterns": "public,reporting,sandbox"})

# Remove the dashboard and cards from an earlier run, so re-running gives one clean copy
for d in api("GET", "/dashboard/"):
    if d["name"] == DASHBOARD_NAME:
        api("PUT", f"/dashboard/{d['id']}", json={"archived": True})
for c in api("GET", "/card/"):
    if c.get("description", "") and c["description"].startswith("[LeaseCheck]"):
        api("PUT", f"/card/{c['id']}", json={"archived": True})

# 3. Cards ---------------------------------------------------------------------------
# Every card is a SQL query on the reporting views (the executive login can't see anything
# else). Text in [[ ]] only applies when that dashboard filter is set.
F_BORO = "[[AND borough = {{borough}}]]"
F_NTA = "[[AND nta_name ILIKE '%' || {{neighborhood}} || '%']]"
F_FROM = "[[AND inspection_date >= {{date_from}}]]"
F_TO = "[[AND inspection_date <= {{date_to}}]]"
F_CLASS = "[[AND class = {{class}}]]"
F_BEDBUG = ("[[AND ({{exclude_bedbug}} = 'No' OR order_number IS NULL "
            f"OR order_number <> '{BEDBUG_ORDER}')]]")
F_ADDR = "[[AND address ILIKE '%' || {{address}} || '%']]"
GEO = f"{F_BORO}\n  {F_NTA}"
GEO_DATE = f"{GEO}\n  {F_FROM}\n  {F_TO}"

TAGS = {
    "borough": ("Borough", "text"), "neighborhood": ("Neighborhood", "text"),
    "date_from": ("Inspected from", "date"), "date_to": ("Inspected to", "date"),
    "class": ("Class", "text"), "exclude_bedbug": ("Exclude bedbug-report orders", "text"),
    "address": ("Address", "text"),
}

RED, ORANGE, BLUE, GREY = "#d64545", "#f47230", "#257de0", "#9aa0a6"


def bars(dim, metric, color=BLUE, x="", y="", values=True):
    return {"graph.dimensions": [dim], "graph.metrics": [metric],
            "series_settings": {metric: {"color": color}}, "graph.show_values": values,
            "graph.x_axis.title_text": x, "graph.y_axis.title_text": y}


CARDS = {
    # key: (title, display, sql, visualization settings)

    # ---- Tab 1: the big picture (R3, R11) ----
    "open_c": ("Open Class C violations", "scalar", f"""
SELECT count(*) AS "Open Class C"
FROM reporting.v_violation
WHERE class = 'C' AND is_open
  {GEO_DATE}""", {}),
    "overdue_c": ("Overdue Class C", "scalar", f"""
SELECT count(*) AS "Overdue Class C"
FROM reporting.v_violation
WHERE class = 'C' AND is_overdue
  {GEO_DATE}""", {}),
    "bldg_c": ("Buildings with open Class C", "scalar", f"""
SELECT count(DISTINCT building_id) AS "Buildings"
FROM reporting.v_violation
WHERE class = 'C' AND is_open
  {GEO_DATE}""", {}),
    "median_c": ("Median days to close Class C", "scalar", f"""
SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix)) AS "Median days"
FROM reporting.v_violation
WHERE class = 'C' AND days_to_fix IS NOT NULL
  {GEO_DATE}""", {"scalar.suffix": " days"}),
    "open_by_class": ("Open violations by class", "row", f"""
SELECT CASE class WHEN 'A' THEN 'A: non-hazardous' WHEN 'B' THEN 'B: hazardous'
                  WHEN 'C' THEN 'C: immediately hazardous' ELSE 'I: information order' END AS "Class",
       count(*) AS "Open violations"
FROM reporting.v_violation
WHERE is_open
  {GEO_DATE}
GROUP BY class
ORDER BY class""", bars("Class", "Open violations", RED)),
    "fresh": ("Data last refreshed (UTC)", "scalar", """
SELECT to_char(max(last_refreshed) AT TIME ZONE 'UTC', 'Mon DD HH24:MI') AS "Last refreshed"
FROM reporting.v_data_freshness""", {}),

    # ---- Tab 2: where are the hazards? (R5, R6; P5, P7, P10) ----
    "nta_rank": ("Top 10 neighborhoods: open Class C per 1,000 apartments (P5)", "row", f"""
SELECT o.nta_name AS "Neighborhood",
       round(1000.0 * o.open_c / r.legal_units, 1) AS "Open Class C per 1,000 apartments"
FROM (SELECT nta_name, count(*) AS open_c
      FROM reporting.v_violation
      WHERE class = 'C' AND is_open
        {GEO_DATE}
      GROUP BY nta_name) o
JOIN reporting.v_neighborhood_rank r ON r.nta_name = o.nta_name
WHERE r.legal_units >= 2000          -- skip tiny neighborhoods
ORDER BY 2 DESC
LIMIT 10""", bars("Neighborhood", "Open Class C per 1,000 apartments", RED)),
    "boro_rate": ("Open Class C per 1,000 apartments, by borough", "row", f"""
SELECT borough AS "Borough",
       round(1000.0 * sum(open_c) / sum(legal_units), 1) AS "Open Class C per 1,000 apartments"
FROM reporting.mv_building_report_card
WHERE legal_units > 0
  {GEO}
GROUP BY borough
ORDER BY 2 DESC""", bars("Borough", "Open Class C per 1,000 apartments", RED)),
    "worsening": ("Getting worse: new Class B and C violations vs prior quarter (P7)",
                  "table", """
SELECT t.nta_name               AS "Neighborhood",
       r.borough                AS "Borough",
       t.new_b_c                AS "New B + C",
       t.change_vs_prior_quarter AS "Change",
       t.pct_change             AS "% change"
FROM reporting.v_neighborhood_trend t
JOIN reporting.v_neighborhood_rank r ON r.nta_name = t.nta_name
WHERE t.quarter = (date_trunc('quarter', CURRENT_DATE) - interval '3 months')::date
  AND t.new_b_c >= 100               -- skip neighborhoods with very few violations
  [[AND r.borough = {{borough}}]]
ORDER BY t.change_vs_prior_quarter DESC
LIMIT 10""", {}),
    "rent_imp": ("Open rent-impairing violations by council district (P10)", "bar", """
SELECT 'District ' || council_district AS "Council district",
       open_rent_impairing AS "Open rent-impairing violations"
FROM reporting.v_rent_impairing_by_district
ORDER BY open_rent_impairing DESC
LIMIT 15""", bars("Council district", "Open rent-impairing violations", ORANGE, values=False)),

    # ---- Tab 3: how fast are repairs? (R3, R4, R6; P1, P2) ----
    "median_by_class": ("Median days HPD takes to close a violation, by class", "bar", f"""
SELECT class || ' (legal deadline: ' ||
       CASE class WHEN 'A' THEN '90 days' WHEN 'B' THEN '30 days' ELSE '24 hours' END || ')' AS "Class",
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix)) AS "Median days to close"
FROM reporting.v_violation
WHERE class IN ('A', 'B', 'C') AND days_to_fix IS NOT NULL
  {GEO_DATE}
GROUP BY class
ORDER BY class""", bars("Class", "Median days to close", BLUE)),
    "median_by_boro": ("Median days to close Class C, by borough (P2)", "row", f"""
SELECT borough AS "Borough",
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix)) AS "Median days to close Class C"
FROM reporting.v_violation
WHERE class = 'C' AND days_to_fix IS NOT NULL
  {GEO_DATE}
GROUP BY borough
ORDER BY 2 DESC""", bars("Borough", "Median days to close Class C", BLUE)),
    "overdue_bldgs": ("Buildings with the most overdue Class C violations (P1)", "table", f"""
SELECT address AS "Address", borough AS "Borough", nta_name AS "Neighborhood",
       overdue_class_c AS "Overdue Class C",
       oldest_correct_by AS "Oldest deadline",
       max_days_overdue AS "Days overdue (oldest)"
FROM reporting.v_overdue_class_c
WHERE 1 = 1
  {GEO}
ORDER BY overdue_class_c DESC
LIMIT 15""", {}),

    # ---- Tab 4: when do problems spike? (R6; P4) ----
    "trend": ("New violations per month, by class", "line", f"""
SELECT date_trunc('month', inspection_date)::date AS "Month", class AS "Class",
       count(*) AS "Violations"
FROM reporting.v_violation
WHERE class IN ('A', 'B', 'C')
  AND inspection_date < date_trunc('month', CURRENT_DATE)   -- skip the unfinished month
  {GEO_DATE}
  {F_CLASS}
  {F_BEDBUG}
GROUP BY 1, 2
ORDER BY 1""", {"graph.dimensions": ["Month", "Class"], "graph.metrics": ["Violations"],
                "graph.x_axis.title_text": "", "graph.y_axis.title_text": "Violations",
                "series_settings": {"A": {"color": BLUE}, "B": {"color": ORANGE},
                                    "C": {"color": RED}}}),
    "heat": ("Heat and hot water violations per month", "bar", f"""
SELECT date_trunc('month', inspection_date)::date AS "Month",
       count(*) AS "Heat and hot water violations"
FROM reporting.v_violation
WHERE is_heat
  AND inspection_date < date_trunc('month', CURRENT_DATE)
  {GEO_DATE}
GROUP BY 1
ORDER BY 1""", bars("Month", "Heat and hot water violations", ORANGE, values=False)),
    "heat_change": ("Heat and hot water: change vs prior month (P4)", "bar", """
SELECT month AS "Month", heat_change_vs_prior_month AS "Change in heat violations"
FROM reporting.v_monthly_trend
WHERE month >= date_trunc('month', CURRENT_DATE) - interval '12 months'
  AND month <  date_trunc('month', CURRENT_DATE)
ORDER BY month""", bars("Month", "Change in heat violations", ORANGE)),

    # ---- Tab 5: worst buildings, for tenant organizers (R5; P8, P3) ----
    "worst": ("Worst buildings: open violations per apartment (P8)", "table", f"""
SELECT address AS "Address", borough AS "Borough", nta_name AS "Neighborhood",
       legal_units AS "Apartments", open_violations AS "Open violations",
       open_per_unit AS "Open per apartment",
       borough_percentile AS "Borough percentile"
FROM reporting.v_worst_buildings
WHERE legal_units >= 20             -- skip very small buildings
  {GEO}
ORDER BY open_per_unit DESC
LIMIT 25""", {}),
    "repeats": ("Most repeat problems: same order cited again in the same apartment (P3)", "row", f"""
SELECT address || ' (' || borough || ')' AS "Building",
       repeat_problems AS "Repeat problems"
FROM reporting.mv_building_report_card
WHERE repeat_problems > 0
  {GEO}
ORDER BY repeat_problems DESC
LIMIT 10""", bars("Building", "Repeat problems", ORANGE)),

    # ---- Tab 6: check a building (R4, R8, R9; P9, P6) ----
    "report_card": ("Renter report card (P9)", "table", f"""
SELECT address AS "Address", borough AS "Borough", zip AS "ZIP", nta_name AS "Neighborhood",
       legal_units AS "Apartments",
       open_c AS "Open C", open_b AS "Open B", open_a AS "Open A",
       overdue AS "Overdue", open_rent_impairing AS "Rent-impairing",
       avg_days_to_fix_c AS "Avg days to fix C", repeat_problems AS "Repeat problems",
       last_inspection AS "Last inspection"
FROM reporting.mv_building_report_card
WHERE 1 = 1
  {F_ADDR}
  {GEO}
ORDER BY open_c DESC, overdue DESC
LIMIT 20""", {}),
    "comparison": ("Compared with its neighborhood and borough (P6)", "table", f"""
SELECT rc.address AS "Address",
       c.open_violations     AS "Open violations",
       c.nta_avg_open        AS "Neighborhood avg",
       c.boro_avg_open       AS "Borough avg",
       -- share of this building's violations that HPD has not closed yet
       (SELECT round(100.0 * count(*) FILTER (WHERE vv.is_open) / NULLIF(count(*), 0))
        FROM reporting.v_violation vv
        WHERE vv.building_id = c.building_id) AS "% still open",
       c.avg_days_to_fix      AS "Avg days to close (closed only)",
       c.nta_avg_days_to_fix  AS "Neighborhood avg days to close",
       c.boro_avg_days_to_fix AS "Borough avg days to close"
FROM reporting.v_building_comparison c
JOIN reporting.mv_building_report_card rc ON rc.building_id = c.building_id
WHERE 1 = 1
  [[AND rc.address ILIKE '%' || {{{{address}}}} || '%']]
  [[AND rc.borough = {{{{borough}}}}]]
  [[AND rc.nta_name ILIKE '%' || {{{{neighborhood}}}} || '%']]
ORDER BY c.open_violations DESC
LIMIT 20""", {}),
}

card_ids, card_tags = {}, {}
for key, (title, display, query, viz) in CARDS.items():
    query = query.replace("{{{{", "{{").replace("}}}}", "}}").strip()
    tags = {}
    for tag, (label, ttype) in TAGS.items():
        if "{{" + tag + "}}" in query:
            tags[tag] = {"id": str(uuid.uuid4()), "name": tag, "display-name": label, "type": ttype}
    card = api("POST", "/card", json={
        "name": title,
        "description": "[LeaseCheck] built by build_dashboard.py",
        "display": display,
        "visualization_settings": viz,
        "dataset_query": {"type": "native", "database": DB_ID,
                          "native": {"query": query, "template-tags": tags}},
    })
    card_ids[key], card_tags[key] = card["id"], tags
print(f"Created {len(card_ids)} cards")

# 4. Dashboard: filters, tabs and layout (the grid is 24 columns wide) ----------------
EXAMPLE_ADDRESS = "2265 OLINVILLE AVENUE"   # shown on the "Check a building" tab at first

PARAMS = [
    {"id": "p_borough", "name": "Borough", "slug": "borough", "type": "string/=",
     "sectionId": "string", "values_query_type": "list", "values_source_type": "static-list",
     "values_source_config": {"values": BOROUGHS}, "tag": "borough"},
    {"id": "p_nta", "name": "Neighborhood", "slug": "neighborhood", "type": "string/=",
     "sectionId": "string", "values_query_type": "none", "tag": "neighborhood"},
    {"id": "p_from", "name": "Inspected from", "slug": "inspected_from", "type": "date/single",
     "sectionId": "date", "tag": "date_from"},
    {"id": "p_to", "name": "Inspected to", "slug": "inspected_to", "type": "date/single",
     "sectionId": "date", "tag": "date_to"},
    {"id": "p_class", "name": "Class", "slug": "class", "type": "string/=", "sectionId": "string",
     "values_query_type": "list", "values_source_type": "static-list",
     "values_source_config": {"values": ["A", "B", "C"]}, "tag": "class"},
    {"id": "p_bedbug", "name": "Exclude bedbug-report orders", "slug": "exclude_bedbug",
     "type": "string/=", "sectionId": "string", "values_query_type": "list",
     "values_source_type": "static-list", "values_source_config": {"values": ["Yes", "No"]},
     "default": ["Yes"], "tag": "exclude_bedbug"},
    {"id": "p_address", "name": "Address", "slug": "address", "type": "string/=",
     "sectionId": "string", "values_query_type": "none", "default": [EXAMPLE_ADDRESS],
     "tag": "address"},
]

dash = api("POST", "/dashboard", json={
    "name": DASHBOARD_NAME,
    "description": "HPD housing code violations inspected since January 2024, told in the order "
                   "of our proposal: the big picture, where, how fast, when, worst buildings, "
                   "and one building's report card. Read-only executive login.",
    "parameters": [{k: v for k, v in p.items() if k != "tag"} for p in PARAMS],
})

# Each tab answers one question from the proposal, in order. A tab is a list of
# (card key or markdown text, col, row, width, height).
TABS = [
    ("1. The big picture", [
        ("""## Can a renter trust this building?
Anyone renting in New York sees an apartment for twenty minutes and has no idea whether the landlord fixes the heat in January. The city does track this: HPD publishes every housing code violation. **LeaseCheck NYC** turns that data into answers for renters, tenant organizers and our own team.

This dashboard follows our proposal in order. Use the tabs above: **where** the hazards are, **how fast** they get fixed, **when** they spike, the **worst buildings**, and a **report card** for any one building.""",
         0, 0, 24, 5),
        ("open_c", 0, 5, 6, 3), ("overdue_c", 6, 5, 6, 3), ("bldg_c", 12, 5, 6, 3),
        ("median_c", 18, 5, 6, 3),
        ("open_by_class", 0, 8, 13, 8),
        ("""### How to read this
- **Class C** = immediately hazardous (no heat, rodents, lead paint). Legal deadline: **24 hours**.
- **Class B** = hazardous (30 days). **Class A** = non-hazardous (90 days). **Class I** = paperwork orders.
- **Open** = HPD hasn't closed it yet. **Overdue** = still open after its correct-by date.
- **Days to close** = inspection to the day HPD closed it.

**Key finding:** almost every open Class C violation is past its 24-hour deadline, and HPD takes about three months to close a typical one.

*Requirements: R3, R6, R11*""", 13, 8, 11, 8),
        ("fresh", 0, 16, 9, 3),
        ("*Filters at the top apply to every card that has that field. Neighborhood and address match part of a name, e.g. Belmont or GRAND CONCOURSE. Data: HPD Housing Maintenance Code Violations (NYC Open Data wvxf-dwi5), inspected since Jan 1, 2024; refreshed daily by our ETL.*",
         9, 16, 15, 3),
    ]),
    ("2. Where are the hazards?", [
        ("""## Where are the hazards?
Raw counts favor big neighborhoods, so we rank by **open Class C violations per 1,000 apartments** (legal unit counts from HPD's building registry). The Bronx stands out, and a handful of Bronx and central Brooklyn neighborhoods are far above the rest of the city. The table at the bottom flags neighborhoods getting worse fastest (last full quarter vs the one before).

*Requirements: R5, R6 · Procedures: P5, P7, P10*""", 0, 0, 24, 4),
        ("nta_rank", 0, 4, 12, 8), ("boro_rate", 12, 4, 12, 8),
        ("worsening", 0, 12, 13, 7), ("rent_imp", 13, 12, 11, 7),
    ]),
    ("3. How fast are repairs?", [
        ("""## How fast do landlords fix problems?
The law gives landlords 24 hours for Class C, 30 days for Class B and 90 days for Class A. In practice HPD closes a typical **Class C violation about three months** after inspection, in every borough. That gap is exactly what a renter can't see on a twenty-minute viewing.

*Requirements: R3, R4, R6 · Procedures: P1, P2*""", 0, 0, 24, 4),
        ("median_by_class", 0, 4, 12, 7), ("median_by_boro", 12, 4, 12, 7),
        ("overdue_bldgs", 0, 11, 24, 7),
    ]),
    ("4. When do problems spike?", [
        ("""## When do problems spike?
Heat and hot water violations rise every winter (October to February) and almost disappear in summer, so the heat season is the time to watch. Class A has big spring spikes that are **not** housing problems: they are HPD's yearly batch of "file annual bedbug report" paperwork orders. The *Exclude bedbug-report orders* filter (on by default) removes them so the real trend shows.

*Requirements: R6 · Procedures: P4*""", 0, 0, 24, 4),
        ("trend", 0, 4, 24, 7),
        ("heat", 0, 11, 14, 7), ("heat_change", 14, 11, 10, 7),
    ]),
    ("5. Worst buildings", [
        ("""## Which buildings are the worst?
For tenant organizers: buildings ranked by **open violations per apartment**, so a small building with many problems isn't hidden behind large ones. *Borough percentile* = the share of the borough's buildings (3+ apartments) it is worse than. Repeat problems are the same order cited again in the same apartment: a sign the fix didn't hold. Use the Borough and Neighborhood filters to find the worst buildings near you.

*Requirements: R5 · Procedures: P3, P8*""", 0, 0, 24, 4),
        ("worst", 0, 4, 24, 8),
        ("repeats", 0, 12, 24, 7),
    ]),
    ("6. Check a building", [
        ("""## Check a building before you sign
This is what LeaseCheck shows a renter. **Type an address in the Address filter** (part of it is enough, e.g. *GRAND CONCOURSE*). It starts on one of the worst buildings in the city as an example. The second table compares the building with the average building in its neighborhood and borough. *Days to close* only counts violations HPD has already closed, so a building with a high **% still open** can look faster than it really is.

*Requirements: R4, R8, R9 · Procedures: P6, P9*""", 0, 0, 24, 5),
        ("report_card", 0, 5, 24, 5),
        ("comparison", 0, 10, 24, 5),
    ]),
]

tabs, dashcards, n = [], [], 0
for t, (tab_name, items) in enumerate(TABS, start=1):
    tabs.append({"id": -t, "name": tab_name})
    for item, col, row, w, h in items:
        n += 1
        base = {"id": -n, "dashboard_tab_id": -t, "col": col, "row": row,
                "size_x": w, "size_y": h}
        if item in card_ids:
            mappings = [{"parameter_id": p["id"], "card_id": card_ids[item],
                         "target": ["variable", ["template-tag", p["tag"]]]}
                        for p in PARAMS if p["tag"] in card_tags[item]]
            dashcards.append({**base, "card_id": card_ids[item], "parameter_mappings": mappings,
                              "visualization_settings": {}})
        else:  # a text block
            dashcards.append({**base, "card_id": None, "parameter_mappings": [],
                              "visualization_settings": {
                                  "virtual_card": {"name": None, "display": "text",
                                                   "visualization_settings": {},
                                                   "dataset_query": {}, "archived": False},
                                  "text": item}})

api("PUT", f"/dashboard/{dash['id']}", json={"tabs": tabs, "dashcards": dashcards})

# 5. Two logins: Analyst (writes SQL) and Executive (dashboard only) -------------------
def group(name):
    g = next((g for g in api("GET", "/permissions/group") if g["name"] == name), None)
    return (g or api("POST", "/permissions/group", json={"name": name}))["id"]


ANALYSTS, EXECUTIVES = group("Analysts"), group("Executives")
ALL_USERS = next(g["id"] for g in api("GET", "/permissions/group") if g["name"] == "All Users")

users = api("GET", "/user")
users = users.get("data", users) if isinstance(users, dict) else users
members = api("GET", "/permissions/membership")
for email, password, first, gid in [(ANALYST_EMAIL, ANALYST_PASSWORD, "Analyst", ANALYSTS),
                                    (EXEC_EMAIL, EXEC_PASSWORD, "Executive", EXECUTIVES)]:
    u = next((u for u in users if u["email"] == email), None)
    if u is None:
        u = api("POST", "/user", json={"first_name": first, "last_name": "(demo)", "email": email,
                                       "password": password})
    if gid not in [m["group_id"] for m in members.get(str(u["id"]), [])]:
        api("POST", "/permissions/membership", json={"group_id": gid, "user_id": u["id"]})

# Data permissions. Every login is in "All Users", which Metabase lets write SQL on every
# database by default, so take that away and give the SQL editor back to Analysts only,
# on the analyst connection. Executives can't write any query; they only open the dashboard.
graph = api("GET", "/permissions/graph")
for gid, dbperms in graph["groups"].items():
    if int(gid) in (ALL_USERS, EXECUTIVES):
        for perms in dbperms.values():
            perms["create-queries"] = "no"
graph["groups"].setdefault(str(ANALYSTS), {})[str(ANALYST_DB_ID)] = {
    "view-data": "unrestricted", "create-queries": "query-builder-and-native",
    "download": {"schemas": "full"}}
for gid in (ALL_USERS, EXECUTIVES):   # make sure they have an entry for every connection
    for db_id in (DB_ID, ANALYST_DB_ID):
        graph["groups"].setdefault(str(gid), {}).setdefault(
            str(db_id), {"view-data": "unrestricted", "create-queries": "no"})
api("PUT", "/permissions/graph", json={
    "revision": graph["revision"],
    "groups": {g: graph["groups"][str(g)] for g in map(str, (ALL_USERS, EXECUTIVES, ANALYSTS))}})

# The analysts' folder of saved SQL questions: the example queries from the pipeline folder
coll = next((c for c in api("GET", "/collection")
             if c.get("name") == ANALYST_COLLECTION and not c.get("archived")), None)
COLL_ID = (coll or api("POST", "/collection", json={
    "name": ANALYST_COLLECTION,
    "description": "Saved SQL questions for analysts. Open one, change the SQL, run it, "
                   "save your own here."}))["id"]

ANALYST_EXAMPLES = {
    "Q1. Look up one building by address": """
SELECT *
FROM reporting.mv_building_report_card
WHERE address = '530 EAST 169 STREET'""",
    "Q2. Top 10 neighborhoods by open Class C per 1,000 units": """
SELECT nta_name, borough, open_class_c, legal_units, open_c_per_1000_units
FROM reporting.v_neighborhood_rank
WHERE legal_units >= 2000
ORDER BY open_c_per_1000_units DESC
LIMIT 10""",
    "Q3. Buildings with the oldest overdue Class C": """
SELECT address, borough, overdue_class_c, max_days_overdue
FROM reporting.v_overdue_class_c
ORDER BY max_days_overdue DESC, overdue_class_c DESC
LIMIT 20""",
    "Q4. Median days to fix by class and borough, last 12 months": """
SELECT borough, class,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix) AS median_days
FROM reporting.v_violation
WHERE days_to_fix IS NOT NULL
  AND class IN ('A', 'B', 'C')
  AND inspection_date >= CURRENT_DATE - INTERVAL '12 months'
GROUP BY borough, class
ORDER BY borough, class""",
    "Q5. Heat and hot water violations each month": """
SELECT month, heat_violations, heat_change_vs_prior_month
FROM reporting.v_monthly_trend
ORDER BY month""",
    "Q6. Registrations with the most open Class C (raw tables)": """
SELECT b.registration_id,
       count(DISTINCT b.building_id) AS buildings,
       count(*)                      AS open_class_c
FROM violation v
JOIN building b ON b.building_id = v.building_id
WHERE v.class = 'C' AND v.open_or_closed = 'Open' AND b.registration_id IS NOT NULL
GROUP BY b.registration_id
ORDER BY open_class_c DESC
LIMIT 10""",
}
for title, query in ANALYST_EXAMPLES.items():
    api("POST", "/card", json={
        "name": title, "collection_id": COLL_ID, "display": "table",
        "description": "[LeaseCheck] analyst example, built by build_dashboard.py",
        "visualization_settings": {},
        "dataset_query": {"type": "native", "database": ANALYST_DB_ID,
                          "native": {"query": query.strip(), "template-tags": {}}},
    })

# Collections: everyone can open the dashboard (read only); only Analysts (and the admin)
# can open and save in the Analyst workspace.
cgraph = api("GET", "/collection/graph")
api("PUT", "/collection/graph", json={"revision": cgraph["revision"], "groups": {
    str(ALL_USERS): {"root": "read", str(COLL_ID): "none"},
    str(EXECUTIVES): {"root": "read", str(COLL_ID): "none"},
    str(ANALYSTS): {"root": "read", str(COLL_ID): "write"},
}})
print("Made the Analyst and Executive logins")

print("\nDone. Open the dashboard here:")
print(f"  {METABASE_URL}/dashboard/{dash['id']}")
print("Logins (sign out and back in to switch):")
print(f"  Admin:     {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
print(f"  Analyst:   {ANALYST_EMAIL} / {ANALYST_PASSWORD}   (New > SQL query; "
      f"examples in '{ANALYST_COLLECTION}')")
print(f"  Executive: {EXEC_EMAIL} / {EXEC_PASSWORD}   (dashboard only)")
