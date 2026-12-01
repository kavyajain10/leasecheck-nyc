-- APAN 5310 Project Checkpoint 3: Database schema (PostgreSQL)
-- Team 6, LeaseCheck NYC: Kavya Jain, Bhavya Kumar, Ryan Estabrook, Robin Wang
-- Data: HPD Housing Maintenance Code Violations (NYC Open Data, wvxf-dwi5), 2024 onward.
-- Tested by loading 50,000 real HPD violations from 2024-2026 (see real_data_test.md).

DROP TABLE IF EXISTS violation, notice, unit, building_bin, building,
                     neighborhood, borough,
                     status, order_type, violation_class CASCADE;

-- ---------------------------------------------------------------
-- Lookup tables (Bhavya)
-- ---------------------------------------------------------------

CREATE TABLE violation_class (
    class            CHAR(1) PRIMARY KEY CHECK (class IN ('A', 'B', 'C', 'I')),
    description      VARCHAR(60) NOT NULL,
    days_to_correct  INT CHECK (days_to_correct > 0)   -- NULL for Class I (no deadline)
);

CREATE TABLE order_type (
    order_number   VARCHAR(10) PRIMARY KEY,
    standard_text  TEXT
);

CREATE TABLE status (
    status_id    INT PRIMARY KEY,
    status_name  VARCHAR(80) NOT NULL UNIQUE
);

-- ---------------------------------------------------------------
-- Geography (Ryan)
-- ---------------------------------------------------------------

CREATE TABLE borough (
    boro_id  INT PRIMARY KEY CHECK (boro_id BETWEEN 1 AND 5),
    name     VARCHAR(20) NOT NULL UNIQUE
);

-- HPD gives the neighborhood (NTA) by name only, so the name is the key.
CREATE TABLE neighborhood (
    nta_name  VARCHAR(60) PRIMARY KEY,
    boro_id   INT NOT NULL REFERENCES borough (boro_id)
);

-- ---------------------------------------------------------------
-- Buildings (Robin)
-- ---------------------------------------------------------------

CREATE TABLE building (
    building_id       INT PRIMARY KEY,
    registration_id   INT,
    boro_id           INT NOT NULL REFERENCES borough (boro_id),
    nta_name          VARCHAR(60) REFERENCES neighborhood (nta_name),  -- NULL if no geo data
    house_number      VARCHAR(20) NOT NULL,
    street_name       VARCHAR(100) NOT NULL,
    zip               CHAR(5),
    block             INT NOT NULL,
    lot               INT NOT NULL,
    community_board   INT,
    council_district  INT CHECK (council_district BETWEEN 1 AND 51),
    latitude          NUMERIC(9,6),
    longitude         NUMERIC(9,6)
);

-- A building can have more than one DOB building number (BIN).
CREATE TABLE building_bin (
    building_id  INT NOT NULL REFERENCES building (building_id),
    bin          INT NOT NULL CHECK (bin % 1000000 <> 0),  -- 1000000, 2000000, ... are placeholders
    PRIMARY KEY (building_id, bin)
);

CREATE TABLE unit (
    unit_id      SERIAL PRIMARY KEY,
    building_id  INT NOT NULL REFERENCES building (building_id),
    apartment    VARCHAR(20) NOT NULL,
    UNIQUE (building_id, apartment)
);

-- ---------------------------------------------------------------
-- Violations (Kavya)
-- ---------------------------------------------------------------

CREATE TABLE notice (
    novid            INT PRIMARY KEY,
    nov_issued_date  DATE NOT NULL
);

CREATE TABLE violation (
    violation_id         INT PRIMARY KEY,
    building_id          INT NOT NULL REFERENCES building (building_id),
    unit_id              INT REFERENCES unit (unit_id),          -- NULL = public area
    novid                INT REFERENCES notice (novid),          -- NULL = no notice
    class                CHAR(1) NOT NULL REFERENCES violation_class (class),
    order_number         VARCHAR(10) REFERENCES order_type (order_number),
    story                VARCHAR(10),
    inspection_date      DATE NOT NULL CHECK (inspection_date >= '2024-01-01'),
    approved_date        DATE,
    original_correct_by  DATE CHECK (original_correct_by >= inspection_date),
    original_certify_by  DATE,
    new_correct_by       DATE,
    new_certify_by       DATE,
    certified_date       DATE,
    nov_description      TEXT,
    current_status_id    INT NOT NULL REFERENCES status (status_id),
    status_date          DATE NOT NULL,
    open_or_closed       VARCHAR(5) NOT NULL CHECK (open_or_closed IN ('Open', 'Close')),
    rent_impairing       BOOLEAN NOT NULL DEFAULT FALSE
);

-- ---------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------

-- Trigger 1: if HPD left the correct-by date blank, fill it in as
-- issue date (or inspection date if there's no notice) + the class's days to correct.
CREATE OR REPLACE FUNCTION fill_correct_by() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.original_correct_by IS NULL THEN
        NEW.original_correct_by :=
            COALESCE((SELECT nov_issued_date FROM notice WHERE novid = NEW.novid),
                     NEW.inspection_date)
            + (SELECT days_to_correct FROM violation_class WHERE class = NEW.class);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER a_fill_correct_by          -- "a_" so it runs before trigger 2
BEFORE INSERT ON violation
FOR EACH ROW EXECUTE FUNCTION fill_correct_by();

-- Trigger 2: for Class A and B, a correct-by date can't come before the
-- notice's issue date. Class C is skipped: its 24-hour deadline runs from the
-- inspection, and HPD often mails the notice a day or more later.
CREATE OR REPLACE FUNCTION check_correct_by() RETURNS TRIGGER AS $$
DECLARE
    issued DATE;
BEGIN
    IF NEW.class NOT IN ('A', 'B') THEN
        RETURN NEW;
    END IF;
    SELECT nov_issued_date INTO issued FROM notice WHERE novid = NEW.novid;
    IF NEW.original_correct_by < issued OR NEW.new_correct_by < issued THEN
        RAISE EXCEPTION 'Violation %: correct-by date is before the notice issue date (%)',
            NEW.violation_id, issued;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER b_check_correct_by
BEFORE INSERT OR UPDATE ON violation
FOR EACH ROW EXECUTE FUNCTION check_correct_by();

-- ---------------------------------------------------------------
-- Indexes on the columns we filter and join on most
-- ---------------------------------------------------------------

CREATE INDEX idx_building_nta        ON building (nta_name);
CREATE INDEX idx_violation_building  ON violation (building_id);
CREATE INDEX idx_violation_class     ON violation (class, open_or_closed);
CREATE INDEX idx_violation_date      ON violation (inspection_date);

-- ---------------------------------------------------------------
-- Lookup values
-- ---------------------------------------------------------------

INSERT INTO borough VALUES
    (1, 'Manhattan'), (2, 'Bronx'), (3, 'Brooklyn'), (4, 'Queens'), (5, 'Staten Island');

INSERT INTO violation_class VALUES
    ('A', 'Non-hazardous', 90),
    ('B', 'Hazardous', 30),
    ('C', 'Immediately hazardous', 1),
    ('I', 'Information order', NULL);
