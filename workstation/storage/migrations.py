"""Apply a workshop SQL definition once per content revision inside its caller's transaction."""
from hashlib import sha256


def apply_sql(db, path):
    db.execute("SELECT pg_advisory_xact_lock(38041,1)")
    db.execute("""CREATE TABLE IF NOT EXISTS public.workshop_schema_version (
        script text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
    )""")
    source = path.read_bytes()
    checksum = sha256(source).hexdigest()
    current = db.execute("SELECT checksum FROM public.workshop_schema_version WHERE script=%s",
                         (path.name,)).fetchone()
    if current == (checksum,):
        return
    db.execute(source.decode())
    db.execute("""INSERT INTO public.workshop_schema_version(script,checksum) VALUES (%s,%s)
        ON CONFLICT (script) DO UPDATE SET checksum=excluded.checksum,applied_at=now()""",
        (path.name,checksum))
