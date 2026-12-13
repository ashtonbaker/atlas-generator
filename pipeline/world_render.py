"""Resumable global orchestration and coverage reporting."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib, json, shutil, time, traceback
from pathlib import Path
from PIL import Image, ImageDraw
import pandas as pd
from atlas_pipeline import atomic_write, preprocess, render_cached, sha
from country_registry import discover
from adaptive_terrain import COVER, COVER_URL, acquire, validate_raster
ROOT=Path(__file__).resolve().parents[1]

def dump(path,obj): atomic_write(path,lambda p:p.write_text(json.dumps(obj,indent=2,ensure_ascii=False)))
def digest(obj): return hashlib.sha256(json.dumps(obj,sort_keys=True).encode()).hexdigest()
def input_fingerprint(root,adaptive=False):
    paths=sorted(p for p in (root/'ne_data').glob('*') if p.is_file())+[root/'ghsl_urban_centres_2025.csv']
    for folder in ('hydrolakes','hydrorivers'):
        paths+=sorted(p for p in (root/'hydro_data'/folder).rglob('*') if p.is_file() and not p.name.endswith('.lock'))
    if adaptive: paths += [p for p in (root/'COP90_50tiles.zip',root/COVER) if p.is_file()]
    return [(str(p.relative_to(root)),p.stat().st_size,p.stat().st_mtime_ns) for p in paths]
def valid_receipt(path,key,files):
    try:
        r=json.loads(path.read_text()); return r['key']==key and r['files']=={p.name:sha(p) for p in files}
    except (OSError,ValueError,KeyError): return False

def run_country(job):
    row,a,style,source_key,render_key=job; code=row['code']; cache=a.cache_dir/code; out=a.out/code
    result=dict(country=code,iso=row['iso'],name=row['name'],status='error'); start=time.monotonic()
    try:
        cache.mkdir(parents=True,exist_ok=True); out.mkdir(parents=True,exist_ok=True)
        persistent=a.editorial_dir/f'{code}.json'; active=cache/'editorial.json'
        if active.exists() and not persistent.exists():
            atomic_write(persistent,lambda p:shutil.copyfile(active,p))
        edit_hash=sha(persistent) if persistent.exists() else None
        key=digest([source_key,row,a.width,a.terrain_oversampling,a.offline,a.natural_earth_terrain]); final_key=digest([key,render_key,style,edit_hash])
        receipt=out/'complete.json'; files=[out/f'{code}_dense_front.png',out/f'{code}_dense_back.png',out/f'{code}_cities.csv',out/'placement.json']
        if not a.rebuild and valid_receipt(receipt,final_key,files):
            previous=json.loads(receipt.read_text())['result']
            if not previous.get('terrain',{}).get('retry'): return dict(previous,status='skipped')
        receipt.unlink(missing_ok=True)
        checkpoint=cache/'preprocess-complete.json'; cache_files=[cache/p for p in ('manifest.json','vectors.json.gz','terrain.npz','selection.json','feature_candidates.json')]
        retry_terrain=False
        try: retry_terrain=json.loads((cache/'manifest.json').read_text()).get('terrain',{}).get('retry',False)
        except (OSError,ValueError): pass
        if a.rebuild or retry_terrain or not valid_receipt(checkpoint,key,cache_files):
            checkpoint.unlink(missing_ok=True)
            for p in (cache/'manifest.json',cache/'selection.json',active): p.unlink(missing_ok=True)
            root=a.input_root
            preprocess(root/'ne_data',code,row['name'],cache,max_cities=row['cities'],width=a.width,ghsl=root/'ghsl_urban_centres_2025.csv',unloc=row['unloc'],hydrolakes=root/'hydro_data/hydrolakes/HydroLAKES_polys_v10.gdb',hydrorivers=root/'hydro_data/hydrorivers/HydroRIVERS_v10.gdb',terrain_root=None if a.natural_earth_terrain else root,terrain_oversampling=a.terrain_oversampling,terrain_offline=a.offline)
            dump(checkpoint,dict(key=key,files={p.name:sha(p) for p in cache_files}))
        active.unlink(missing_ok=True)
        if persistent.exists(): shutil.copyfile(persistent,active)
        editorial_error=None
        try: stats=render_cached(cache,out,dense_rank=row.get('dense_rank',6),style=style)
        except Exception as exc:
            if not active.exists(): raise
            editorial_error=str(exc); active.unlink()
            try: stats=render_cached(cache,out,dense_rank=row.get('dense_rank',6),style=style)
            finally: shutil.copyfile(persistent,active)
        meta=json.loads((cache/'manifest.json').read_text()); placement=json.loads((out/'placement.json').read_text()); cities=pd.read_csv(out/f'{code}_cities.csv')
        result.update(stats,status='ok',population_source=meta.get('population_source'),framing=meta.get('framing'),terrain=meta.get('terrain',{}),missing_capital=not bool(cities.capital.any()),missing_largest=not bool(cities.largest.any()),unplaced_requested=placement.get('unplaced_requested',[]),unplaced_neighbors=placement.get('unplaced_neighbors',[]),city_collisions=placement.get('city_collisions',[]),editorial_error=editorial_error,seconds=round(time.monotonic()-start,2))
        dump(receipt,dict(key=final_key,files={p.name:sha(p) for p in files},result=result))
    except Exception as exc: result.update(error=str(exc),traceback=traceback.format_exc(),seconds=round(time.monotonic()-start,2))
    return result

def contact_sheets(rows,out,reports,prefix):
    for page,start in enumerate(range(0,len(rows),40),1):
        group=rows[start:start+40]; sheet=Image.new('RGB',(1200,((len(group)+4)//5)*200),'white'); draw=ImageDraw.Draw(sheet)
        for i,row in enumerate(group):
            x=i%5*240; y=i//5*200; code=row['country']; draw.text((x+8,y+5),f"{code} {row['status']}",fill='black'); p=out/code/f'{code}_dense_back.png'
            if row['status']!='error' and p.exists():
                with Image.open(p) as im:
                    im.thumbnail((230,175)); sheet.paste(im.convert('RGB'),(x+(240-im.width)//2,y+20))
            else: draw.text((x+8,y+40),'No successful map',fill='black')
        sheet.save(reports/f'{prefix}-{page:02}.jpg',quality=85)

def run_world(a):
    rows=discover(a.input_root,a.extra)
    if a.only:
        requested=set(a.only); known={v for r in rows for v in (r['code'],r['iso'])}
        if requested-known: raise SystemExit(f'Unknown country codes: {sorted(requested-known)}')
        rows=[r for r in rows if requested.intersection((r['code'],r['iso']))]
    if a.list: print(json.dumps(rows,indent=2,ensure_ascii=False)); return 0
    a.reports.mkdir(parents=True,exist_ok=True); suffix='-subset' if a.only else ''; dump(a.reports/f'registry{suffix}.json',rows)
    report=a.reports/f'coverage{suffix}.json'; results={}
    # --failed is equivalent to normal incremental rendering: valid receipts skip; stale/missing retry.
    style=json.loads(a.style.read_text())
    if a.terrain_oversampling is None: a.terrain_oversampling=float(style.pop('terrain_oversampling',2.5))
    else: style.pop('terrain_oversampling',None)
    if not 1<=a.terrain_oversampling<=4: raise ValueError('terrain oversampling must be 1–4')
    if not a.natural_earth_terrain and not a.offline:
        try: acquire(COVER_URL,a.input_root/COVER,validate=validate_raster)
        except (OSError,ValueError,RuntimeError) as exc: print(f'WARNING: land cover acquisition failed: {exc}',flush=True)
    source_key=digest([input_fingerprint(a.input_root,not a.natural_earth_terrain),*[sha(ROOT/'pipeline'/p) for p in ('atlas_pipeline.py','atlas_terrain.py','adaptive_terrain.py','data_paths.py','country_registry.py')]])
    render_key=digest([sha(ROOT/'pipeline'/p) for p in ('atlas_pipeline.py','editorial.py','world_render.py')]); jobs=[(r,a,style,source_key,render_key) for r in rows]; start=time.monotonic()
    def save():
        values=sorted(results.values(),key=lambda r:r['country']); dump(report,dict(target=len(rows),completed=len(values),success=sum(r['status'] in ('ok','skipped') for r in values),failed=sum(r['status']=='error' for r in values),pending=len(rows)-len(values),terrain_counts={status:sum(r.get('terrain',{}).get('status')==status for r in values) for status in ('adaptive','fallback','natural_earth')},seconds=round(time.monotonic()-start,2),results=values))
    def record(result):
        results[result['country']]=result; save(); print(f"[{len(results)}/{len(rows)}] {result['country']}: {result['status']} {result.get('error','')}",flush=True)
    save()
    if a.workers==1:
        for job in jobs: record(run_country(job))
    else:
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            futures={pool.submit(run_country,job):job[0] for job in jobs}
            for future in as_completed(futures):
                row=futures[future]
                try: result=future.result()
                except Exception as exc: result=dict(country=row['code'],iso=row['iso'],name=row['name'],status='error',error=str(exc))
                record(result)
    contact_sheets(sorted(results.values(),key=lambda r:r['country']),a.out,a.reports,'contact'+suffix); save()
    return int(any(r['status']=='error' for r in results.values()))
