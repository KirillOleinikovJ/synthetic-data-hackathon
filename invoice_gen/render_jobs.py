"""Bounded ordered rendering. Random generation and archive writes stay in parent."""
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from itertools import islice
from time import perf_counter
import os

from .export_pdf import render_pdf


def render(job):
    invoice, layout = job
    start=perf_counter()
    pdf=render_pdf(invoice,reproducible=True,layout=layout)
    split=perf_counter()
    label=invoice.model_dump_json(indent=2).replace("\n",os.linesep).encode()
    return pdf,label,split-start,perf_counter()-split


def render_ordered(source,workers,cancel=None):
    if workers not in (1,2,3,4):
        raise ValueError("Bitte 1 bis 4 Prozesse wählen.")
    pool=None
    try:
        if workers>1:
            try:
                pool=ProcessPoolExecutor(max_workers=workers)
            except (OSError, RuntimeError):
                pool=None
        while batch:=list(islice(source,workers*8 if pool else 1)):
            if cancel and cancel():
                raise ValueError("Erstellung abgebrochen.")
            jobs=[(item[1],item[2]) for item in batch]
            if pool:
                try:
                    results=list(pool.map(render,jobs,chunksize=4))
                except (BrokenProcessPool,OSError):
                    pool.shutdown(cancel_futures=True)
                    pool=None
            if not pool:
                results=map(render,jobs)
            for item,result in zip(batch,results,strict=True):
                yield item,result,workers if pool else 1
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
