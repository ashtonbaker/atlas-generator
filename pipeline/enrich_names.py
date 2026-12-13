#!/usr/bin/env python3
"""Match Overture names to cached HydroSHEDS features and extract GeoNames peaks."""
import argparse,gzip,json,zipfile,collections,math,time
from pathlib import Path
import numpy as np
import geopandas as gpd
from pyproj import Transformer
from shapely.geometry import shape,mapping,box,Point
from shapely.ops import transform,unary_union,linemerge
from shapely import STRtree,make_valid,prepare

from atlas_pipeline import load_assets
try: from orjson import loads
except ImportError: from json import loads

def main():
 p=argparse.ArgumentParser(description=__doc__)
 for k in ['cache','countries','water','out']:p.add_argument('--'+k,type=Path,required=True)
 p.add_argument('--geonames',type=Path)
 a=p.parse_args();t=time.perf_counter();m,tables,*_=load_assets(a.cache);crs=m['crs'];fwd=Transformer.from_crs(4326,crs,always_xy=True).transform;inv=Transformer.from_crs(crs,4326,always_xy=True).transform
 country=gpd.read_file(a.countries,where=f"ADM0_A3 = '{m['code']}'").to_crs(crs).geometry.iloc[0];target=make_valid(country).intersection(box(*m['bounds']));pad=target.buffer(500);scope=target.buffer(12000).intersection(box(*m['bounds']));bb=transform(inv,scope).bounds;prepare(scope);prepare(pad)
 rivers=tables['shown_hydro']; lakes=tables['hydro_lakes'];rg=np.asarray(rivers.geometry);lg=np.asarray(lakes.geometry);rt=STRtree(rg);lt=STRtree(lg);groups=collections.defaultdict(dict);ids=collections.defaultdict(set);lm=collections.defaultdict(list);stats=collections.Counter()
 with gzip.open(a.water,'rb') as f:
  header=next(f);assert b'FeatureCollection' in header and b'features' in header
  for line in f:
   line=line.strip().rstrip(b',')
   if line.endswith(b']}'):line=line[:-2]
   if line in (b']}',b']',b'}',b''):continue
   d=loads(line);stats['features']+=1;pr=d.get('properties') or {};ns=pr.get('names') or {};n=ns.get('primary');sub=pr.get('subtype');g0=d.get('geometry') or {};typ=g0.get('type')
   if not n:continue
   stats['named']+=1;stats['named_'+str(sub)]+=1
   if sub not in ('river','lake','reservoir') or typ not in ('LineString','MultiLineString','Polygon','MultiPolygon'):continue
   g=shape(g0)
   if g.is_empty:continue
   x,y,X,Y=g.bounds
   if X<bb[0] or x>bb[2] or Y<bb[1] or y>bb[3]:continue
   g=transform(fwd,g.simplify(.00015,preserve_topology=True))
   if not g.is_valid:g=make_valid(g)
   if not g.intersects(scope):continue
   if g.is_empty:continue
   if typ.endswith('LineString'):
    if sub not in ('river','canal','stream') or g.length<500:continue
    buf=g.buffer(500);hit=False
    for i in rt.query(buf,predicate='intersects'):
     r=rg[i];overlap=r.intersection(buf).length
     if overlap>=min(200,r.length*.5) and overlap/r.length>=.45:
      groups[n][int(i)]=max(groups[n].get(int(i),0),overlap);hit=True
    if hit:ids[n].add(d['id']);stats['matched_named_line_features']+=1
   elif g.area>=100000:
    for i in lt.query(g,predicate='intersects'):
     h=lg[i];inter=h.intersection(g).area;ov=inter/min(g.area,h.area) if min(g.area,h.area)>0 else 0
     if ov>=.65 and inter>=100000:lm[int(i)].append((n,inter,ov,d['id'],ns));stats['lake_match_pairs']+=1
 rs=[];ls=[]
 for n,hits in groups.items():
  ii=[i for i in hits if rg[i].intersects(pad)]
  if not ii:continue
  g=unary_union([rg[i] for i in ii]);g=linemerge(g) if g.geom_type=='MultiLineString' else g;parts=[g] if g.geom_type=='LineString' else [x for x in getattr(g,'geoms',[]) if x.geom_type=='LineString']
  if not parts or g.length<2000:continue
  best=max(parts,key=lambda q:q.length);dis=float(max(rivers.iloc[i].DIS_AV_CMS for i in ii));length=g.length/1000
  rs.append(dict(name=n,score=round(math.log1p(length)+.6*math.log1p(dis),3),matched_km=round(length,2),max_discharge_cms=round(dis,2),anchor_km=round(best.length/1000,2),geometry=mapping(transform(inv,best)),overture_ids=sorted(ids[n])))
 for i,ms in lm.items():
  g=lg[i]
  if g.intersection(pad).area<10000:continue
  n,inter,ov,oid,ns=max(ms,key=lambda x:x[1]);ls.append(dict(name=n,area_km2=round(g.area/1e6,3),overlap_fraction=round(ov,3),overlap_km2=round(inter/1e6,3),geometry=mapping(transform(inv,g)),overture_ids=sorted({x[3] for x in ms}),alternatives=sorted({x[0] for x in ms}),names=ns))
 rs.sort(key=lambda x:-x['score']);ls.sort(key=lambda x:-x['area_km2']);peaks=[];gs=collections.Counter()
 if a.geonames:
  with zipfile.ZipFile(a.geonames) as z:
   fname=next(n for n in z.namelist() if n.endswith('.txt') and not n.lower().startswith('readme'))
   for line in z.open(fname):
    r=line.decode('utf8').rstrip('\n').split('\t')
    if len(r)<19:continue
    gs[r[7]]+=1
    if r[7] not in ('PK','MT','VLC'):continue
    lon,lat=float(r[5]),float(r[4]);e=int(r[15]) if r[15] else int(r[16]) if r[16] else None
    if e is None or e<1500 or not pad.covers(Point(*fwd(lon,lat))):continue
    peaks.append(dict(id=r[0],name=r[1],kind=r[7],elevation_m=e,elevation_source='GeoNames elevation' if r[15] else 'GeoNames DEM',aliases=r[3].split(',') if r[3] else [],geometry={'type':'Point','coordinates':[lon,lat]}))
 peaks.sort(key=lambda x:-x['elevation_m']);a.out.mkdir(parents=True,exist_ok=True)
 result=dict(country=m['code'],statistics=dict(stats),geonames_feature_counts=dict(gs),rivers=rs,lakes=ls,peaks=peaks,notes=['500 m proximity/overlap is a heuristic, not verified identity; identical names can group distinct rivers.','Only existing scale-filtered hydrography matched.','Peak elevation is source value; prominence not calculated.','Water source: Overture Maps / OpenStreetMap ODbL-1.0. Peak source: GeoNames CC BY 4.0.'])
 (a.out/'names_candidates.json').write_text(json.dumps(result,ensure_ascii=False,separators=(',',':')))
 print('stats',dict(stats),'ranked rivers',len(rs),'lakes',len(ls),'peaks',len(peaks),'seconds',round(time.perf_counter()-t,1));print('RIVERS',[(x['name'],x['matched_km'],x['max_discharge_cms'],x['anchor_km']) for x in rs[:25]]);print('LAKES',[(x['name'],x['area_km2'],x['overlap_fraction']) for x in ls[:25]]);print('PEAKS',[(x['name'],x['elevation_m']) for x in peaks[:20]])
if __name__=='__main__':main()
