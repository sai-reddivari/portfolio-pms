"""Cross-fund fill history. A binary ticket preserves its native action and outcome."""
from datetime import timedelta

from .positions_common import Directory, filter_options, filter_rows, listed_type, report_date, rows, table_exists


def report(db, params=None):
    params = params or {}
    end = report_date(params.get("end_date"))
    start = report_date(params['start_date']) if params.get("start_date") else end-timedelta(days=59)
    if start>end:
        raise ValueError("Trade start date must be on or before end date")
    directory = Directory(db)
    base = """ FROM paper_book.booking b JOIN {fill} f USING(booking_id)
               JOIN {instrument} i ON i.instrument_id=f.instrument_id
               LEFT JOIN paper_book.cash_entry c ON c.booking_id=b.booking_id AND c.kind='PRINCIPAL'
               WHERE b.event_date BETWEEN %s AND %s"""
    columns = """SELECT b.booking_id,b.event_date AS date,b.account_id,b.sleeve_id,b.source,b.external_id,
                 f.instrument_id,f.price,f.fee,f.price_source,c.amount AS principal,"""
    data = rows(db,columns+"""i.symbol,i.name,i.subtype AS instrument_subtype,
                CASE WHEN f.quantity>0 THEN 'BUY' ELSE 'SELL' END AS action,NULL::text AS outcome,
                abs(f.quantity) AS quantity,f.quantity AS signed_quantity"""
                +base.format(fill='paper_book.listed_fill',instrument='paper_book.listed_instrument'),(start,end)) if table_exists(db,'paper_book.listed_fill') else []
    for r in data:
        r['instrument_type'] = listed_type(r['instrument_subtype'])
    data += rows(db,columns+"""i.ticker AS symbol,i.title AS name,'KALSHI_BINARY' AS instrument_subtype,
                'EVENT_CONTRACT' AS instrument_type,
                CASE WHEN b.source='KALSHI_PAPER_SETTLEMENT' THEN 'SETTLE' ELSE f.action END AS action,
                f.outcome,f.quantity,
                CASE WHEN f.opening_outcome='YES' THEN f.quantity ELSE -f.quantity END AS signed_quantity"""
                 +base.format(fill='paper_book.binary_fill',instrument='paper_market.instrument'),(start,end))
    if table_exists(db,"paper_book.perp_fill"):
        data += rows(db,"""SELECT b.booking_id,b.event_date AS date,b.account_id,b.sleeve_id,b.source,b.external_id,
                    f.instrument_id,f.ticker AS symbol,f.ticker AS name,'PERPETUAL' AS instrument_subtype,
                    'FUTURE' AS instrument_type,CASE WHEN f.signed_quantity>0 THEN 'BUY' ELSE 'SELL' END AS action,
                    NULL::text AS outcome,abs(f.signed_quantity) AS quantity,f.signed_quantity,f.price,f.fee,
                    'Kalshi paper order book' AS price_source,0::numeric AS principal
                    FROM paper_book.booking b JOIN paper_book.perp_fill f USING(booking_id)
                    WHERE b.event_date BETWEEN %s AND %s""",(start,end))
    if table_exists(db,"paper_book.fx_spot_fill"):
        data += rows(db,"""SELECT b.booking_id,b.event_date AS date,b.account_id,b.sleeve_id,b.source,b.external_id,
            f.instrument_id,i.provider_symbol AS symbol,i.name,i.instrument_subtype,'FX' AS instrument_type,
            CASE WHEN f.usd_quantity>0 THEN 'BUY' ELSE 'SELL' END AS action,NULL::text AS outcome,
            abs(f.usd_quantity) AS quantity,f.usd_quantity AS signed_quantity,f.jpy_per_usd AS price,
            f.fee_jpy AS fee,f.price_source,c.amount AS principal,f.filled_at,'JPY per USD' AS price_units
            FROM paper_book.booking b JOIN paper_book.fx_spot_fill f USING(booking_id)
            JOIN paper_ref.instrument i ON i.instrument_id=f.instrument_id
            JOIN paper_book.cash_entry c ON c.booking_id=b.booking_id AND c.kind='PRINCIPAL'
            WHERE b.event_date BETWEEN %s AND %s""",(start,end))
    for row in data:
        directory.describe(row)
    data.sort(key=lambda row:(row['date'],row['booking_id']),reverse=True)
    return dict(trades=filter_rows(data,params),start_date=str(start),end_date=str(end),filters=filter_options(data))
