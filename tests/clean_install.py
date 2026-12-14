"""Opt-in install rehearsal on Windows, isolated from the actual environment and index."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(dir=ROOT,prefix="install-test-") as tmp:
        home=Path(tmp)
        for name in ("install.bat","setup_local.py","start.bat","requirements.txt"):
            shutil.copyfile(ROOT/name,home/name)
        shutil.copytree(ROOT/"src",home/"src",ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT/"weights",home/"weights")
        subprocess.run(["cmd.exe","/d","/c","install.bat"],cwd=home,input=b"Y\r\n\r\n",check=True)
        subprocess.run(["cmd.exe","/d","/c","start.bat"],cwd=home,input=b"14\r\nY\r\n12\r\n",check=True)
        assert (home/".local-index"/"index.sqlite3").is_file()
        print("Clean install OK")


if __name__=="__main__":
    main()

