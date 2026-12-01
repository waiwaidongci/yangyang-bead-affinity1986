-- Late same-bead re-tests and per-color-card blind validation.
--
-- A retained-sample bead re-measured later is booked under a new record id in
-- ``late_records``.  A repeat carries ``same_as`` pointing at the record it
-- repeats; ``source_id`` is the resolved earliest id for that physical bead.
-- Independent replenishment samples carry no ``same_as`` (their own id is the
-- source).  UNIQUE (dataset_id, record_id) makes booking idempotent so a
-- supplementary-sample retry is never counted twice.
--
-- The original observation dataset is never mutated: signed reports keep
-- reading back the exact rows they were signed on.  ``blind_holds`` records,
-- per run and per exemplar color card, that blind validation was suspended by a
-- later same-bead booking and whether it has resumed.

CREATE TABLE late_records (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    record_id text NOT NULL,
    same_as text,
    source_id text NOT NULL,
    chroma double precision NOT NULL CHECK (chroma BETWEEN 0 AND 100),
    red_green_ratio double precision NOT NULL CHECK (red_green_ratio BETWEEN 0.1 AND 4),
    blue_green_ratio double precision NOT NULL CHECK (blue_green_ratio BETWEEN 0.1 AND 4),
    note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 300),
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (same_as IS NULL OR same_as <> record_id),
    CHECK (same_as IS NULL OR char_length(note) >= 4),
    UNIQUE (dataset_id, record_id)
);
CREATE INDEX late_records_source ON late_records (dataset_id, source_id, id);
CREATE INDEX late_records_repeat ON late_records (dataset_id, id) WHERE same_as IS NOT NULL;

CREATE TABLE blind_holds (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    run_id uuid NOT NULL REFERENCES runs(id),
    exemplar_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('suspended','resumed')),
    reason text NOT NULL,
    trigger_record_id text NOT NULL,
    tolerance_line double precision NOT NULL CHECK (tolerance_line >= 0),
    original_sha256 char(64) NOT NULL,
    expected_samples integer NOT NULL CHECK (expected_samples >= 0),
    independent_samples integer,
    max_swatch_distance double precision,
    link_sequence bigint NOT NULL,
    suspended_at timestamptz NOT NULL DEFAULT now(),
    resumed_at timestamptz,
    resumed_by uuid REFERENCES users(id),
    CHECK ((status = 'resumed') = (resumed_at IS NOT NULL)),
    UNIQUE (run_id, exemplar_id)
);
CREATE INDEX blind_holds_status ON blind_holds (dataset_id, status, run_id);
