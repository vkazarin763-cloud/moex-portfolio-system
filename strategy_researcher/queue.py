"""Validate new AI-authored JSON batches, reject reused rule fingerprints."""
import argparse,json,re
from pathlib import Path
from .registry import register

ROOT=Path(__file__).parent
STAMP='2000-01-01T00:00:00Z'  # schema-only validation, never registration evidence

def verify(root=ROOT):
    root=Path(root); pointer=json.loads((root/'queue.json').read_text())
    name=pointer.get('active')
    if not isinstance(name,str) or not re.fullmatch(r'batch_[0-9]{8}\.json',name):raise ValueError('invalid active batch')
    paths=sorted(root.glob('batch_*.json'))
    if len(paths)>100 or root/name not in paths:raise ValueError('missing or oversized batch queue')
    seen=set()
    for path in [root/'seeds.json',*paths]:
        if path.stat().st_size>32768:raise ValueError('batch too large')
        data=json.loads(path.read_text()); regs=register(data,STAMP,seen)
        if not regs or len(regs)!=len(data):raise ValueError('duplicate or empty hypothesis batch: '+path.name)
        seen.update(r['id'] for r in regs)
    return root/name

if __name__=='__main__':print(verify())
