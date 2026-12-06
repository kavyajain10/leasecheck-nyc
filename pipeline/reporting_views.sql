-- APAN 5310 Project Checkpoint 5: Customer interaction plan (PostgreSQL)
-- Team 6, LeaseCheck NYC: Kavya Jain, Bhavya Kumar, Ryan Estabrook, Robin Wang
-- Run after leasecheck_schema.sql (Checkpoint 3) and the ETL notebook (Checkpoint 4).
-- Safe to run again: views are replaced, roles and indexes are only created if missing.
--
-- Contents
--   1. reporting schema: 10 analytical views + 1 data-freshness view
--   2. Roles: etl_loader, analyst, executive (Metabase), app_reader
--   3. Extra indexes for the views (Robin)
--   4. Materialized view for the heaviest executive query, refreshed after each ETL run

CREATE SCHEMA IF NOT EXISTS reporting;

-- ---------------------------------------------------------------
-- 1. Analytical views (the 10 procedures from Checkpoint 2)
--    "Overdue" = still open after its correct-by date (the new date if HPD extended it).
--    "Days to fix" = inspection date to the date HPD closed it, for closed violations.
--    "Heat" = cited under Admin Code 27-2029 (heat) or 27-2031 (hot water).
-- ---------------------------------------------------------------

-- Helper: one row per violation with the fields every report needs.
CREATE OR REPLACE VIEW reporting.v_violation AS
SELECT v.violation_id,
       v.building_id,
       b.boro_id,
       br.name                                            AS borough,
       b.nta_name,
       b.council_district,
       v.unit_id,
       v.class,
       v.order_number,
       v.inspection_date,
       COALESCE(v.new_correct_by, v.original_correct_by)  AS correct_by,
       v.open_or_closed = 'Open'                          AS is_open,
       v.open_or_closed = 'Open'
         AND COALESCE(v.new_correct_by, v.original_correct_by) < CURRENT_DATE AS is_overdue,
       CASE WHEN v.open_or_closed = 'Close'
            THEN v.status_date - v.inspection_date END    AS days_to_fix,
       v.rent_impairing,
       v.nov_description ~ '^§ ?27-20(29|31)'           AS is_heat   -- heat (27-2029) or hot water (27-2031)
FROM violation v
JOIN building b  ON b.building_id = v.building_id
JOIN borough  br ON br.boro_id    = b.boro_id;

-- P1 (Kavya): overdue Class C violations by building
CREATE OR REPLACE VIEW reporting.v_overdue_class_c AS
SELECT b.building_id,
       b.house_number || ' ' || b.street_name AS address,
       br.name                                AS borough,
       b.nta_name,
       count(*)                               AS overdue_class_c,
       min(vv.correct_by)                     AS oldest_correct_by,
       CURRENT_DATE - min(vv.correct_by)      AS max_days_overdue
FROM reporting.v_violation vv
JOIN building b  ON b.building_id = vv.building_id
JOIN borough  br ON br.boro_id    = b.boro_id
WHERE vv.class = 'C' AND vv.is_overdue
GROUP BY b.building_id, address, br.name, b.nta_name;

-- P2 (Kavya): repair times by class and borough, by month
CREATE OR REPLACE VIEW reporting.v_repair_time AS
SELECT date_trunc('month', inspection_date)::date        AS month,
       borough,
       class,
       count(*)                                          AS closed_violations,
       round(avg(days_to_fix), 1)                        AS avg_days_to_fix,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_fix) AS median_days_to_fix
FROM reporting.v_violation
WHERE days_to_fix IS NOT NULL AND class <> 'I'
GROUP BY 1, 2, 3;

-- P3 (Kavya): repeat violations, the same order cited more than once in the same unit
CREATE OR REPLACE VIEW reporting.v_repeat_unit_violations AS
SELECT u.building_id,
       u.unit_id,
       u.apartment,
       v.order_number,
       count(*)               AS times_cited,
       min(v.inspection_date) AS first_cited,
       max(v.inspection_date) AS last_cited
FROM violation v
JOIN unit u ON u.unit_id = v.unit_id
WHERE v.order_number IS NOT NULL
GROUP BY u.building_id, u.unit_id, u.apartment, v.order_number
HAVING count(*) > 1;

-- P4 (Kavya): monthly violations and heat/hot water violations, with month-over-month change
CREATE OR REPLACE VIEW reporting.v_monthly_trend AS
SELECT month,
       violations,
       class_c,
       heat_violations,
       heat_violations - LAG(heat_violations) OVER (ORDER BY month) AS heat_change_vs_prior_month
FROM (
    SELECT date_trunc('month', inspection_date)::date AS month,
           count(*)                                    AS violations,
           count(*) FILTER (WHERE class = 'C')         AS class_c,
           count(*) FILTER (WHERE is_heat)             AS heat_violations
    FROM reporting.v_violation
    GROUP BY 1
) m;

-- P5 (Ryan): neighborhoods ranked by open Class C violations (count and per 1,000 legal units)
CREATE OR REPLACE VIEW reporting.v_neighborhood_rank AS
WITH units AS (
    SELECT nta_name, sum(legal_units) AS legal_units
    FROM building GROUP BY nta_name
), open_c AS (
    SELECT nta_name, count(*) AS open_class_c
    FROM reporting.v_violation
    WHERE class = 'C' AND is_open
    GROUP BY nta_name
)
SELECT n.nta_name,
       br.name                                   AS borough,
       COALESCE(o.open_class_c, 0)               AS open_class_c,
       u.legal_units,
       round(1000.0 * COALESCE(o.open_class_c, 0) / NULLIF(u.legal_units, 0), 1) AS open_c_per_1000_units,
       RANK() OVER (ORDER BY COALESCE(o.open_class_c, 0) DESC) AS rank_by_count
FROM neighborhood n
JOIN borough br  ON br.boro_id = n.boro_id
LEFT JOIN open_c o ON o.nta_name = n.nta_name
LEFT JOIN units  u ON u.nta_name = n.nta_name;

-- P6 (Ryan): a building compared with its neighborhood and borough averages (R9)
CREATE OR REPLACE VIEW reporting.v_building_comparison AS
WITH per_building AS (
    SELECT b.building_id, b.boro_id, b.nta_name, b.legal_units,
           count(vv.violation_id) FILTER (WHERE vv.is_open) AS open_violations,
           avg(vv.days_to_fix)                              AS avg_days_to_fix
    FROM building b
    LEFT JOIN reporting.v_violation vv ON vv.building_id = b.building_id
    GROUP BY b.building_id
)
SELECT building_id, nta_name, boro_id,
       open_violations,
       round(avg(open_violations) OVER (PARTITION BY nta_name), 1) AS nta_avg_open,
       round(avg(open_violations) OVER (PARTITION BY boro_id), 1)  AS boro_avg_open,
       round(avg_days_to_fix, 1)                                   AS avg_days_to_fix,
       round(avg(avg_days_to_fix) OVER (PARTITION BY nta_name), 1) AS nta_avg_days_to_fix,
       round(avg(avg_days_to_fix) OVER (PARTITION BY boro_id), 1)  AS boro_avg_days_to_fix
FROM per_building;

-- P7 (Ryan): fastest-worsening neighborhoods, new Class B+C violations quarter over quarter
CREATE OR REPLACE VIEW reporting.v_neighborhood_trend AS
SELECT nta_name, quarter, new_b_c,
       new_b_c - LAG(new_b_c) OVER w AS change_vs_prior_quarter,
       round(100.0 * (new_b_c - LAG(new_b_c) OVER w) / NULLIF(LAG(new_b_c) OVER w, 0), 1) AS pct_change
FROM (
    SELECT nta_name, date_trunc('quarter', inspection_date)::date AS quarter,
           count(*) AS new_b_c
    FROM reporting.v_violation
    WHERE class IN ('B', 'C') AND nta_name IS NOT NULL
    GROUP BY 1, 2
) q
WINDOW w AS (PARTITION BY nta_name ORDER BY quarter);

-- P8 (Robin): worst buildings, percentile of open violations per unit within the borough.
-- Fix: LEFT JOIN so buildings with zero open violations are ranked too (they sit at the
-- bottom), otherwise the percentile is only among buildings that already have problems.
-- Buildings with fewer than 3 legal units are left out, because one violation in a
-- 1-2 unit house would put it above large buildings with many problems.
CREATE OR REPLACE VIEW reporting.v_worst_buildings AS
SELECT b.building_id,
       b.house_number || ' ' || b.street_name AS address,
       br.name                                AS borough,
       b.nta_name,
       b.legal_units,
       count(v.violation_id)                  AS open_violations,
       round(count(v.violation_id)::numeric / b.legal_units, 2) AS open_per_unit,
       round((100 * PERCENT_RANK() OVER (PARTITION BY b.boro_id
                    ORDER BY count(v.violation_id)::numeric / b.legal_units))::numeric, 1) AS borough_percentile
FROM building b
JOIN borough br ON br.boro_id = b.boro_id
LEFT JOIN violation v ON v.building_id = b.building_id AND v.open_or_closed = 'Open'
WHERE b.legal_units >= 3
GROUP BY b.building_id, br.name;

-- P9 (Robin): building report card (R8), what LeaseCheck shows a renter
CREATE OR REPLACE VIEW reporting.v_building_report_card AS
SELECT b.building_id,
       b.house_number || ' ' || b.street_name                  AS address,
       br.name                                                 AS borough,
       b.zip,
       b.nta_name,
       b.legal_units,
       count(vv.violation_id) FILTER (WHERE vv.is_open AND vv.class = 'A') AS open_a,
       count(vv.violation_id) FILTER (WHERE vv.is_open AND vv.class = 'B') AS open_b,
       count(vv.violation_id) FILTER (WHERE vv.is_open AND vv.class = 'C') AS open_c,
       count(vv.violation_id) FILTER (WHERE vv.is_overdue)                 AS overdue,
       count(vv.violation_id) FILTER (WHERE vv.is_open AND vv.rent_impairing) AS open_rent_impairing,
       round(avg(vv.days_to_fix) FILTER (WHERE vv.class = 'C'), 1)         AS avg_days_to_fix_c,
       COALESCE(max(rp.repeat_problems), 0)                                AS repeat_problems,
       max(vv.inspection_date)                                             AS last_inspection
FROM building b
JOIN borough br ON br.boro_id = b.boro_id
LEFT JOIN reporting.v_violation vv ON vv.building_id = b.building_id
LEFT JOIN (SELECT building_id, count(*) AS repeat_problems
           FROM reporting.v_repeat_unit_violations
           GROUP BY building_id) rp ON rp.building_id = b.building_id
GROUP BY b.building_id, br.name;

-- P10 (Robin): open rent-impairing violations by council district
CREATE OR REPLACE VIEW reporting.v_rent_impairing_by_district AS
SELECT council_district,
       count(*)                    AS open_rent_impairing,
       count(DISTINCT building_id) AS buildings
FROM reporting.v_violation
WHERE is_open AND rent_impairing AND council_district IS NOT NULL
GROUP BY council_district;

-- R11: how current the data is (shown on every dashboard)
CREATE OR REPLACE VIEW reporting.v_data_freshness AS
SELECT table_name, last_refreshed, rows_inserted, rows_updated, rows_rejected
FROM table_refresh;

-- ---------------------------------------------------------------
-- 2. Roles. Group roles hold the privileges; each person or tool gets its own
--    LOGIN role that is a member of one group. Time limits are set on the login
--    role, because PostgreSQL doesn't pass a group's settings on to its members:
--
--    CREATE ROLE ryan     LOGIN PASSWORD '...' IN ROLE analyst;    ALTER ROLE ryan     SET statement_timeout = '5min';
--    CREATE ROLE metabase LOGIN PASSWORD '...' IN ROLE executive;  ALTER ROLE metabase SET statement_timeout = '30s';
--    CREATE ROLE website  LOGIN PASSWORD '...' IN ROLE app_reader; ALTER ROLE website  SET statement_timeout = '5s';
--    CREATE ROLE etl      LOGIN PASSWORD '...' IN ROLE etl_loader;
-- ---------------------------------------------------------------

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'etl_loader') THEN CREATE ROLE etl_loader; END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'analyst')    THEN CREATE ROLE analyst;    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'executive')  THEN CREATE ROLE executive;  END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_reader') THEN CREATE ROLE app_reader; END IF;
END $$;

-- ETL (the cron job): reads and writes the data tables, nothing else
GRANT USAGE ON SCHEMA public TO etl_loader;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO etl_loader;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO etl_loader;

-- Analysts: read every table and view, and build their own tables in a sandbox schema.
-- They can't change the loaded data.
CREATE SCHEMA IF NOT EXISTS sandbox;
GRANT USAGE ON SCHEMA public, reporting TO analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA public, reporting TO analyst;
GRANT USAGE, CREATE ON SCHEMA sandbox TO analyst;

-- Executives (Metabase's login): the reporting views only, never the raw tables
GRANT USAGE ON SCHEMA reporting TO executive;
GRANT SELECT ON ALL TABLES IN SCHEMA reporting TO executive;

-- LeaseCheck website: the renter report card and nothing else
GRANT USAGE ON SCHEMA reporting TO app_reader;
GRANT SELECT ON reporting.v_building_report_card TO app_reader;

-- Views made later get the same grants automatically
ALTER DEFAULT PRIVILEGES IN SCHEMA reporting GRANT SELECT ON TABLES TO analyst, executive;
ALTER DEFAULT PRIVILEGES IN SCHEMA public    GRANT SELECT ON TABLES TO analyst;

-- ---------------------------------------------------------------
-- 3. Extra indexes (on top of the 4 from Checkpoint 3), each for a specific view
-- ---------------------------------------------------------------

-- Report card, overdue and neighborhood views only look at open violations
CREATE INDEX IF NOT EXISTS idx_violation_open_building
    ON violation (building_id, class) WHERE open_or_closed = 'Open';
-- Repeat-problem view groups by unit and order
CREATE INDEX IF NOT EXISTS idx_violation_unit_order ON violation (unit_id, order_number);
-- Renter address lookup: WHERE street_name = ... AND house_number = ...
CREATE INDEX IF NOT EXISTS idx_building_address ON building (street_name, house_number);
-- Joins from violation to notice
CREATE INDEX IF NOT EXISTS idx_violation_novid ON violation (novid);

-- ---------------------------------------------------------------
-- 4. Materialized report card. The website and the executive dashboard read
--    this snapshot instead of re-counting 2.7M violations on every page view.
--    The ETL refreshes it after each daily load (about 10 seconds, without locking
--    readers thanks to CONCURRENTLY and the unique index).
-- ---------------------------------------------------------------

DROP MATERIALIZED VIEW IF EXISTS reporting.mv_building_report_card;
CREATE MATERIALIZED VIEW reporting.mv_building_report_card AS
SELECT * FROM reporting.v_building_report_card;
CREATE UNIQUE INDEX ON reporting.mv_building_report_card (building_id);
CREATE INDEX ON reporting.mv_building_report_card (address);   -- renter address search
GRANT SELECT ON reporting.mv_building_report_card TO analyst, executive, app_reader;

-- Added as the last line of the daily ETL:
-- REFRESH MATERIALIZED VIEW CONCURRENTLY reporting.mv_building_report_card;
ANALYZE;
