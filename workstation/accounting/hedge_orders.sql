CREATE TABLE IF NOT EXISTS paper_book.hedge_ticket (
    ticket_id text PRIMARY KEY, portfolio_id bigint NOT NULL, account_id bigint NOT NULL,
    sleeve_id bigint NOT NULL, funding_sleeve_id bigint NOT NULL,
    ticker text NOT NULL, side text NOT NULL CHECK(side IN('YES','NO')),
    quantity integer NOT NULL CHECK(quantity>0), limit_price numeric NOT NULL CHECK(limit_price>0 AND limit_price<1),
    group_id text NOT NULL, group_budget numeric NOT NULL CHECK(group_budget>0),
    decision_at timestamptz NOT NULL DEFAULT clock_timestamp(), expires_at timestamptz NOT NULL,
    assessment jsonb NOT NULL, state text NOT NULL DEFAULT 'WAITING' CHECK
      (state IN ('WAITING','OBSERVING','CAPTURED','BOOKED','UNFILLED','REVIEW','EXPIRED')),
    observed_at timestamptz, evidence jsonb, reason text, booked_cost numeric CHECK(booked_cost>0),
    booking_id bigint UNIQUE REFERENCES paper_book.booking,
    funding_out_id bigint UNIQUE REFERENCES paper_book.booking,
    funding_in_id bigint UNIQUE REFERENCES paper_book.booking,
    FOREIGN KEY(portfolio_id,account_id) REFERENCES paper_book.account(portfolio_id,account_id),
    FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id),
    FOREIGN KEY(portfolio_id,funding_sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id),
    CHECK(sleeve_id<>funding_sleeve_id),
    CHECK(state<>'BOOKED' OR (booking_id IS NOT NULL AND booked_cost IS NOT NULL
          AND funding_out_id IS NOT NULL AND funding_in_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS paper_book.hedge_reassessment (
    ticket_id text REFERENCES paper_book.hedge_ticket,
    source_booking_id bigint REFERENCES paper_book.listed_fill(booking_id),
    assessed_at timestamptz NOT NULL DEFAULT clock_timestamp(), assessment jsonb NOT NULL,
    PRIMARY KEY (ticket_id,source_booking_id)
);
GRANT SELECT ON paper_book.hedge_ticket,paper_book.hedge_reassessment TO saix_reader;
