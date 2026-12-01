-- APAN 5310 Project Checkpoint 5: example analyst queries (direct querying)
-- Team 6, LeaseCheck NYC. Run as a member of the analyst role, e.g. in pgAdmin, DBeaver or psql,
-- or from Python with pandas.read_sql. Each one was run on our full load (see the docx for timings).

-- Q1. Look up one building by address (what a renter types in). Uses idx_building_address.
SELECT *
FROM reporting.mv_building_report_card
WHERE address = '530 EAST 169 STREET';

-- Q2. Top 10 neighborhoods by open Class C violations per 1,000 legal units
--     (only neighborhoods with at least 2,000 units, so tiny ones don't top the list)
SELECT nta_name, borough, open_class_c, legal_units, open_c_per_1000_units
FROM reporting.v_neighborhood_rank
WHERE legal_units >= 2000
ORDER BY open_c_per_1000_units DESC
LIMIT 10;

-- Q3. Buildings with the oldest overdue Class C violations
SELECT address, borough, overdue_class_c, max_days_overdue
FROM reporting.v_overdue_class_c
ORDER BY max_days_overdue DESC, overdue_class_c DESC
LIMIT 20;

-- Q4. Median days to fix by class and borough in the last 12 months
SELECT borough, class,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix) AS median_days
FROM reporting.v_violation
WHERE days_to_fix IS NOT NULL
  AND class IN ('A', 'B', 'C')
  AND inspection_date >= CURRENT_DATE - INTERVAL '12 months'
GROUP BY borough, class
ORDER BY borough, class;

-- Q5. Heat season: heat and hot water violations each month
SELECT month, heat_violations, heat_change_vs_prior_month
FROM reporting.v_monthly_trend
ORDER BY month;

-- Q6. An analyst's own ad hoc question, straight on the base tables:
--     which landlords' registrations (registration_id) have the most open Class C across buildings?
SELECT b.registration_id,
       count(DISTINCT b.building_id) AS buildings,
       count(*)                      AS open_class_c
FROM violation v
JOIN building b ON b.building_id = v.building_id
WHERE v.class = 'C' AND v.open_or_closed = 'Open' AND b.registration_id IS NOT NULL
GROUP BY b.registration_id
ORDER BY open_class_c DESC
LIMIT 10;

-- Q7. Save a result for later work in the analyst sandbox (analysts can't write to the main tables)
CREATE TABLE IF NOT EXISTS sandbox.bronx_worst_2026 AS
SELECT * FROM reporting.v_worst_buildings
WHERE borough = 'Bronx' AND borough_percentile >= 99;

-- From Python (Jupyter):
--   import pandas as pd, psycopg2
--   conn = psycopg2.connect(host=..., dbname="leasecheck", user="ryan", password=...)
--   df = pd.read_sql("SELECT * FROM reporting.v_monthly_trend", conn)
