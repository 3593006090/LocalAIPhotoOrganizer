"""Check process-local scratch paths using only project-local temporary folders."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from organizer import runtime, storage
from organizer.web import review


class ScratchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "index"
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(tempfile, "tempdir", tmp.name))

    def test_paths_and_workers(self):
        root = runtime.configure(self.folder)
        self.assertEqual(root, self.folder / "runtime-cache")
        with tempfile.NamedTemporaryFile() as stream:
            self.assertEqual(Path(stream.name).parent, root / "temp")
        for key in ("TEMP", "TMP", "TMPDIR", "HF_HOME", "HF_HUB_CACHE", "TORCH_HOME",
                    "CUDA_CACHE_PATH", "TORCHINDUCTOR_CACHE_DIR", "TRITON_CACHE_DIR"):
            self.assertTrue(Path(os.environ[key]).is_relative_to(root))
        subprocess.run([sys.executable, "-I", "-c",
                        "import tempfile,sys,pathlib; assert pathlib.Path(tempfile.gettempdir()) == pathlib.Path(sys.argv[1])",
                        str(root / "temp")], check=True)

    def test_no_fallback(self):
        old = tempfile.tempdir
        self.folder.mkdir()
        (self.folder / "runtime-cache").touch()
        with self.assertRaises(OSError):
            runtime.configure(self.folder)
        self.assertEqual(tempfile.tempdir, old)

    def test_sqlite_temporary_tables(self):
        for connect in (storage.database, storage.reader):
            with connect(self.folder) as db:
                if connect is storage.database:
                    review.upgrade(db, self.folder)
                self.assertEqual(db.execute("PRAGMA temp_store").fetchone()[0], 2)
