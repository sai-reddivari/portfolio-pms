CREATE TABLE IF NOT EXISTS paper_ref.factor_import (
    bundle text PRIMARY KEY, checksum text NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_ref.factor_estimate (
    series text NOT NULL, session date NOT NULL, instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,
    security_key text NOT NULL, model_version text NOT NULL, input_vintage text, measurement_date date,
    last_observation_date date, availability_status text NOT NULL, status text NOT NULL,
    input_verified_at timestamptz, estimate_verified_at timestamptz, build_timestamp timestamptz,
    sessions_old integer, observations integer,
    beta_mkt_rf double precision, beta_smb double precision, beta_hml double precision,
    beta_rmw double precision, beta_cma double precision, beta_mom double precision,
    PRIMARY KEY (series, session, instrument_id)
);

CREATE TABLE IF NOT EXISTS paper_ref.factor_covariance (
    model_version text NOT NULL, input_vintage text NOT NULL, measurement_date date NOT NULL,
    factor_row text NOT NULL, availability_status text NOT NULL, status text NOT NULL,
    input_verified_at timestamptz,
    mkt_rf double precision, smb double precision, hml double precision,
    rmw double precision, cma double precision, mom double precision,
    PRIMARY KEY (model_version, input_vintage, measurement_date, factor_row)
);
GRANT SELECT ON paper_ref.factor_estimate, paper_ref.factor_covariance TO saix_reader;
