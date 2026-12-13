#!/usr/bin/env python3
"""Unified entry point: uv run atlas.py render."""
import argparse, os, sys, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
sys.path.insert(0,str(ROOT/'pipeline'))
def main():
    if len(sys.argv)>1 and sys.argv[1]=='setup':
        return subprocess.call([sys.executable,str(ROOT/'scripts/prepare_data.py'),*sys.argv[2:]])
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('setup',help='Prepare or download source data')
    r=sub.add_parser('render',help='Render the world or selected countries')
    for flag,dest in [('input-root','data'),('cache-dir','cache'),('out','maps'),('reports','reports'),('editorial-dir','editorial'),('style','config/style.json')]:
        r.add_argument('--'+flag,type=Path,default=ROOT/dest)
    r.add_argument('--only',nargs='+'); r.add_argument('--extra',nargs='+',default=[])
    r.add_argument('--workers',type=int,default=2); r.add_argument('--width',type=int,default=1600)
    r.add_argument('--terrain-oversampling',type=float,default=None,help='DEM samples per output pixel (default: style or 2.5)')
    r.add_argument('--offline',action='store_true',help='Never download terrain; use cached tiles or Natural Earth fallback')
    r.add_argument('--natural-earth-terrain',action='store_true',help='Use the original coarse Natural Earth relief for fast baseline renders')
    for f in ['rebuild','failed','list']: r.add_argument('--'+f,action='store_true')
    r.add_argument('--swiss-terrain',action='store_true',help=argparse.SUPPRESS)
    e=sub.add_parser('export',help='Package completed maps into an Anki deck')
    e.add_argument('--format',choices=['anki'],default='anki')
    e.add_argument('--maps',type=Path,default=ROOT/'maps')
    e.add_argument('--registry',type=Path,default=ROOT/'reports/registry.json')
    e.add_argument('--output','--out',type=Path,default=ROOT/'exports/world-atlas.apkg')
    e.add_argument('--only',nargs='+')
    e.add_argument('--allow-partial',action='store_true',help='Export valid countries even if others are missing or invalid')
    e.add_argument('--jpeg-quality',type=int,help='Optional smaller JPEG media (1–100); default original lossless PNG')
    a=p.parse_args()
    if a.command=='export':
        from anki_export import run_export
        return run_export(a)
    if a.terrain_oversampling is not None and not 1<=a.terrain_oversampling<=4: p.error('terrain oversampling must be 1–4')
    if a.workers<1 or not 160<=a.width<=3200: p.error('positive workers and width 160–3200 required')
    from world_render import run_world
    return run_world(a)
if __name__=='__main__': raise SystemExit(main())
