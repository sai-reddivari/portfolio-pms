"""Build and verify one read-only Netlify upload. Run from the workstation root."""
from pathlib import Path
import json
import hashlib
import os
import subprocess
import tempfile
import zipfile
import psycopg
from .public_export import pack, build, PRIVATE

def release():
    base = Path(__file__).resolve().parents[2]
    os.chdir(base)
    out = base / "output"
    out.mkdir(exist_ok=True)
    source = out / "partial-fills.mp4"
    if not source.is_file():
        raise FileNotFoundError("Expected the approved output/partial-fills.mp4 clip")
    env = dict(os.environ)
    bundled = Path.home()/".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
    if bundled.is_dir():
        env.setdefault("NODE_PATH", str(bundled))
    with tempfile.TemporaryDirectory(prefix="saifi-package-",dir=out) as tmp:
        path=Path(tmp)
        with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_reader") as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            files=pack(db,path,source)
        build(files,path)
        archive=path/"SaiFi-Release.zip"
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or set(z.namelist())!=set(files):
                raise RuntimeError("Release contents differ from checked pages")
            z.extractall(path/"site")
        subprocess.run(["node",str(Path(__file__).with_name("release_check.js")), str(path)],env=env,check=True)
        report={"archive":archive.name, "sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),
                "assets":{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
        proof=path/"SaiFi-release-manifest.json"
        proof.write_text(json.dumps(report,indent=2))
        for f in [proof,archive]:
            f.replace(out/f.name)
        preview=out/("SaiFi Preview "+report["sha256"][:10])
        if not preview.exists():
            (path/"site").replace(preview)
        print("Ready for review",out/archive.name)
        print("Open locally",preview/"index.html")
if __name__=="__main__":
    release()
