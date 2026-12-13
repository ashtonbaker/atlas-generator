#!/usr/bin/env python3
"""Batch-build country assets and/or render cached cards. Each job has a private cache."""
import os
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
import argparse, json, time, traceback
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
from atlas_pipeline import preprocess, render_cached

def run(job):
    row, args, style = job
    code=row['code']; root=args.input_root; cache=args.cache_dir/code; out=args.out/code
    result={'country':code,'name':row['name'],'preprocess_s':None,'status':'ok'}
    t=time.perf_counter()
    try:
        if args.stage in ('all','preprocess'):
            if args.rebuild or not (cache/'manifest.json').exists():
                if row.get('custom_terrain'):
                    dem=root/'COP90_50tiles.zip'; cover=root/'ESA-CCI-LULC-300m-P1Y-2022-v2.1.1.tif'
                else: dem=cover=None
                preprocess(root/'ne_data',code,row['name'],cache,max_cities=row['cities'],width=args.width,ghsl=root/'ghsl_urban_centres_2025.csv',unloc=row['unloc'],hydrolakes=root/'hydro_data/hydrolakes/HydroLAKES_polys_v10.gdb',hydrorivers=root/'hydro_data/hydrorivers/HydroRIVERS_v10.gdb',dem_zip=dem,landcover=cover)
                result['preprocess_s']=round(time.perf_counter()-t,3)
            else:
                meta=json.loads((cache/'manifest.json').read_text())
                if meta['width']!=args.width or meta['max_cities']!=row['cities'] or meta['unloc']!=row['unloc'] or meta['custom_terrain']!=bool(row.get('custom_terrain')):
                    raise ValueError('Cached settings differ. Use --rebuild.')
        if args.stage in ('all','render'):
            result.update(render_cached(cache,out,dense_rank=row.get('dense_rank',6),style=style))
    except Exception as e:
        result.update(status='error',error=str(e)); traceback.print_exc()
    result['job_wall_s']=round(time.perf_counter()-t,3)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input-root',type=Path,default=Path('.')); p.add_argument('--cache-dir',type=Path,required=True); p.add_argument('--out',type=Path,required=True)
    p.add_argument('--config',type=Path,default=Path(__file__).resolve().parents[1] / 'config' / 'countries.json'); p.add_argument('--only',nargs='+'); p.add_argument('--stage',choices=['all','preprocess','render'],default='all'); p.add_argument('--workers',type=int,default=1); p.add_argument('--width',type=int,default=1600); p.add_argument('--rebuild',action='store_true'); p.add_argument('--style',type=Path)
    a=p.parse_args(); a.out.mkdir(parents=True,exist_ok=True); a.cache_dir.mkdir(parents=True,exist_ok=True)
    rows=json.loads(a.config.read_text()); rows=[r for r in rows if not a.only or r['code'] in a.only]; style=json.loads(a.style.read_text()) if a.style else None
    if not rows: p.error('No countries selected')
    start=time.perf_counter(); results=[]
    if a.workers==1:
        for r in rows: results.append(run((r,a,style)))
    else:
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            for future in as_completed([pool.submit(run,(r,a,style)) for r in rows]): results.append(future.result())
    summary={'wall_s':round(time.perf_counter()-start,3),'workers':a.workers,'stage':a.stage,'results':sorted(results,key=lambda r:r['country'])}
    dest=a.out/('benchmark_'+a.stage+'.json'); dest.write_text(json.dumps(summary,indent=2)); print(json.dumps(summary),flush=True)
    if any(r['status']!='ok' for r in results): raise SystemExit(1)
if __name__=='__main__': main()
