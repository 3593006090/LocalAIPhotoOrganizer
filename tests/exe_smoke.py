"""Opt-in smoke test for the built Windows artifact. No network installation or real photos."""
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXE = "LPO-2.6.0-win-x64.exe"

PROBE = """
import os, runpy, sys, tkinter
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from organizer.web import jobs, surveys, sampling, project_manager
from organizer import __version__, subject_learning
from organizer.web import assisted
assert __version__ == '2.6.0'
from organizer.web.server import Server

home = Path.cwd()
assert sys.flags.no_site and sys.flags.isolated
assert all(Path(p).resolve().is_relative_to(home) for p in sys.path)
assert tkinter.Tcl().eval("info library")
assert not (home / 'weights').exists()
assert not (home / '.local-index').exists()
Image.new('RGB', (64,64), 'teal').save('../样本/test.png')
app = runpy.run_path("desktop.py")
launch = app['launch']
with patch('organizer.web.__main__.main') as serve, patch('subprocess.run') as run, \\
        patch.dict(launch.__globals__, prepare_vc=lambda: None):
    run.return_value.returncode = 1
    assert launch('') == 0
    serve.assert_called_once_with('')
    assert not (home / '.ai-ready').exists()
    try:
        jobs.ai_tasks(None, {})
    except ValueError as exc:
        assert 'EXE' in str(exc)
    else:
        raise AssertionError("Missing basic mode warning")
    run.return_value.returncode = 0
    assert launch('') == 0 and (home / '.ai-ready').exists()
    assert launch('') == 0
    assert run.call_count == 2
    assert '-I' in run.call_args.args[0]
with Server(home / '.local-index') as server:
    import threading, http.client
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection(server.host, timeout=5)
        conn.request('GET', '/')
        response = conn.getresponse()
        assert response.status == 200 and 'LPO' in response.read().decode()
        for name in ('lpo.svg', 'welcome.svg'):
            conn.request('GET', '/' + name)
            response = conn.getresponse()
            assert response.status == 200 and response.getheader('Content-Type').startswith('image/svg+xml')
            assert response.read().startswith(b'<svg')
        conn.close()
    finally:
        server.shutdown()
"""


def main():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="install-test-首版 ") as tmp:
        work = Path(tmp)
        exe = work / EXE
        shutil.copyfile(ROOT / "dist" / EXE, exe)
        home = work / "ShiGuang-v1"
        home.mkdir()
        # Never overlay an unrelated directory, even when it is empty.
        result = subprocess.run([exe, "--menu"], input=b"12\n", capture_output=True)
        assert result.returncode and not list(home.iterdir())
        home.rmdir()
        (work / "样本").mkdir()
        (work / "目标").mkdir()
        # Extract without opening the menu, which now initializes the index.
        result = subprocess.run([exe, "--check"], input=b"", capture_output=True)
        assert result.returncode != 0  # No AI dependencies in a fresh install.
        py = home / "runtime/python.exe"
        subprocess.run([py, "-X", "utf8", "-c", PROBE], cwd=home, check=True)
        subprocess.run([py, "-I", "-m", "pip", "check"], cwd=home, check=True)
        subprocess.run([py, "-X", "utf8", "-m", "organizer", "--root", str(work / "样本"),
                        "--target", str(work / "目标"), "--confirm"], cwd=home, check=True,
                       stdout=subprocess.PIPE)
        # A populated 2.1.0 installation needs a one-time UI refresh.
        (home / ".shiguang-2.6.0").unlink()
        (home / ".shiguang-2.1.0").touch()
        assert (home / "docs/图文教程.md").is_file()
        assert (home/"batch-pair.png").is_file()
        assert "保存整批" in (home/"src/organizer/web/static/characters.js").read_text(encoding="utf8")
        assert len(list((home / "docs/tutorial").glob("*.png"))) == 6
        mark = home / "src/organizer/web/static/lpo.svg"
        mark.unlink()
        ui = home / "src/organizer/web/static/organize.js"
        ui.write_text("old", encoding="utf8")
        (home / "weights").mkdir()
        sentinel = home / "weights/test.sentinel"
        sentinel.write_bytes(b"unchanged")
        subprocess.run([exe, "--menu"], input=b"14\nY\n12\n", stdout=subprocess.PIPE, check=True)
        assert "预览已确认结果" in ui.read_text(encoding="utf8")
        assert mark.read_bytes() == (ROOT / "src/organizer/web/static/lpo.svg").read_bytes()
        assert sentinel.read_bytes() == b"unchanged" and (home / ".ai-ready").exists()
        db = sqlite3.connect(home / ".local-index/index.sqlite3")
        try:
            assert db.execute("SELECT count(*) FROM images").fetchone() == (1,)
        finally:
            db.close()
        assert (work / "样本/test.png").is_file() and not list((work / "目标").iterdir())
        print("EXE smoke OK")


if __name__ == "__main__":
    main()
