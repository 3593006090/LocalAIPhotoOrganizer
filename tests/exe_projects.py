"""Offline real EXE update from v2.1.0 and project reopen in a temporary installation."""
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from exe_upgrade_flow import ROOT, menu

PROBE = """
from pathlib import Path
from organizer import projects, storage, __version__
from organizer.web.server import Server
from organizer.web import surveys
home = Path.cwd()
assert __version__ == "2.6.0"
assert "originalPreset" in (home/"src/organizer/web/static/schemes.js").read_text(encoding="utf8")
assert "delete_marked" in (home/"src/organizer/web/static/organize.js").read_text(encoding="utf8")
assert "sampleGpuOnly" in (home/"src/organizer/web/static/sampling.js").read_text(encoding="utf8")
with Server(home=home) as server:
    manager = server.projects
    assert manager.current is None
    manager.open(manager.legacy, upgrade=True)
    assert manager.current.info["version"] == 7
    with storage.reader(manager.legacy) as db:
        assert db.execute("select name from tags").fetchone()[0] == "sample"
    folder = home.parent/"sample-project"
    projects.create(folder)
    manager.open(folder)
with Server(home=home) as server:
    assert server.projects.current.info["name"] == "sample-project"
"""


def main():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="tmp-upgrade-") as tmp:
        base = Path(tmp)
        home = base/"ShiGuang-v1"
        menu(base,"2.1.0")
        db = sqlite3.connect(home/".local-index/index.sqlite3")
        try:
            with db:
                assert db.execute("pragma user_version").fetchone() == (6,)
                db.execute("insert into tags(name) values('sample')")
        finally:
            db.close()
        menu(base,"2.2.0")
        menu(base,"2.3.0")
        menu(base,"2.4.0")
        menu(base,"2.4.1")
        menu(base,"2.5.0")
        menu(base,"2.6.0")
        subprocess.run([home/"runtime/python.exe","-I","-X","utf8","-c",PROBE],
                       cwd=home,check=True,timeout=120)
        print("EXE upgrade v6 to v7 and project restart OK")


if __name__ == "__main__":
    main()
