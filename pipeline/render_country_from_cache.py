#!/usr/bin/env python3
"""Render the question and answer from cached country assets; no source GIS reads."""
import argparse,json
from pathlib import Path
from atlas_pipeline import render_cached

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,required=True,help='Country cache directory')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--sparse-rank',type=int,default=3); p.add_argument('--dense-rank',type=int,default=6)
    p.add_argument('--style',type=Path,help='JSON dictionary of style overrides')
    p.add_argument('--no-physical-labels',action='store_true')
    p.add_argument('--plan-only',action='store_true')
    a=p.parse_args()
    render_cached(a.cache,a.out,sparse_rank=a.sparse_rank,dense_rank=a.dense_rank,physical_labels=not a.no_physical_labels,style=json.loads(a.style.read_text()) if a.style else None,plan_only=a.plan_only)
if __name__=='__main__': main()
