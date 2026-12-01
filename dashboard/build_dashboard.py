"""
LeaseCheck NYC: builds the executive dashboard in Metabase automatically.

What it does (safe to run again; it replaces the old dashboard):
  1. finishes Metabase's first-time setup (creates the admin login below), or logs in
  2. connects Metabase to the leasecheck database as metabase_user (executive role)
  3. creates the 12 cards (questions) and the dashboard with its filters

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

# Remove the dashboard and cards from an earlier run, so re-running gives one clean copy
for d in api("GET", "/dashboard/"):
    if d["name"] == DASHBOARD_NAME:
        api("PUT", f"/dashboard/{d['id']}", json={"archived": True})
for c in api("GET", "/card/"):
    if c.get("description", "") and c["description"].startswith("[LeaseCheck]"):
        api("PUT", f"/card/{c['id']}", json={"archived": True})

# 3. Cards ---------------------------------------------------------------------------
# Every card is a SQL query on the reporting views. Text in [[ ]] only applies when the
# matching dashboard filter is set, so every card follows the filters it can use.
F_BORO = "[[AND borough = {{borough}}]]"
F_NTA = "[[AND nta_name ILIKE '%' || {{neighborhood}} || '%']]"
F_FROM = "[[AND inspection_date >= {{date_from}}]]"
F_TO = "[[AND inspection_date <= {{date_to}}]]"
F_CLASS = "[[AND class = {{class}}]]"
F_BEDBUG = ("[[AND ({{exclude_bedbug}} = 'No' OR order_number IS NULL "
            f"OR order_number <> '{BEDBUG_ORDER}')]]")
GEO_DATE = f"{F_BORO}\n  {F_NTA}\n  {F_FROM}\n  {F_TO}"

TAGS = {
    "borough": ("Borough", "text"), "neighborhood": ("Neighborhood", "text"),
    "date_from": ("Inspected from", "date"), "date_to": ("Inspected to", "date"),
    "class": ("Class", "text"), "exclude_bedbug": ("Exclude bedbug-report orders", "text"),
    "address": ("Address", "text"),
}

CARDS = [
    # key, title, display, sql, visualization settings
    ("open_c", "Open Class C violations", "scalar", f"""
SELECT count(*) AS open_class_c
FROM reporting.v_violation
WHERE class = 'C' AND is_open
  {GEO_DATE}""", {}),

    ("overdue_c", "Overdue Class C (past deadline)", "scalar", f"""
SELECT count(*) AS overdue_class_c
FROM reporting.v_violation
WHERE class = 'C' AND is_overdue
  {GEO_DATE}""", {}),

    ("bldg_c", "Buildings with open Class C", "scalar", f"""
SELECT count(DISTINCT building_id) AS buildings
FROM reporting.v_violation
WHERE class = 'C' AND is_open
  {GEO_DATE}""", {}),

    ("median_c", "Median days to close Class C", "scalar", f"""
SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix)) AS median_days
FROM reporting.v_violation
WHERE class = 'C' AND days_to_fix IS NOT NULL
  {GEO_DATE}""", {"scalar.suffix": " days"}),

    ("trend", "New violations per month, by class", "line", f"""
SELECT date_trunc('month', inspection_date)::date AS month, class, count(*) AS violations
FROM reporting.v_violation
WHERE class IN ('A', 'B', 'C')
  AND inspection_date < date_trunc('month', CURRENT_DATE)   -- skip the unfinished month
  {GEO_DATE}
  {F_CLASS}
  {F_BEDBUG}
GROUP BY 1, 2
ORDER BY 1""", {"graph.dimensions": ["month", "class"], "graph.metrics": ["violations"],
                "graph.x_axis.title_text": "", "graph.y_axis.title_text": "Violations",
                "series_settings": {"A": {"color": "#257de0"}, "B": {"color": "#f47230"},
                                    "C": {"color": "#d64545"}}}),

    ("heat", "Heat and hot water violations per month", "bar", f"""
SELECT date_trunc('month', inspection_date)::date AS month,
       count(*) AS heat_violations
FROM reporting.v_violation
WHERE is_heat
  AND inspection_date < date_trunc('month', CURRENT_DATE)
  {GEO_DATE}
GROUP BY 1
ORDER BY 1""", {"graph.dimensions": ["month"], "graph.metrics": ["heat_violations"],
                "graph.x_axis.title_text": "", "graph.y_axis.title_text": "Violations",
                "series_settings": {"heat_violations": {"color": "#f47230"}}}),

    ("nta_rank", "Open Class C per 1,000 apts", "row", f"""
SELECT o.nta_name AS neighborhood,
       round(1000.0 * o.open_c / r.legal_units, 1) AS open_c_per_1000_apts
FROM (SELECT nta_name, count(*) AS open_c
      FROM reporting.v_violation
      WHERE class = 'C' AND is_open
        {GEO_DATE}
      GROUP BY nta_name) o
JOIN reporting.v_neighborhood_rank r ON r.nta_name = o.nta_name
WHERE r.legal_units >= 2000          -- skip tiny neighborhoods
ORDER BY 2 DESC
LIMIT 10""", {"graph.dimensions": ["neighborhood"], "graph.metrics": ["open_c_per_1000_apts"],
              "series_settings": {"open_c_per_1000_apts": {"color": "#d64545"}},
              "graph.show_values": True, "graph.x_axis.title_text": "",
              "graph.y_axis.title_text": ""}),

    ("boro_median", "Days to close Class C", "row", f"""
SELECT borough,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix)) AS median_days
FROM reporting.v_violation
WHERE class = 'C' AND days_to_fix IS NOT NULL
  {GEO_DATE}
GROUP BY borough
ORDER BY 2 DESC""", {"graph.dimensions": ["borough"], "graph.metrics": ["median_days"],
                     "series_settings": {"median_days": {"color": "#257de0"}},
                     "graph.show_values": True, "graph.x_axis.title_text": "",
                     "graph.y_axis.title_text": ""}),

    ("worst", "Worst buildings: open violations per apartment", "table", f"""
SELECT address, borough, nta_name AS neighborhood, legal_units AS apartments,
       open_violations, open_per_unit AS open_per_apartment,
       borough_percentile
FROM reporting.v_worst_buildings
WHERE legal_units >= 20             -- skip very small buildings
  {F_BORO}
  {F_NTA}
ORDER BY open_per_unit DESC
LIMIT 25""", {}),

    ("report_card", "Renter report card: look up a building", "table", f"""
SELECT address, borough, zip, nta_name AS neighborhood, legal_units AS apartments,
       open_c, open_b, open_a, overdue, open_rent_impairing,
       avg_days_to_fix_c, repeat_problems, last_inspection
FROM reporting.mv_building_report_card
WHERE 1 = 1
  [[AND address ILIKE '%' || {{{{address}}}} || '%']]
  {F_BORO}
  {F_NTA}
ORDER BY open_c DESC, overdue DESC
LIMIT 50""", {}),

    ("rent_imp", "Open rent-impairing, by council district", "bar", """
SELECT council_district::text AS council_district, open_rent_impairing
FROM reporting.v_rent_impairing_by_district
ORDER BY open_rent_impairing DESC
LIMIT 15""", {"graph.dimensions": ["council_district"], "graph.metrics": ["open_rent_impairing"],
              "series_settings": {"open_rent_impairing": {"color": "#257de0"}},
              "graph.x_axis.title_text": "Council district", "graph.y_axis.title_text": ""}),

    ("fresh", "Data last refreshed (UTC)", "scalar", """
SELECT to_char(max(last_refreshed) AT TIME ZONE 'UTC', 'Mon DD, YYYY HH24:MI') AS last_refreshed
FROM reporting.v_data_freshness""", {}),
]

card_ids, card_tags = {}, {}
for key, title, display, query, viz in CARDS:
    query = query.replace("{{{{address}}}}", "{{address}}").strip()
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

# 4. Dashboard, filters and layout (24 columns wide) --------------------------------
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
     "sectionId": "string", "values_query_type": "none", "tag": "address"},
]

dash = api("POST", "/dashboard", json={
    "name": DASHBOARD_NAME,
    "description": "HPD housing code violations inspected since January 2024. "
                   "Built on the reporting views; read-only executive login.",
    "parameters": [{k: v for k, v in p.items() if k != "tag"} for p in PARAMS],
})

INTRO = ("**How to read this.** Class C = immediately hazardous (no heat, rodents, lead paint), "
         "legally due in 24 hours. **Open** = not yet closed by HPD. **Overdue** = open past its "
         "correct-by date. **Days to close** = inspection to the day HPD closed it. "
         "Filters apply to every card that has that field; the neighborhood and address boxes "
         "match part of a name (e.g. *Belmont*, *GRAND CONCOURSE*).")

LAYOUT = [  # key, col, row, width, height
    ("open_c", 0, 0, 6, 3), ("overdue_c", 6, 0, 6, 3), ("bldg_c", 12, 0, 6, 3),
    ("median_c", 18, 0, 6, 3),
    ("trend", 0, 3, 12, 6), ("heat", 12, 3, 12, 6),
    ("nta_rank", 0, 9, 9, 7), ("boro_median", 9, 9, 6, 7), ("rent_imp", 15, 9, 9, 7),
    ("worst", 0, 16, 24, 7),
    ("report_card", 0, 23, 24, 7),
    ("fresh", 0, 30, 6, 3),
]

dashcards = []
for i, (key, col, row, w, h) in enumerate(LAYOUT, start=1):
    mappings = [{"parameter_id": p["id"], "card_id": card_ids[key],
                 "target": ["variable", ["template-tag", p["tag"]]]}
                for p in PARAMS if p["tag"] in card_tags[key]]
    dashcards.append({"id": -i, "card_id": card_ids[key], "col": col, "row": row,
                      "size_x": w, "size_y": h, "parameter_mappings": mappings,
                      "visualization_settings": {}})
dashcards.append({"id": -100, "card_id": None, "col": 6, "row": 30, "size_x": 18, "size_y": 3,
                  "parameter_mappings": [],
                  "visualization_settings": {"virtual_card": {"name": None, "display": "text",
                                             "visualization_settings": {}, "dataset_query": {},
                                             "archived": False}, "text": INTRO}})

api("PUT", f"/dashboard/{dash['id']}", json={"dashcards": dashcards})

print("\nDone. Open the dashboard here:")
print(f"  {METABASE_URL}/dashboard/{dash['id']}")
print(f"Metabase login: {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
