"""Reproducible measured full-page OCR cache experiment on an exact public original."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from .ocr_cashflow_review import read_page, read_tsv, MODEL_SHA
from .ocr_page_cache import summarize
from .statements import unpack_pdf

RAW='24317f6344bb552476dd953659dbaa036015d9345000046e777b8dbe6b84b0c7'
PDF='07f12030a9e11e535f04faed520fd024e49c867b03943f2ae53e71b6857b037f'

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--raw',type=Path,required=True);p.add_argument('--data',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    raw=a.raw.read_bytes()
    if sha256(raw).hexdigest()!=RAW:raise ValueError('raw revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=PDF or sha256((a.data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('input revision')
    with TemporaryDirectory() as d:
        root=Path(d);source=root/'report.pdf';source.write_bytes(pdf)
        os.environ['PORTFOLIO_OCR_CACHE']=str(root/'cache')
        os.environ['PORTFOLIO_OCR_CACHE_LOG']=str(root/'metrics')
        runs=[]
        for phase in ('cold','warm'):
            work=root/phase;work.mkdir()
            start=perf_counter();rows=[]
            for page in (5,6):
                for dpi in (200,300):
                    tsv=read_page(source,a.data,work,page,dpi)
                    w,h,words=read_tsv(tsv)
                    rows.append(dict(page=page,dpi=dpi,sha256=sha256(tsv.encode()).hexdigest(),width=w,height=h,words=len(words)))
            runs.append(dict(phase=phase,wall_seconds=round(perf_counter()-start,6),rows=rows,rendered_images=len(list(work.glob('*.pgm')))))
        metrics=summarize(root/'metrics')
        if runs[0]['rows']!=runs[1]['rows'] or runs[0]['rendered_images']!=4 or runs[1]['rendered_images']!=0 or metrics['computed']!=4 or metrics['hit']!=4 or metrics['write_failures']:
            raise ValueError('cold/warm parity or cache counts')
        r=dict(research_only=True,trading_enabled=False,source_id='1951170',pdf_sha256=PDF,model_sha256=MODEL_SHA,runs=runs,metrics=metrics,
               caveat='Four exact full-page OCR reads, repeated once; neither full workflow nor crop/discovery benchmark.')
        a.output.write_text(json.dumps(r,indent=2)+'\n');print('OCR COLD/WARM',json.dumps(r))
if __name__=='__main__':main()
