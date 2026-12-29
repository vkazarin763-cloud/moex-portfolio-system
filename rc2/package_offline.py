"""Prepare a portable source-only directory from local CI checkouts, before replay."""
from pathlib import Path
import sys
import shutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from run import stage

if __name__=="__main__":
    inputs,destination=map(Path,sys.argv[1:])
    destination.mkdir(mode=0o700)
    for name in ("run.py","worker.py","manifest.json","README.md","test_release.py"):
        shutil.copyfile(HERE/name,destination/name)
    sources=destination/"sources"
    sources.mkdir()
    stage(inputs.absolute(),sources)
