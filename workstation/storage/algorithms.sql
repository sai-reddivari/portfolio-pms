CREATE TABLE IF NOT EXISTS paper_book.algorithm (
    key text PRIMARY KEY, name text NOT NULL, purpose text NOT NULL,
    decision_rule text NOT NULL, execution text NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_book.algorithm_assignment (
    key text NOT NULL REFERENCES paper_book.algorithm, portfolio_id bigint NOT NULL,
    strategy_id bigint NOT NULL, sleeve_id bigint NOT NULL,
    PRIMARY KEY(key,portfolio_id,strategy_id,sleeve_id),
    FOREIGN KEY(portfolio_id,strategy_id) REFERENCES paper_book.strategy(portfolio_id,strategy_id),
    FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id)
);
GRANT SELECT ON paper_book.algorithm,paper_book.algorithm_assignment TO saix_reader;
