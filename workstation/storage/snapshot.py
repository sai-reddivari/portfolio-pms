"""Make a verified, atomic, read-only SQLite inspection copy of the local PostgreSQL database."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile

import psycopg
from psycopg import sql

root = Path(__file__).resolve().parents[2]
target = root / 'output' / 'workstation_postgres.sqlite'
def quote(text):
    return '"' + text.replace('"', '""') + '"'

def name_list(names):
    return '(' + ', '.join(quote(name) for name in names) + ')'

def local_name(schema, name):
    return schema + '__' + name

constraint_query = """
SELECT c.contype, ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY k(num,pos)
                        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.pos),
       rn.nspname, rr.relname,
       ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY k(num,pos)
             JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.num ORDER BY k.pos)
FROM pg_constraint c LEFT JOIN pg_class rr ON rr.oid=c.confrelid
LEFT JOIN pg_namespace rn ON rn.oid=rr.relnamespace
WHERE c.conrelid=%s AND c.contype IN ('p','u','f') ORDER BY c.conname
"""
def main():
    target.parent.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix='.sqlite.tmp')
    os.close(fd)
    try:
        with psycopg.connect(host=str(root/'.local-runtime/etf-reporting'), dbname='postgres',
                             user='saix_owner', options='-c default_transaction_read_only=on') as pg, closing(sqlite3.connect(tmp)) as db:
            pg.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            pg.execute("SET LOCAL TIME ZONE 'UTC'")
            relations = pg.execute("""
              SELECT c.oid,n.nspname,c.relname,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE c.relkind IN ('r','p','v','m','f') AND n.nspname NOT LIKE 'pg\\_%'
                  AND n.nspname <> 'information_schema' ORDER BY n.nspname,c.relname""").fetchall()
            db.execute('BEGIN')
            totals = Counter()
            for oid,schema,relation,kind in relations:
                columns = pg.execute("""SELECT attname,atttypid::regtype::text,attnotnull FROM pg_attribute
                                       WHERE attrelid=%s AND attnum>0 AND NOT attisdropped ORDER BY attnum""",(oid,)).fetchall()
                defs, expressions = [], []
                for col, typ, required in columns:
                    integer = typ in ('integer','bigint','smallint')
                    if not integer and typ not in ('text','date','timestamp with time zone','numeric','jsonb','boolean','double precision','time without time zone','interval','timestamp without time zone','character varying','bigint[]'):
                        raise ValueError(f'Unhandled type {typ} in {schema}.{relation}.{col}')
                    defs.append(quote(col) + (' INTEGER' if integer else ' TEXT') + (' NOT NULL' if required else ''))
                    expr = sql.Identifier(col)
                    expressions.append(expr if integer else sql.SQL('{}::text').format(expr))
                for ct, keys, ref_schema, ref_table, ref_keys in pg.execute(constraint_query,(oid,)):
                    if ct=='f':
                        defs.append('FOREIGN KEY '+name_list(keys)+' REFERENCES '+quote(local_name(ref_schema,ref_table))+name_list(ref_keys))
                    else:
                        defs.append(('PRIMARY KEY ' if ct=='p' else 'UNIQUE ')+name_list(keys))
                table = quote(local_name(schema, relation))
                db.execute('CREATE TABLE '+table+' ('+', '.join(defs)+')')
                query = sql.SQL('SELECT {} FROM {}.{}').format(sql.SQL(', ').join(expressions), sql.Identifier(schema), sql.Identifier(relation))
                rows = pg.execute(query).fetchall()
                db.executemany('INSERT INTO '+table+' VALUES ('+', '.join('?' for _ in columns)+')', rows)
                if Counter(rows) != Counter(db.execute('SELECT * FROM '+table)):
                    raise ValueError('Row verification failed for '+table)
                totals['views' if kind in ('v','m') else 'tables'] += 1
                totals['rows'] += len(rows)
            if db.execute('PRAGMA foreign_key_check').fetchall() or db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                raise ValueError('SQLite integrity check failed')
            db.commit()
        os.chmod(tmp,0o444)
        os.replace(tmp,target)
        print(target, totals, target.stat().st_size)
    finally:
        Path(tmp).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
