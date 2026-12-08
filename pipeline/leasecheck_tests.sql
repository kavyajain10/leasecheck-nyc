-- Constraint and trigger tests. Run after leasecheck_schema.sql on an empty database.
-- Each test tries to break a rule and prints PASS if the database stops it.
-- The last test checks the opposite: a Class C correct-by date before the issue date is
-- allowed, because that's normal in the real HPD data.

INSERT INTO status VALUES (1, 'NOV SENT OUT');
INSERT INTO neighborhood VALUES ('Financial District-Battery Park City', 1);
INSERT INTO building (building_id, boro_id, nta_name, house_number, street_name, block, lot)
VALUES (100, 1, 'Financial District-Battery Park City', '25', 'BROADWAY', 13, 27);
INSERT INTO unit (building_id, apartment) VALUES (100, '4B');
INSERT INTO notice VALUES (9001, '2025-01-10');

-- Correct-by left blank: trigger 1 should fill in 2025-01-10 + 30 days = 2025-02-09.
INSERT INTO violation (violation_id, building_id, unit_id, novid, class,
                       inspection_date, current_status_id, status_date, open_or_closed)
VALUES (1, 100, 1, 9001, 'B', '2025-01-08', 1, '2025-01-10', 'Open');

SELECT CASE WHEN original_correct_by = '2025-02-09' THEN 'PASS' ELSE 'FAIL' END
       AS trigger_1_fills_correct_by
FROM violation WHERE violation_id = 1;

CREATE FUNCTION expect_error(test TEXT, stmt TEXT) RETURNS TEXT AS $$
BEGIN
    EXECUTE stmt;
    RETURN 'FAIL  ' || test;
EXCEPTION WHEN OTHERS THEN
    RETURN 'PASS  ' || test || '  (' || SQLERRM || ')';
END;
$$ LANGUAGE plpgsql;

SELECT expect_error('class must be A, B, C or I',
    $$INSERT INTO violation_class VALUES ('D', 'x', 5)$$)
UNION ALL
SELECT expect_error('placeholder BIN rejected',
    $$INSERT INTO building_bin VALUES (100, 1000000)$$)
UNION ALL
SELECT expect_error('borough id must be 1-5',
    $$INSERT INTO borough VALUES (6, 'Long Island')$$)
UNION ALL
SELECT expect_error('trigger 2: Class B correct-by before issue date',
    $$INSERT INTO violation (violation_id, building_id, novid, class, inspection_date,
        original_correct_by, current_status_id, status_date, open_or_closed)
      VALUES (2, 100, 9001, 'B', '2025-01-05', '2025-01-09', 1, '2025-01-10', 'Open')$$)
UNION ALL
SELECT expect_error('correct-by before inspection date',
    $$INSERT INTO violation (violation_id, building_id, class, inspection_date,
        original_correct_by, current_status_id, status_date, open_or_closed)
      VALUES (5, 100, 'C', '2025-01-05', '2025-01-04', 1, '2025-01-05', 'Open')$$)
UNION ALL
SELECT expect_error('open_or_closed must be Open or Close',
    $$UPDATE violation SET open_or_closed = 'Done' WHERE violation_id = 1$$)
UNION ALL
SELECT expect_error('violations before 2024 are out of scope',
    $$INSERT INTO violation (violation_id, building_id, class, inspection_date,
        current_status_id, status_date, open_or_closed)
      VALUES (3, 100, 'A', '2023-06-01', 1, '2023-06-01', 'Open')$$)
UNION ALL
SELECT expect_error('violation must point to a real building',
    $$INSERT INTO violation (violation_id, building_id, class, inspection_date,
        current_status_id, status_date, open_or_closed)
      VALUES (4, 999, 'A', '2025-06-01', 1, '2025-06-01', 'Open')$$);

-- Class C with a correct-by date before the issue date should be accepted.
INSERT INTO violation (violation_id, building_id, novid, class, inspection_date,
                       original_correct_by, current_status_id, status_date, open_or_closed)
VALUES (6, 100, 9001, 'C', '2025-01-08', '2025-01-09', 1, '2025-01-10', 'Open');
SELECT CASE WHEN count(*) = 1 THEN 'PASS' ELSE 'FAIL' END AS class_c_early_deadline_allowed
FROM violation WHERE violation_id = 6;

DROP FUNCTION expect_error;
