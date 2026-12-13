#!/usr/bin/env python3
"""Filtered Overture water extract, compatible with atlas v9. Run with uv."""
import argparse, collections, gzip, json, math, re, time
from pathlib import Path

RELEASE = '2026-11-18.0'

def remote_rows(a, types):
    import duckdb
    con = duckdb.connect()
    try:
        for ext in ('httpfs','spatial'):
            con.execute('INSTALL '+ext)
            con.execute('LOAD '+ext)
        con.execute("SET s3_region='us-west-2'")
        con.execute("SET memory_limit='2GB'")
        con.execute('SET threads=4')
        path=f's3://overturemaps-us-west-2/release/{a.release}/theme=base/type=water/*.parquet'
        marks=','.join('?' for _ in types)
        sql=f'''SELECT id, subtype, class, to_json(names), to_json(sources), version, ST_AsGeoJSON(geometry)
            FROM read_parquet(?)
            WHERE names.primary IS NOT NULL AND trim(names.primary) <> ''
            AND (subtype IN ({marks}) OR (subtype='physical' AND class IN ('sea','strait','bay','ocean')))
            AND bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?
            AND geometry IS NOT NULL'''
        w,s,e,n=a.bbox
        cur=con.execute(sql,[path,*types,e,w,n,s])
        while batch:=cur.fetchmany(4096):
            for fid,sub,cls,names,sources,ver,geom in batch:
                if geom:
                    yield dict(type='Feature',id=fid,geometry=json.loads(geom),properties=dict(names=json.loads(names),subtype=sub,**{'class':cls},sources=json.loads(sources) if sources else None,version=ver))
    finally:
        con.close()

def local_rows(path, types):
    with gzip.open(path,'rt',encoding='utf8') as f:
        header=next(f)
        if 'FeatureCollection' not in header or 'features' not in header: raise ValueError('Expected line-oriented FeatureCollection')
        for line in f:
            line=line.strip().rstrip(',')
            if line in ('',']} ',']}',']','}'): continue
            if line.endswith(']}'): line=line[:-2]
            d=json.loads(line); p=d.get('properties') or {}; sub=p.get('subtype')
            if not ((p.get('names') or {}).get('primary') or '').strip(): continue
            if sub not in types and not (sub=='physical' and p.get('class') in ('sea','strait','bay','ocean')): continue
            if not d.get('geometry'): continue
            d['properties']={k:p.get(k) for k in ('names','subtype','class','sources','version')}
            yield d

def write(rows, dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_name(dest.name+'.partial'); counts=collections.Counter()
    try:
        with gzip.open(tmp,'wt',encoding='utf8',compresslevel=5) as f:
            f.write('{"type":"FeatureCollection","features":[\n')
            first=True
            for d in rows:
                if not first: f.write(',\n')
                f.write(json.dumps(d,ensure_ascii=False,separators=(',',':')))
                counts[d['properties']['subtype']]+=1; first=False
            f.write('\n]}\n')
        if not counts: raise RuntimeError('No features returned; check source and bounds.')
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bbox',nargs=4,type=float,metavar=('W','S','E','N'),default=[5.5,45.5,11,48.5])
    p.add_argument('--release',default=RELEASE)
    p.add_argument('--out',type=Path,default=Path('swiss-water-filtered.geojson.gz'))
    p.add_argument('--include-streams',action='store_true')
    p.add_argument('--local-input',type=Path,help='Filter existing Overture CLI GeoJSON.gz; does not recrop')
    a=p.parse_args(); w,s,e,n=a.bbox
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}\.\d+',a.release): p.error('Invalid release')
    if not all(map(math.isfinite,a.bbox)) or not (-180<=w<e<=180 and -90<=s<n<=90): p.error('Invalid bbox; split antimeridian-crossing regions')
    if a.local_input and a.local_input.resolve()==a.out.resolve(): p.error('Input and output must differ')
    types=('river','lake','reservoir','canal')+(('stream',) if a.include_streams else ())
    t=time.perf_counter()
    counts=write(local_rows(a.local_input,types) if a.local_input else remote_rows(a,types),a.out)
    meta=dict(release=None if a.local_input else a.release,bbox=None if a.local_input else a.bbox,local_input=str(a.local_input) if a.local_input else None,feature_counts=counts,bytes=a.out.stat().st_size,seconds=round(time.perf_counter()-t,2),source='Overture Maps base/water; per-feature source attribution retained')
    a.out.with_name(a.out.name+'.manifest.json').write_text(json.dumps(meta,indent=2)+'\n')
    print(json.dumps(meta,indent=2))

if __name__=='__main__': main()
