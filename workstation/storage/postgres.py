"""Prepare the private local PostgreSQL instance and reporting role."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import psycopg


ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / ".local-runtime" / "etf-reporting"
PGDATA = PRIVATE / "cluster"
LOCAL_BIN = ROOT / ".local-runtime" / "postgres-18" / "bin"
BIN = Path(os.environ.get("PMS_TEST_PG_BIN") or
           (LOCAL_BIN if (LOCAL_BIN / "pg_ctl").is_file() else
            Path(shutil.which("pg_ctl") or "/private/tmp/pms-postgres-runtime/bin/pg_ctl").parent))


def prepare():
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if PRIVATE.stat().st_mode & 0o077:
        raise PermissionError("The PostgreSQL socket directory must be private to this user.")
    if not (PGDATA / "PG_VERSION").exists():
        with tempfile.TemporaryDirectory(dir=PRIVATE) as staging:
            fresh = Path(staging) / "data"
            subprocess.run([BIN / "initdb", "-D", fresh, "-U", "saix_owner",
                            "--auth-local=trust", "--auth-host=reject", "--no-locale", "-E", "UTF8"], check=True)
            fresh.rename(PGDATA)
    common = dict(host=str(PRIVATE), dbname="postgres", connect_timeout="3")
    # A socket connection is authoritative even when process inspection is restricted.
    try:
        with psycopg.connect(**common, user="saix_owner"):
            running = True
    except psycopg.OperationalError:
        running = False
    status = None if running else subprocess.run([BIN / "pg_ctl", "-D", PGDATA, "status"], stdout=subprocess.DEVNULL)
    if status and status.returncode == 3:
        subprocess.run([BIN / "pg_ctl", "-D", PGDATA, "-l", PRIVATE / "postgres.log",
                        "-o", f"-c listen_addresses='' -c unix_socket_directories='{PRIVATE}'",
                        "-w", "start"], check=True)
    elif status:
        status.check_returncode()
    with psycopg.connect(**common, user="saix_owner") as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='saix_reader'").fetchone():
            db.execute("CREATE ROLE saix_reader LOGIN")
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("ALTER ROLE saix_reader SET default_transaction_read_only=on")
    return common
