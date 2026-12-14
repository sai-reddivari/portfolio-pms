CREATE TABLE IF NOT EXISTS paper_book.strategy (
    strategy_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    name text NOT NULL,
    UNIQUE(portfolio_id, name),
    UNIQUE(portfolio_id, strategy_id)
);

-- A physical sleeve is already the allocation key on every booked fill.
-- This maps it to its sole strategy parent without rewriting historical fills.
CREATE TABLE IF NOT EXISTS paper_book.sub_strategy (
    sleeve_id bigint PRIMARY KEY,
    portfolio_id bigint NOT NULL,
    strategy_id bigint NOT NULL,
    name text NOT NULL,
    UNIQUE(strategy_id, name),
    FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id),
    FOREIGN KEY(portfolio_id,strategy_id) REFERENCES paper_book.strategy(portfolio_id,strategy_id)
);
CREATE OR REPLACE VIEW paper_book.strategy_directory AS
SELECT s.portfolio_id,p.name AS portfolio,s.strategy_id,s.name AS strategy,
       u.sleeve_id,l.name AS sleeve,u.name AS sub_strategy
FROM paper_book.strategy s JOIN paper_book.portfolio p USING(portfolio_id)
JOIN paper_book.sub_strategy u USING(portfolio_id,strategy_id)
JOIN paper_book.sleeve l USING(portfolio_id,sleeve_id);
GRANT SELECT ON paper_book.strategy,paper_book.sub_strategy,paper_book.strategy_directory TO saix_reader;

CREATE TABLE IF NOT EXISTS paper_book.listed_trade_proposal (
    proposal_id text PRIMARY KEY,
    portfolio_id bigint NOT NULL,
    account_id bigint NOT NULL,
    sleeve_id bigint NOT NULL,
    instrument_id bigint NOT NULL,
    as_of_session date NOT NULL,
    decided_at timestamptz NOT NULL,
    execution_session date NOT NULL,
    symbol text NOT NULL,
    signed_quantity integer NOT NULL CHECK(signed_quantity<>0),
    held_quantity numeric NOT NULL,
    execution_basis text NOT NULL,
    purpose text NOT NULL,
    CHECK(execution_session>as_of_session),
    FOREIGN KEY(portfolio_id,account_id) REFERENCES paper_book.account(portfolio_id,account_id),
    FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id)
);
GRANT SELECT ON paper_book.listed_trade_proposal TO saix_reader;
