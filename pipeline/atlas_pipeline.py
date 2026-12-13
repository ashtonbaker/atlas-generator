"""Natural Earth atlas renderer. Input: extracted Natural Earth shapefiles and NE1_HR_LC_SR.tif.
Use the preprocess_country_assets.py and render_country_from_cache.py entry points.
"""
import argparse
import gzip, json, hashlib, time, os, tempfile, unicodedata, shutil
from PIL import Image
from shapely import from_wkb
from pyproj import Transformer
import pandas as pd
from atlas_terrain import terrain
from adaptive_terrain import adaptive_terrain
from editorial import apply_editorial
from pathlib import Path
import numpy as np
import geopandas as gpd
from data_paths import hydro_layer
import rasterio
from rasterio.features import rasterize, shapes
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from rasterio.windows import from_bounds as window_bounds
from pyproj import CRS
from shapely.geometry import box, Point, shape
from shapely.ops import unary_union, linemerge, polylabel
from shapely import make_valid
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.font_manager import FontProperties
from matplotlib.transforms import Bbox

STYLE=dict(ocean='#dce9e9', shelf='#cbdfe3', lake='#b7d4df', river='#789eaf', coast='#789da9', border='#5b5c4c', adjacent='#a6a397', road='#aa7852', secondary='#a68d70', capital='#8c3629', city='#303e3c', paper='#faf8f2', urban='#906d62', study_river_width=1.15, study_river_alpha=.95)


# A compact settlement hierarchy: shape and fill, not area alone.
CITY_CLASSES = (
    (5_000_000, 's', 6.0, False, '5M+'),
    (1_000_000, 'D', 5.3, False, '1–5M'),
    (100_000, 'o', 4.8, False, '100K–1M'),
    (0, 'o', 3.0, True, '<100K'),
)
CAPITAL_SIZE = 8.5
LARGEST_SIZE = 10.5


def city_class(population):
    return next(c for c in CITY_CLASSES if population >= c[0])


def study_land_region(feature_class, name):
    # Broad regional geography is secondary to recognizable physical features.
    name = str(name).strip().casefold()
    if name == 'mainland southeast asia':
        return False
    if feature_class == 'Plain':
        return name in {'great plains', 'indo-gangetic plain', 'north china plain',
                        'north european plain', 'pampas', 'serengeti', 'gran chaco',
                        'llanos', 'great hungarian plain', 'nullabor plain', 'nullarbor plain'}
    return feature_class in {'Range/mtn','Desert','Plateau','Basin','Delta',
                             'Island','Island group','Pen/cape'}


SCHEMA=2

def atomic_write(path, writer):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd, temp=tempfile.mkstemp(dir=path.parent,suffix='.tmp'); os.close(fd)
    try:
        writer(Path(temp)); os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def encode_table(df,cols):
    attrs=pd.DataFrame(df[cols]).to_json(orient='records',force_ascii=False)
    return {'attrs':json.loads(attrs) if cols else [{} for _ in range(len(df))],'wkb':[g.wkb_hex for g in df.geometry]}

def decode_table(obj,crs):
    df=pd.DataFrame(obj['attrs'])
    return gpd.GeoDataFrame(df,geometry=gpd.GeoSeries(from_wkb(obj['wkb']),crs=crs),crs=crs)

def write_assets(out,meta,tables,physical,ocean,rgb,lm,tm,lake_mask,depth):
    payload={'schema':SCHEMA,'meta':meta,'tables':{k:encode_table(*v) for k,v in tables.items()},'physical':[[float(p),float(r),n,g.wkb_hex,k] for p,r,n,g,k in physical],'ocean':ocean.wkb_hex}
    def vector_writer(p):
        with gzip.open(p,'wt',encoding='utf8',compresslevel=3) as f: json.dump(payload,f,ensure_ascii=False,separators=(',',':'))
    def raster_writer(p):
        with p.open('wb') as f: np.savez_compressed(f,rgb=np.round(np.clip(rgb,0,1)*255).astype(np.uint8),land=lm,target=tm,lakes=lake_mask,depth=depth)
    atomic_write(out/'vectors.json.gz',vector_writer)
    atomic_write(out/'terrain.npz',raster_writer)
    # Manifest last: a complete cache is never mistaken for a partially generated one.
    meta=dict(meta,schema=SCHEMA,vector_sha256=sha(out/'vectors.json.gz'),raster_sha256=sha(out/'terrain.npz'))
    atomic_write(out/'manifest.json',lambda p:p.write_text(json.dumps(meta,indent=2)))

def sha(path):
    with Path(path).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def load_assets(path):
    path=Path(path); meta=json.loads((path/'manifest.json').read_text())
    if meta['schema']!=SCHEMA: raise ValueError('Unsupported cache version')
    for fname,key in [('vectors.json.gz','vector_sha256'),('terrain.npz','raster_sha256')]:
        if sha(path/fname)!=meta[key]: raise ValueError('Cache checksum mismatch: '+fname)
    with gzip.open(path/'vectors.json.gz','rt',encoding='utf8') as f: v=json.load(f)
    crs=meta['crs']; tables={k:decode_table(o,crs) for k,o in v['tables'].items()}
    # Empty tables still need their declared columns for filters.
    for key,cols in {'urban':['area_sqkm'],'roads':['scalerank'],'shown_hydro':['DIS_AV_CMS','ORD_STRA'],'cities':['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE'],'neighbors':['NAME_EN'],'city_candidates':['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE','feature_id','auto_selected']}.items():
        for col in cols:
            if col not in tables[key]: tables[key][col]=pd.Series(dtype='object' if col in ['display','NAME_EN'] else 'float64')
    physical=[(p,r,n,from_wkb(g),k) for p,r,n,g,k in v['physical']]
    with np.load(path/'terrain.npz',allow_pickle=False) as z: rasters={k:z[k] for k in z.files}
    return meta,tables,physical,from_wkb(v['ocean']),rasters

def preprocess(data, code, name, out, max_cities=15, width=1600, dem_zip=None, landcover=None, ghsl=None, unloc=None, hydrolakes=None, hydrorivers=None, terrain_root=None, terrain_oversampling=2.5, terrain_offline=False):
    out.mkdir(parents=True, exist_ok=True)
    def read(n,bbox=None): return gpd.read_file(data/f'ne_10m_{n}.shp',bbox=bbox)
    start=time.perf_counter()
    def tick(label): print(code,label,round(time.perf_counter()-start,2),flush=True)
    countries=read('admin_0_countries'); target=countries[countries.ADM0_A3==code]
    if target.empty: raise ValueError(code)
    geom=make_valid(target.geometry.iloc[0])
    # Frame around principal landmass(es), retaining nearby islands. Remote islands remain in source geometry.
    parts=list(geom.geoms) if geom.geom_type=='MultiPolygon' else [geom]
    biggest=max(g.area for g in parts)
    # Principal cluster only: disconnected overseas and antimeridian components
    # are reported for later inset work, not allowed to create a world-sized frame.
    anchor=max(parts,key=lambda g:g.area)
    ab=anchor.bounds; anchor_span=max(ab[2]-ab[0],ab[3]-ab[1],.05)
    core=unary_union([g for g in parts if g.area>=biggest*.004 and g.distance(anchor)<=max(3.,anchor_span*.35)])
    # For highly dispersed islands use the capital's cluster if available.
    if max(core.bounds[2]-core.bounds[0],core.bounds[3]-core.bounds[1])<3 and len(parts)>1:
        capitals=read('populated_places'); capitals=capitals[(capitals.ADM0_A3==code)&(capitals.ADM0CAP==1)]
        if not capitals.empty and core.distance(capitals.geometry.iloc[0])>3:
            anchor=min(parts,key=lambda g:g.distance(capitals.geometry.iloc[0])); core=anchor
    core_bounds=core.bounds; span=max(core_bounds[2]-core_bounds[0],core_bounds[3]-core_bounds[1],.05)
    focus=unary_union([g for g in parts if g.distance(core)<max(.035*span,.03)])
    omitted_parts=sum(not focus.covers(g) for g in parts)
    x0,y0,x1,y1=focus.bounds
    # Local projection and proportional framing. Antimeridian / distant territories need separate treatment.
    crs=CRS.from_proj4(f'+proj=laea +lat_0={(y0+y1)/2} +lon_0={(x0+x1)/2} +datum=WGS84 +units=m +no_defs')
    t=target.to_crs(crs); tg=make_valid(t.geometry.iloc[0]); a,b,c,d=gpd.GeoSeries([focus],crs=4326).to_crs(crs).total_bounds
    pad=max(c-a,d-b)*.105; cx,cy=(a+c)/2,(b+d)/2
    dx,dy=max(c-a+2*pad,20000),max(d-b+2*pad,20000)
    dx=max(dx,dy/2.2); dy=max(dy,dx/2.2)
    bounds=(cx-dx/2,cy-dy/2,cx+dx/2,cy+dy/2); L,B,R,T=bounds
    w=width; h=max(1,round(w*(T-B)/(R-L)))
    pixel=(R-L)/w
    # geographic bounding box for efficient vector reading, larger than plot frame
    margin=max(max(x1-x0,y1-y0)*.43,.25); bb=(max(-180,x0-margin),max(-89,y0-margin),min(180,x1+margin),min(89,y1+margin))
    frame=box(*bounds)
    inverse=Transformer.from_crs(crs,4326,always_xy=True)
    hydro_bb=inverse.transform_bounds(*bounds,densify_pts=41)
    hydro_bb=(max(-180,hydro_bb[0]-.05),max(-90,hydro_bb[1]-.05),min(180,hydro_bb[2]+.05),min(90,hydro_bb[3]+.05))
    crosses_dateline=hydro_bb[0]>hydro_bb[2]
    if crosses_dateline: hydro_bb=bb
    elif not dem_zip: bb=tuple([min(bb[0],hydro_bb[0]),min(bb[1],hydro_bb[1]),max(bb[2],hydro_bb[2]),max(bb[3],hydro_bb[3])])
    def project(df):
        df=df.copy(); df.geometry=df.geometry.clip_by_rect(*hydro_bb); df=df[~df.is_empty].to_crs(crs); df=df[df.intersects(frame)].copy(); bad=~df.geometry.is_valid
        if bad.any(): df.loc[bad,'geometry']=df.loc[bad].geometry.make_valid()
        df.geometry=df.geometry.intersection(frame); return df[~df.is_empty].copy()
    def layer(n): return project(read(n,hydro_bb))
    def mask(geoms): return rasterize(((g,1) for g in geoms if not g.is_empty),out_shape=(h,w),transform=transform,fill=0,dtype='uint8').astype(bool)
    transform=from_bounds(*bounds,w,h)
    land=layer('land'); lakes=layer('lakes'); rivers=layer('rivers_lake_centerlines'); coast=layer('coastline'); borders=layer('admin_0_boundary_lines_land'); urban=layer('urban_areas')
    roads=layer('roads'); roads=roads[roads.featurecla=='Road'].copy(); roads.geometry=roads.geometry.intersection(tg); roads=roads[~roads.is_empty]
    tick('Natural Earth base vectors')
    hydro_lakes=gpd.GeoDataFrame(columns=['Lake_name','Lake_area','geometry'],geometry='geometry',crs=crs)
    hydro_rivers=gpd.GeoDataFrame(columns=['DIS_AV_CMS','ORD_STRA','geometry'],geometry='geometry',crs=crs)
    # Keep lakes at least one half output pixel in area, or named lakes; retain NE lakes separately as a fallback.
    min_area=max(.1,.5*(pixel/1000)**2)
    def hydro_read(path,columns,where):
        path,layer_name=hydro_layer(path,columns)
        df=gpd.read_file(path,layer=layer_name,bbox=hydro_bb,columns=columns,where=where,engine='pyogrio')
        # Trim in source coordinates before projection, then simplify below half-pixel precision.
        df.geometry=df.geometry.clip_by_rect(*hydro_bb)
        df=df[~df.is_empty].to_crs(crs)
        df=df[df.intersects(frame)].copy()
        df.geometry=df.geometry.simplify(pixel*.30,preserve_topology=True)
        invalid=~df.geometry.is_valid
        if invalid.any(): df.loc[invalid,'geometry']=df.loc[invalid].geometry.make_valid()
        df.geometry=df.geometry.intersection(frame)
        return df[~df.is_empty].copy()
    if hydrolakes:
        hydro_lakes=hydro_read(hydrolakes,['Lake_name','Lake_area'],f'Lake_area >= {min_area:.6f} OR Lake_name IS NOT NULL AND Lake_name <> \'\'')
    tick(f'HydroLAKES {len(hydro_lakes)}')
    if hydrorivers:
        # Exact union of v5 selection and v5 drawing thresholds; avoid loading invisible reaches.
        hydro_rivers=hydro_read(hydrorivers,['DIS_AV_CMS','ORD_STRA'],'DIS_AV_CMS >= 250 OR (ORD_STRA >= 6 AND DIS_AV_CMS >= 75)' if max(R-L,T-B)>4000000 else 'DIS_AV_CMS >= 15 OR ORD_STRA >= 5 OR (ORD_STRA >= 4 AND DIS_AV_CMS >= 8)')
    tick(f'HydroRIVERS {len(hydro_rivers)}')
    # Base raster: reproject only relevant source window.
    with rasterio.open(data/'NE1_HR_LC_SR.tif') as src:
        window=window_bounds(*bb,transform=src.transform).round_offsets().round_lengths(); arr=src.read([1,2,3],window=window,out_shape=(3,max(1,min(int(window.height),max(h*3,256))),max(1,min(int(window.width),max(w*3,256)))),resampling=Resampling.bilinear); rgb=np.zeros((3,h,w),dtype='uint8')
        for i in range(3): reproject(arr[i],rgb[i],src_transform=src.window_transform(window)*rasterio.Affine.scale(window.width/arr.shape[2],window.height/arr.shape[1]),src_crs=src.crs,dst_transform=transform,dst_crs=crs,resampling=Resampling.bilinear)
    rgb=rgb.transpose(1,2,0).astype(float)/255
    terrain_info={'status':'natural_earth','sources':{},'retry':False}
    if terrain_root is not None:
        detailed,terrain_info=adaptive_terrain(terrain_root,transform,crs,h,w,land.geometry,terrain_oversampling,terrain_offline)
        if detailed is not None: rgb=detailed
        print(code,'terrain',terrain_info,flush=True)
    elif dem_zip and landcover:
        rgb=terrain(dem_zip,landcover,bb,transform,crs,h,w)
        terrain_info={'status':'legacy_swiss','sources':{'glo90':None},'retry':False}
    from matplotlib.colors import to_rgb
    # Swiss lake seed coordinates from ILEC, GeoNames and Perialpine lake research.
    seeds=[('Lake Zürich',8.72,47.23),('Lake Lucerne',8.42,47.02),('Lake Neuchâtel',6.875725,46.925179),('Lake Biel',7.17187,47.08101),('Lake Thun',7.766667,46.666667),('Lake Brienz',7.95,46.716667),('Lake Lugano',8.97,45.99),('Lake Zug',8.49,47.13),('Lake Maggiore',8.68,46.00)] if code=='CHE' else []
    supplemental=[]
    if seeds and terrain_info['status'] in ('adaptive','legacy_swiss'):
        wet=np.all(np.isclose(rgb,np.array(to_rgb('#b7d4df')),atol=1e-5),axis=-1)
        polys=[shape(g) for g,val in shapes(wet.astype('uint8'),mask=wet,transform=transform) if val==1]
        polys=[g for g in polys if g.area>2e6]
        points=gpd.GeoSeries([Point(lon,lat) for n,lon,lat in seeds],crs=4326).to_crs(crs)
        for (n,lon,lat),pt in zip(seeds,points):
            if not polys: continue
            g=min(polys,key=lambda p:p.distance(pt))
            if g.distance(pt)<3500:
                supplemental.append((n,g)); print('Lake matched:',n,round(g.area/1e6,1),'km2; seed distance',round(g.distance(pt)),flush=True)
    lm=mask(land.geometry); tm=mask([tg]); lake_mask=mask(hydro_lakes.geometry if not hydro_lakes.empty else lakes.geometry)
    depth=np.zeros((h,w),np.uint8)
    # Natural Earth depth polygons represent water deeper than the specified contour.
    for depth_id,layer_name in enumerate(['bathymetry_K_200','bathymetry_J_1000','bathymetry_I_2000','bathymetry_H_3000'],1):
        if (data/f'ne_10m_{layer_name}.shp').exists():
            bath=layer(layer_name); bm=mask(bath.geometry); depth[bm & ~lm]=depth_id
    tick('terrain and water masks')
    target_borders=borders[(borders.ADM0_A3_L==code)|(borders.ADM0_A3_R==code)]
    regions=layer('geography_regions_polys')
    marine=layer('geography_marine_polys')
    # Feature candidates: names and locations from Natural Earth, not hand-positioned.
    physical=[]
    def add_physical(name,geom,kind,rank,priority=0):
        if not isinstance(name,str) or not name.strip() or geom.is_empty: return
        if name.isupper(): name=name.title()
        # Readable common English names and explicit prototype priorities; geometry remains sourced from NE.
        replacements={'Nasser':'Lake Nasser','Geneva':'Lake Geneva','Constance':'Lake Constance','Como':'Lake Como','Eyre North':'Lake Eyre','Torrens':'Lake Torrens','Gairdner':'Lake Gairdner','Mainland Tasmania':'Tasmania','North Pacific Ocean':'Pacific Ocean','South Pacific Ocean':'Pacific Ocean','Nullabor Plain':'Nullarbor Plain','Luzern':'Lake Lucerne','Neuchatel':'Lake Neuchâtel','Wangen Lachen':'Lake Zürich','Leman':'Lake Geneva','Biel':'Lake Biel'}
        if kind in ['lake','land','marine']: name=replacements.get(name,name)
        if kind=='lake' and not name.startswith('Lake ') and not name.endswith(' Lake'): name='Lake '+name
        preferred={'EGY':['Nile River','Nile Delta','Eastern Desert','Western Desert','Lake Nasser'], 'CHE':['Alps','Jura Mountains','Rhine River','Rhône River','Lake Geneva','Lake Constance'], 'AUS':['Great Dividing Range','Murray River','Darling River','Great Sandy Desert','Great Victoria Desert','Tasmania','Lake Eyre'], 'IDN':['Barisan Mountains','New Guinea Highlands','Kapuas River','Mahakam River','Sumatra','Java','Borneo','Sulawesi','New Guinea']}
        if name in preferred.get(code,[]): rank=-5
        physical.append((priority,rank,name,geom,kind))
    for _,r in regions.iterrows():
        if not study_land_region(r.FEATURECLA, r.NAME_EN or r.NAME): continue
        g=r.geometry.intersection(tg)
        if g.is_empty or g.area < frame.area*.0005: continue
        if code=='EGY' and r.NAME in ['SAHARA','SAHEL','LIBYAN DESERT','Sarïr Kalanshiyu ar Ramli al Kabi']: continue
        if r.FEATURECLA in ['Island','Island group'] and code!='IDN' and r.SCALERANK>3: continue
        if r.FEATURECLA=='Island group' and r.SCALERANK<2: continue
        add_physical(r.NAME_EN or r.NAME,g,'land',r.SCALERANK,1)
    # group same-name segments and use the longest connected segment for labels
    river_limit=8 if code=='CHE' else 7 if code=='IDN' else 5
    shown_rivers=rivers[rivers.scalerank<=max(river_limit,7)]
    shown_hydro=hydro_rivers.copy() if not hydro_rivers.empty else hydro_rivers
    named=shown_rivers[shown_rivers['name'].notna() & (shown_rivers.scalerank<=river_limit)].copy()
    named['labelname']=named.name_en.fillna(named['name']); named.loc[named['name']=='Dumaresq','labelname']='Dumaresq'
    for n,rr in named.groupby('labelname'):
        g=unary_union(list(rr.geometry)).intersection(tg)
        if g.is_empty: continue
        try: g=linemerge(g) if g.geom_type!='LineString' else g
        except ValueError: pass
        segs=[g] if g.geom_type=='LineString' else [p for p in getattr(g,'geoms',[]) if p.geom_type=='LineString']
        if not segs: continue
        longest=max(segs,key=lambda p:p.length)
        if longest.length < max(R-L,T-B)*.014: continue
        add_physical(n if any(k in n for k in ['Canal','Branch',' River']) else n+' River',longest,'river',int(rr.scalerank.min()),0)
    for _,r in lakes.iterrows():
        g=r.geometry.intersection(tg)
        if g.area<frame.area*.00015: continue
        n=r.name_en or r['name']; add_physical(n,g,'lake',r.scalerank,2)
    # add HydroLAKES names when useful; Natural Earth names take precedence if duplicate geometry overlaps
    if not hydro_lakes.empty:
        for _,r in hydro_lakes[hydro_lakes.Lake_name.notna() & hydro_lakes.Lake_name.astype(str).str.strip().ne('')].iterrows():
            g=r.geometry.intersection(tg)
            if g.is_empty or g.area<frame.area*.00008: continue
            n=str(r.Lake_name).strip()
            if n and n.lower() not in {'unknown','unnamed'}:
                add_physical(n,g,'lake',6,2)
    for n,g in supplemental: add_physical(n,g,'lake',6,2)
    ocean_geom=frame.difference(unary_union(list(land.geometry)))
    for _,r in marine.iterrows():
        if r.featurecla not in ['ocean','sea','gulf','bay','strait','channel']: continue
        g=r.geometry.intersection(ocean_geom)
        if g.area<frame.area*.013: continue
        add_physical(r['name'],g,'marine',r.scalerank,3)

    ne_cities=read('populated_places',bb); ne_cities=ne_cities[ne_cities.ADM0_A3==code].to_crs(crs).copy(); ne_cities=ne_cities[ne_cities.intersects(frame)].copy()
    ne_cities['feature_id']='ne:'+ne_cities.NE_ID.astype(str)
    population_source='Natural Earth fallback'
    cities=ne_cities.copy()
    if ghsl is not None and unloc is not None:
        df=pd.read_csv(ghsl); df=df[(df.UNLocID==unloc)&df.UCname.notna()].copy()
        df=df.rename(columns={'UCname':'NAME','POP':'POP_MAX','Lat':'LATITUDE','Lon':'LONGITUDE','CapitalFlag':'ADM0CAP'})
        df['NAME']=df.NAME.replace({'Zurich':'Zürich','Berne (Bern)':'Bern','Freiburg im Üechtland':'Fribourg'})
        df['feature_id']=df.ID_MTUC.astype(str)
        gc=gpd.GeoDataFrame(df,geometry=gpd.points_from_xy(df.LONGITUDE,df.LATITUDE),crs=4326).to_crs(crs)
        gc=gc[gc.intersects(frame)].copy()
        if not gc.empty:
            cities=gc; population_source='GHSL 2025 urban centres'
            if not (cities.ADM0CAP==1).any():
                # Supplemental capital does not compete for largest GHSL urban centre.
                caps=ne_cities[ne_cities.ADM0CAP==1]
                if not caps.empty:
                    cities=gpd.GeoDataFrame(pd.concat([cities,caps],ignore_index=True),geometry='geometry',crs=crs)
                    population_source+='; Natural Earth capital fallback'
    cities=cities.reset_index(drop=True).sort_values('POP_MAX',ascending=False)
    cap=cities[cities.ADM0CAP==1]
    eligible=cities[~cities.feature_id.str.startswith('ne:')] if population_source.startswith('GHSL') else cities
    largest=eligible.iloc[0] if not eligible.empty else None
    chosen=list(dict.fromkeys([*cap.index,*([largest.name] if largest is not None else [])])); separation=max(c-a,d-b,20000)*.048
    # First preserve the most populous settlements, then reward spatial coverage.
    for idx,row in cities.iterrows():
        if len(chosen)>=min(max_cities,8): break
        if idx not in chosen and all(row.geometry.distance(cities.loc[j].geometry)>=separation for j in chosen): chosen.append(idx)
    while chosen and len(chosen)<max_cities:
        candidates=[]
        for idx,row in cities.iterrows():
            if idx in chosen: continue
            distance=min(row.geometry.distance(cities.loc[j].geometry) for j in chosen)
            if distance<separation: continue
            score=np.log10(max(row.POP_MAX,1))+1.25*np.log10(distance/separation)
            candidates.append((score,idx))
        if not candidates: break
        chosen.append(max(candidates)[1])
    all_cities=cities.copy()
    all_cities['capital']=all_cities.ADM0CAP==1; all_cities['largest']=all_cities.index==largest.name if largest is not None else False
    all_cities['display']=all_cities.NAME
    all_cities['auto_selected']=all_cities.index.isin(chosen)
    cities=cities.loc[chosen].copy(); cities['capital']=cities.ADM0CAP==1; cities['largest']=cities.index==largest.name if largest is not None else False
    cities['display']=cities['NAME_TR'] if code=='TUR' and 'NAME_TR' in cities else cities['NAME']; cities['display']=cities['display'].fillna(cities.NAME)
    def lake_score(g,rank):
        decay=max(R-L,T-B)*.035
        dist=np.array([g.distance(pt) for pt in all_cities.geometry]); near=np.sum(all_cities.POP_MAX.to_numpy(float)*np.exp(-dist/decay))
        proximity=np.exp(-min((g.distance(pt) for pt in cities.geometry),default=1e20)/decay)
        size=np.clip(np.log10(max(g.area/frame.area,1e-7)/1e-5)/3,0,1)
        popscore=np.clip(np.log10(max(near,1))/7,0,1)
        return .35*popscore+.25*size+.20*proximity+.10*(1-np.clip(rank,0,10)/10)+.10*float(g.intersects(tg.boundary))
    physical=[(.5,-lake_score(g,rank),n,g,k) if k=='lake' else (pr,rank,n,g,k) for pr,rank,n,g,k in physical]
    neighbor_codes=set(target_borders.ADM0_A3_L)|set(target_borders.ADM0_A3_R)
    neighbors=project(countries[countries.ADM0_A3.isin(neighbor_codes-{code})])
    tick('labels and city selection')
    tables={'urban':(urban,['area_sqkm']),'coast':(coast,[]),'borders':(borders,[]),'target_borders':(target_borders,[]),'roads':(roads,['scalerank']),'hydro_lakes':(hydro_lakes,[]),'lakes':(lakes,[]),'shown_hydro':(shown_hydro,['DIS_AV_CMS','ORD_STRA']),'shown_rivers':(shown_rivers,[]),'cities':(cities,['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE']),'neighbors':(neighbors,['NAME_EN']),'city_candidates':(all_cities,['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE','feature_id','auto_selected'])}
    write_assets(out,dict(code=code,name=name,width=w,height=h,bounds=list(bounds),crs=crs.to_wkt(),max_cities=max_cities,unloc=unloc,min_lake_area_km2=min_area,population_source=population_source,framing=dict(omitted_parts=omitted_parts,crosses_dateline=crosses_dateline),custom_terrain=terrain_info['status'] in ('adaptive','legacy_swiss'),terrain=terrain_info,sources={k:str(v) for k,v in {'natural_earth':data,'dem':dem_zip,'landcover':landcover,'ghsl':ghsl,'hydrolakes':hydrolakes,'hydrorivers':hydrorivers}.items() if v is not None}),tables,physical,ocean_geom,rgb,lm,tm,lake_mask,depth)
    write_review(out,code,all_cities,physical,neighbors,crs,frame,chosen,shown_hydro,hydro_lakes)
    proposed=render_cached(out,out,plan_only=True)
    plan=json.loads((out/'selection.json').read_text())
    if 'physical_selected' not in plan:
        plan['physical_selected']=[x['id'] for x in proposed['physical']]
        atomic_write(out/'selection.json',lambda p:p.write_text(json.dumps(plan,ensure_ascii=False,indent=2)))
    tick('cache and feature review written')

def feature_id(kind,name,g):
    return kind+':'+hashlib.sha256((name+g.wkb_hex).encode()).hexdigest()[:16]

def write_review(out,code,all_cities,physical,neighbors,crs,frame,chosen,shown_hydro,hydro_lakes):
    inverse=Transformer.from_crs(crs,4326,always_xy=True)
    features=[]
    for priority,rank,n,g,k in sorted(physical,key=lambda p:(p[0],p[1],-max(p[3].area,p[3].length))):
        q=g.representative_point(); lon,lat=inverse.transform(q.x,q.y)
        features.append(dict(id=feature_id(k,n,g),kind=k,name=n,priority=float(priority),rank_or_negative_lake_score=float(rank),latitude=round(lat,5),longitude=round(lon,5),area_km2=round(g.area/1e6,2),length_km=round(g.length/1000,2)))
    rows=[dict(id=r.feature_id,name=r.display,population=round(r.POP_MAX),capital=bool(r.capital),largest=bool(r.largest),selected=bool(r.auto_selected),latitude=float(r.LATITUDE),longitude=float(r.LONGITUDE)) for _,r in all_cities.iterrows()]
    report=dict(country=code,city_candidates=rows,physical_candidates=features,land_neighbors=neighbors.NAME_EN.tolist(),drawn_hydro=dict(river_reaches=len(shown_hydro),lake_polygons=len(hydro_lakes)),notes=['Candidates already passed source/scale filters; omissions can be absent from this list.','River names use Natural Earth; HydroRIVERS linework is unnamed.','Lake scores are negated so lower ranks sort first.'])
    atomic_write(out/'feature_candidates.json',lambda p:p.write_text(json.dumps(report,ensure_ascii=False,indent=2)))
    if not (out/'selection.json').exists():
        plan=dict(city_ids=all_cities.loc[chosen,'feature_id'].tolist(),physical_include=[],physical_exclude=[],label_limits={'river':4 if code=='CHE' else 5,'lake':10 if max(frame.bounds[2]-frame.bounds[0],frame.bounds[3]-frame.bounds[1])<800000 else 6,'land':9 if code in ['AUS','IDN'] else 5,'marine':5})
        atomic_write(out/'selection.json',lambda p:p.write_text(json.dumps(plan,ensure_ascii=False,indent=2)))

def render_cached(cache,out,*,sparse_rank=3,dense_rank=6,physical_labels=True,style=None,plan_only=False):
    start=time.perf_counter(); cache=Path(cache); out=Path(out); out.mkdir(parents=True,exist_ok=True)
    meta,tables,physical,ocean_geom,rasters=load_assets(cache)
    code=meta['code']; name=meta['name']; w=meta['width']; h=meta['height']; L,B,R,T=meta['bounds']; frame=box(L,B,R,T)
    urban,coast,borders,target_borders,roads,hydro_lakes,lakes,shown_hydro,shown_rivers,cities,neighbors=(tables[k] for k in ['urban','coast','borders','target_borders','roads','hydro_lakes','lakes','shown_hydro','shown_rivers','cities','neighbors'])
    plan=json.loads((cache/'selection.json').read_text()); pool=tables['city_candidates']; pool['capital']=pool.capital.astype(bool); pool['largest']=pool.largest.astype(bool)
    pool,physical,neighbors,plan,editorial=apply_editorial(cache,meta,pool,physical,neighbors,plan,feature_id); ids=plan['city_ids']
    if len(set(ids))!=len(ids) or set(ids)-set(pool.feature_id): raise ValueError('Invalid city IDs')
    if not set(pool.loc[pool.capital|pool.largest,'feature_id']).issubset(ids): raise ValueError('Retain capital and largest city')
    cities=pool.set_index('feature_id',drop=False).loc[ids].copy()
    inc=set(plan['physical_include']); exc=set(plan['physical_exclude']); known={feature_id(k,n,g) for _,_,n,g,k in physical}
    if (inc|exc)-known or inc&exc: raise ValueError('Invalid physical feature IDs')
    selected=set(plan['physical_selected']) if 'physical_selected' in plan else None
    if selected is not None and selected-known: raise ValueError('Invalid selected physical IDs')
    placement=dict(country=code,cities=cities.display.tolist(),physical=[],neighbors=[],city_collisions=[],neighbor_requested=neighbors.NAME_EN.tolist())
    omission_reasons={}
    STYLE=dict(globals()['STYLE']); STYLE.update(style or {})
    from matplotlib.colors import to_rgb
    rgb=rasters['rgb'].astype(np.float32)/255; lm=rasters['land']; tm=rasters['target']; depth=rasters['depth']
    rgb=.94*rgb+.06*np.array(to_rgb('#f8f4e9'))
    rgb[lm & ~tm]=.36*rgb[lm & ~tm]+.64*np.array(to_rgb('#edeae2'))
    rgb[~lm]=to_rgb(STYLE['ocean'])
    for i,col in enumerate(['#d3e4e7','#cbdee4','#c3d9e1','#bdd4df'],1): rgb[(depth==i)&~lm]=to_rgb(col)
    rgb[rasters['lakes']]=to_rgb(STYLE['lake'])
    if not plan_only: cities[['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE']].to_csv(out/f'{code}_cities.csv',index=False)
    print(code,'cache loaded',round(time.perf_counter()-start,2),flush=True)
    def lines(ax,df,color,lw,z,alpha=1):
        segments=[]
        def add(g):
            if g.geom_type in ('LineString','LinearRing'): segments.append(np.asarray(g.coords)[:,:2])
            elif hasattr(g,'geoms'):
                for s in g.geoms: add(s)
        for g in df.geometry: add(g)
        if segments: ax.add_collection(LineCollection(segments,colors=color,linewidths=lw,alpha=alpha,zorder=z,capstyle='round',joinstyle='round'))
    def hydro_lines(ax,df,z=2):
        if df.empty: return
        cats=[(5000,1.0,0.9),(1000,0.78,0.88),(250,0.60,0.85),(75,0.48,0.82),(25,0.38,0.78)]
        rem=df.copy()
        for thresh,lw,alpha in cats:
            sub=rem[rem.DIS_AV_CMS>=thresh]
            if not sub.empty: lines(ax,sub,STYLE['river'],lw,z,alpha)
            rem=rem[rem.DIS_AV_CMS<thresh]
        sub=rem[(rem.ORD_STRA>=5) | (rem.DIS_AV_CMS>=8)]
        if not sub.empty: lines(ax,sub,STYLE['river'],0.28,z,0.72)
    def city_kwargs(c):
        _, marker, size, filled, _ = c
        return dict(marker=marker, markersize=size, markerfacecolor=STYLE['city'] if filled else STYLE['paper'],
                    markeredgecolor=STYLE['city'], markeredgewidth=.7, linestyle='none')
    study_rivers=[]
    def draw(mode, answer=False):
        # Reserve the same title band on both sides, leaving map geometry unchanged.
        map_height=10*h/w+.57; title_height=.40; fig_height=map_height+title_height
        fig=plt.figure(figsize=(10,fig_height),dpi=160,facecolor=STYLE['paper'])
        ax=fig.add_axes([.013,.085*map_height/fig_height,.974,.895*map_height/fig_height])
        ax.set_aspect('equal'); ax.set_xlim(L,R); ax.set_ylim(B,T); ax.set_xticks([]); ax.set_yticks([])
        if answer:
            fig.text(.5,(map_height+title_height/2)/fig_height,name.upper(),ha='center',va='center',
                     fontfamily='DejaVu Serif',fontsize=13,fontweight='semibold',color=STYLE['city'])
        # scale: projection is equal area, locally approximate distances
        s=10**np.floor(np.log10((R-L)*.13/1000)); v=max(k*s for k in [1,2,5] if k*s<=(R-L)*.16/1000); x=L+(R-L)*.035;y=B+(T-B)*.054
        if not answer:
            ax.imshow(rgb,extent=[L,R,B,T],origin='upper',interpolation='bilinear',zorder=0)
            if not urban.empty: urban[urban.area_sqkm>=15].plot(ax=ax,color=STYLE['urban'],alpha=.18,linewidth=0,zorder=1)
            if not shown_hydro.empty: hydro_lines(ax,shown_hydro,2)
            else: lines(ax,shown_rivers,STYLE['river'],.48,2,.83)
            supplemental_lines=[shape(a['geometry']) for a in editorial.get('add_physical',[]) if a.get('draw_line')]
            if supplemental_lines: lines(ax,gpd.GeoDataFrame(geometry=gpd.GeoSeries(supplemental_lines,crs=4326).to_crs(meta['crs'])),STYLE['river'],.65,2,.95)
            # Selected, successfully labeled study rivers use the same blue with a wider stroke.
            if study_rivers and STYLE['study_river_width']>0:
                lines(ax,gpd.GeoDataFrame(geometry=gpd.GeoSeries([g for _,g in study_rivers],crs=meta['crs'])),STYLE['river'],STYLE['study_river_width'],2.5,STYLE['study_river_alpha'])
            lines(ax,coast,STYLE['coast'],.33,3,.9)
            if not (hydro_lakes.empty and lakes.empty):
                (hydro_lakes if not hydro_lakes.empty else lakes).boundary.plot(ax=ax,color=STYLE['river'],linewidth=.34,zorder=3)
            lines(ax,borders,STYLE['adjacent'],.48,4)
            # clip national outline to avoid drawing over map frame; country-specific dark line.
            lines(ax,target_borders,STYLE['border'],.90,5,.95)
            main=roads[roads.scalerank<=sparse_rank]; extra=roads[(roads.scalerank>sparse_rank)&(roads.scalerank<=dense_rank)]
            if mode=='dense':
                lines(ax,extra,STYLE['secondary'],.40,6,.85)
            lines(ax,main,'#fff7e9',1.05,7,.8); lines(ax,main,STYLE['road'],.65,8,.94)
            for _,row in cities.iterrows():
                cx,cy=row.geometry.x,row.geometry.y
                if row.capital: ax.plot(cx,cy,marker='*',markersize=CAPITAL_SIZE,color=STYLE['capital'],markeredgecolor=STYLE['paper'],markeredgewidth=.65,zorder=11)
                else: ax.plot(cx,cy,**city_kwargs(city_class(row.POP_MAX)),zorder=11)
                if row.largest: ax.plot(cx,cy,marker='o',markersize=LARGEST_SIZE,markerfacecolor='none',markeredgecolor=STYLE['capital'],markeredgewidth=.85,zorder=12)
            ax.plot([x,x+v*1000],[y,y],color='#3f514f',lw=1.1,zorder=15); ax.plot([x,x],[y-(T-B)*.004,y+(T-B)*.004],color='#3f514f',lw=.8,zorder=15); ax.plot([x+v*1000,x+v*1000],[y-(T-B)*.004,y+(T-B)*.004],color='#3f514f',lw=.8,zorder=15);ax.text(x+v*500,y+(T-B)*.012,f'{v:g} km',ha='center',va='bottom',fontsize=6.5,color='#344845',fontfamily='serif',zorder=15,path_effects=[pe.withStroke(linewidth=1.5,foreground=STYLE['paper'])])
        else:
            fig.patch.set_alpha(0); ax.patch.set_alpha(0)
            for spine in ax.spines.values(): spine.set_visible(False)
        if answer:
            fig.canvas.draw(); renderer=fig.canvas.get_renderer(); occupied=[]
            for _,r in cities.iterrows():
                px,py=ax.transData.transform((r.geometry.x,r.geometry.y)); occupied.append(Bbox.from_bounds(px-9,py-9,18,18))
            for _,r in cities.iterrows():
                special=r.capital or r.largest; color=STYLE['capital'] if special else STYLE['city']; fs=8.4 if special else 7.1
                for dx,dy,ha,va in [(7,5,'left','bottom'),(-7,5,'right','bottom'),(7,-5,'left','top'),(-7,-5,'right','top'),(0,8,'center','bottom'),(0,-8,'center','top')]:
                    txt=ax.annotate(r.display,(r.geometry.x,r.geometry.y),xytext=(dx,dy),textcoords='offset points',ha=ha,va=va,fontsize=fs,fontfamily='DejaVu Serif',fontweight='bold' if special else 'normal',color=color,zorder=16,path_effects=[pe.withStroke(linewidth=2.3,foreground=STYLE['paper'],alpha=.9)])
                    bbox=txt.get_window_extent(renderer).expanded(1.05,1.14)
                    if not any(bbox.overlaps(o) for o in occupied) and ax.bbox.contains(bbox.x0,bbox.y0) and ax.bbox.contains(bbox.x1,bbox.y1): occupied.append(bbox);break
                    txt.remove()
                else:
                    placement['city_collisions'].append(r.display)
                    ax.annotate(r.display,(r.geometry.x,r.geometry.y),xytext=(7,5),textcoords='offset points',fontsize=fs,color=color,fontfamily='DejaVu Serif',zorder=16,path_effects=[pe.withStroke(linewidth=2.3,foreground=STYLE['paper'])])
            if physical_labels:
                # Text placement in projected coordinates; avoid city symbols and labels.
                # Prioritize a few named rivers, then landforms, lakes and marine features.
                limits=plan['label_limits']
                counts={k:0 for k in limits}; used=set()
                occupied.append(Bbox.from_extents(*[0,0,0,0]))
                p0=ax.transData.transform((x,y)); p1=ax.transData.transform((x+v*1000,y+(T-B)*.045)); occupied.append(Bbox.from_extents(p0[0]-6,p0[1]-8,p1[0]+6,p1[1]+8))
                for priority,rank,n,g,kind in sorted(physical,key=lambda p:(-1 if feature_id(p[4],p[2],p[3]) in inc else p[0],p[1],-max(p[3].area,p[3].length))):
                    fid=feature_id(kind,n,g)
                    if fid in exc: omission_reasons[fid]='editorial_exclusion'; continue
                    if selected is not None and fid not in selected and fid not in inc: omission_reasons[fid]='not_in_reviewed_selection'; continue
                    norm=lambda x: ''.join(c for c in unicodedata.normalize('NFKD',x.casefold()) if not unicodedata.combining(c))
                    if any(norm(n)==norm(old) for old in used): omission_reasons[fid]='duplicate_name'; continue
                    if counts[kind]>=limits[kind] and fid not in inc and selected is None: omission_reasons[fid]='category_budget'; continue
                    omission_reasons[fid]='no_collision_free_placement'
                    fs=7.0 if kind=='land' else 6.7 if kind=='river' else 7.5 if kind=='marine' else 6.4
                    if kind=='land': color='#766b52'
                    else: color='#47798c'
                    options=[]
                    if kind=='river':
                        for f in [.5,.35,.65,.2,.8,.1,.9,.15,.25,.3,.4,.45,.55,.6,.7,.75,.85]:
                            q=g.interpolate(f,normalized=True); d0=g.interpolate(max(0,f-.09),normalized=True); d1=g.interpolate(min(1,f+.09),normalized=True)
                            angle=np.degrees(np.arctan2(d1.y-d0.y,d1.x-d0.x)); angle=(angle+90)%180-90
                            # offset to either bank, parallel to the local river course
                            ar=np.radians(angle); nx,ny=-np.sin(ar),np.cos(ar)
                            for dist in [7,11,15]:
                                for sign in [1,-1]: options.append((q.x,q.y,angle,sign*nx*dist,sign*ny*dist))
                    else:
                        if g.geom_type=='MultiPolygon': g=max(g.geoms,key=lambda a:a.area)
                        center=g.centroid if g.covers(g.centroid) else g.representative_point()
                        angle=0
                        if kind=='land' and ('Range' in n or 'Mountains' in n or 'Highlands' in n or n in ['Alps','Jura']):
                            rect=g.minimum_rotated_rectangle
                            if rect.geom_type=='Polygon':
                                pts=np.array(rect.exterior.coords); vec=np.diff(pts,axis=0); u=vec[np.argmax(np.linalg.norm(vec,axis=1))]; angle=(np.degrees(np.arctan2(u[1],u[0]))+90)%180-90; angle=np.clip(angle,-85,85)
                        for dx,dy in ([(0,9),(0,-9),(14,0),(-14,0),(0,18),(0,-18),(22,12),(-22,-12)] if g.geom_type=='Point' else [(0,0),(0,9),(0,-9),(14,0),(-14,0),(0,18),(0,-18),(22,12),(-22,-12)]): options.append((center.x,center.y,angle,dx,dy))
                        # Other positions in broad features when centroid conflicts with a city.
                        if kind=='land':
                            gx0,gy0,gx1,gy1=g.bounds
                            for fx,fy in [(0.35,.35),(.65,.65),(.35,.65),(.65,.35),(.2,.5),(.8,.5)]+[(a,b) for a in np.linspace(.12,.88,7) for b in np.linspace(.12,.88,7)]:
                                q=Point(gx0+(gx1-gx0)*fx,gy0+(gy1-gy0)*fy)
                                if g.covers(q): options.append((q.x,q.y,angle,0,0))
                    for qx,qy,angle,dx,dy in options:
                        txt=ax.annotate(n,(qx,qy),xytext=(dx,dy),textcoords='offset points',ha='center',va='center',rotation=angle,fontsize=fs,fontfamily='DejaVu Serif',fontstyle='italic',color=color,zorder=14,path_effects=[pe.withStroke(linewidth=1.8,foreground=STYLE['paper'],alpha=.84)])
                        bbox=txt.get_window_extent(renderer).expanded(1.08,1.12)
                        if not any(bbox.overlaps(o) for o in occupied) and ax.bbox.contains(bbox.x0,bbox.y0) and ax.bbox.contains(bbox.x1,bbox.y1):
                            if kind=='marine':
                                # keep label center in water
                                pp=ax.transData.inverted().transform(((bbox.x0+bbox.x1)/2,(bbox.y0+bbox.y1)/2))
                                if not ocean_geom.covers(Point(*pp)): txt.remove(); continue
                            
                            if kind=='land' and g.geom_type=='Point': ax.plot(g.x,g.y,marker='^',markersize=3.2,color='#766b52',markeredgecolor=STYLE['paper'],markeredgewidth=.4,zorder=13)
                            occupied.append(bbox); used.add(n); counts[kind]+=1;placement['physical'].append(dict(id=fid,name=n,kind=kind));break
                        txt.remove()
                # For explicit editorial requests only, use a compact callout as a last resort.
                placed_ids={a['id'] for a in placement['physical']}
                for _,_,n,g,kind in physical:
                    fid=feature_id(kind,n,g)
                    if fid not in inc or fid in exc or fid in placed_ids or kind!='river' or n in used: continue
                    q=g.interpolate(.5,normalized=True)
                    for dist in [24,36,48,60]:
                        done=False
                        for ang in np.arange(0,360,30):
                            dx,dy=dist*np.cos(np.radians(ang)),dist*np.sin(np.radians(ang))
                            txt=ax.annotate(n,(q.x,q.y),xytext=(dx,dy),textcoords='offset points',ha='center',va='center',fontsize=6.5,fontfamily='DejaVu Serif',fontstyle='italic',color='#47798c',zorder=16,path_effects=[pe.withStroke(linewidth=1.8,foreground=STYLE['paper'])])
                            bb=txt.get_window_extent(renderer).expanded(1.05,1.1)
                            if not any(bb.overlaps(o) for o in occupied) and ax.bbox.contains(bb.x0,bb.y0) and ax.bbox.contains(bb.x1,bb.y1):
                                px,py=ax.transData.transform((q.x,q.y)); xx,yy=ax.transData.inverted().transform((px+dx*fig.dpi/72,py+dy*fig.dpi/72)); ax.plot([q.x,xx],[q.y,yy],color='#47798c',lw=.45,zorder=13); occupied.append(bb);used.add(n);placement['physical'].append(dict(id=fid,name=n,kind=kind,placement='leader'));done=True;break
                            txt.remove()
                        if done:break
                print(code,'physical labels:', sorted(used),flush=True)
            for _,r in neighbors.sort_values('NAME_EN').iterrows():
                g=r.geometry; parts=[g] if g.geom_type=='Polygon' else [p for p in getattr(g,'geoms',[]) if p.geom_type=='Polygon']
                if not parts: continue
                g=max(parts,key=lambda p:p.area); n=r.NAME_EN.upper()
                if g.area<frame.area*.003:
                    q=g.representative_point()
                    for dx,dy in [(35,12),(40,-9),(30,24),(45,28),(-40,15),(40,-24)]:
                        px,py=ax.transData.transform((q.x,q.y)); xx,yy=ax.transData.inverted().transform((px+dx*fig.dpi/72,py+dy*fig.dpi/72))
                        txt=ax.text(xx,yy,n,ha='left' if dx>0 else 'right',va='center',fontsize=6.4,fontfamily='DejaVu Serif',color='#77776b',zorder=17,path_effects=[pe.withStroke(linewidth=1.8,foreground=STYLE['paper'])])
                        bbox=txt.get_window_extent(renderer).expanded(1.04,1.1)
                        if not any(bbox.overlaps(o) for o in occupied) and ax.bbox.contains(bbox.x0,bbox.y0) and ax.bbox.contains(bbox.x1,bbox.y1):
                            ax.plot([q.x,xx],[q.y,yy],color='#77776b',lw=.55,zorder=13); occupied.append(bbox);placement['neighbors'].append(r.NAME_EN);break
                        txt.remove()
                    continue
                q=polylabel(g,tolerance=max(R-L,T-B)/1000)
                opts=[q]; gx0,gy0,gx1,gy1=g.bounds
                opts += [Point(xx,yy) for xx in np.linspace(gx0,gx1,15) for yy in np.linspace(gy0,gy1,15) if g.covers(Point(xx,yy))]
                opts=sorted(opts,key=lambda p:p.distance(g.boundary),reverse=True)
                for q in opts:
                    txt=ax.text(q.x,q.y,' '.join(n),ha='center',va='center',fontsize=8.0,fontfamily='DejaVu Serif',color='#77776b',zorder=13,path_effects=[pe.withStroke(linewidth=1.8,foreground=STYLE['paper'],alpha=.85)])
                    bbox=txt.get_window_extent(renderer).expanded(1.04,1.1)
                    corners=ax.transData.inverted().transform([[bbox.x0,bbox.y0],[bbox.x1,bbox.y1]])
                    if not any(bbox.overlaps(o) for o in occupied) and g.covers(box(*corners.ravel())): occupied.append(bbox);placement['neighbors'].append(r.NAME_EN);break
                    txt.remove()
            for _,r in neighbors.iterrows():
                if r.NAME_EN in placement['neighbors']: continue
                g=r.geometry; parts=[g] if g.geom_type=='Polygon' else [p for p in getattr(g,'geoms',[]) if p.geom_type=='Polygon']
                if not parts: continue
                g=max(parts,key=lambda p:p.area); q=g.representative_point()
                for dist in [12,24,36,48,65,85]:
                    done=False
                    for ang in np.arange(0,360,30):
                        dx,dy=dist*np.cos(np.radians(ang)),dist*np.sin(np.radians(ang))
                        txt=ax.annotate(r.NAME_EN.upper(),(q.x,q.y),xytext=(dx,dy),textcoords='offset points',ha='center',va='center',fontsize=6.3,fontfamily='DejaVu Serif',color='#77776b',zorder=17,path_effects=[pe.withStroke(linewidth=1.8,foreground=STYLE['paper'])])
                        bb=txt.get_window_extent(renderer).expanded(1.05,1.1)
                        if not any(bb.overlaps(o) for o in occupied) and ax.bbox.contains(bb.x0,bb.y0) and ax.bbox.contains(bb.x1,bb.y1):
                            px,py=ax.transData.transform((q.x,q.y)); xx,yy=ax.transData.inverted().transform((px+dx*fig.dpi/72,py+dy*fig.dpi/72))
                            ax.plot([q.x,xx],[q.y,yy],color='#77776b',lw=.48,zorder=13); occupied.append(bb); placement['neighbors'].append(r.NAME_EN); done=True; break
                        txt.remove()
                    if done: break
        if not answer:
            for spine in ax.spines.values(): spine.set_color('#a9b1a8');spine.set_linewidth(.55)
            # Legend symbols use exactly the same marker styles and sizes as the map.
            handles=[Line2D([],[],marker='*',linestyle='none',color=STYLE['capital'],markeredgecolor=STYLE['paper'],markeredgewidth=.65,markersize=CAPITAL_SIZE,label='Capital'),
                     Line2D([],[],marker='o',linestyle='none',markerfacecolor='none',markeredgecolor=STYLE['capital'],markeredgewidth=.85,markersize=LARGEST_SIZE,label='Largest city'),
                     *[Line2D([],[],**city_kwargs(c),label=c[-1]) for c in CITY_CLASSES],
                     Line2D([],[],color=STYLE['road'],lw=.9,label='Principal road')]
            if mode=='dense': handles.append(Line2D([],[],color=STYLE['secondary'],lw=.6,label='Regional road'))
            fig.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,.012),ncol=len(handles),frameon=False,prop={'family':'DejaVu Serif','size':7.2},handletextpad=.25,columnspacing=.75,labelcolor='#46534c')
        # GeoPandas may populate CRS axis labels after plotting; hide both axes
        # without suppressing the decorative map-frame spines.
        ax.set_xlabel(''); ax.set_ylabel('')
        ax.xaxis.set_visible(False); ax.yaxis.set_visible(False)
        fig.canvas.draw()
        img=Image.fromarray(np.asarray(fig.canvas.buffer_rgba()).copy(),mode='RGBA')
        plt.close(fig)
        return img
    def save_placement(dest):
        placed={x['id'] for x in placement['physical']}
        placement['unplaced_neighbors']=sorted(set(placement['neighbor_requested'])-set(placement['neighbors']))
        placement['unplaced_requested']=sorted((inc|(selected or set()))-exc-placed)
        placement['omitted_candidates']=[dict(id=feature_id(k,n,g),name=n,kind=k,reason=omission_reasons.get(feature_id(k,n,g),'labels_disabled_or_not_evaluated')) for _,_,n,g,k in physical if feature_id(k,n,g) not in placed]
        atomic_write(dest,lambda p:p.write_text(json.dumps(placement,ensure_ascii=False,indent=2)))
    # Plan the reveal first: highlight only river geometries whose labels actually fit.
    # The front and reveal share the same linework; selection changes invalidate the base.
    overlay=draw('dense',True)
    placed_river_ids={r['id'] for r in placement['physical'] if r['kind']=='river'}
    study_rivers=[(n,g) for _,_,n,g,k in physical if k=='river' and feature_id(k,n,g) in placed_river_ids]
    placement['study_rivers']=[n for n,g in study_rivers] if STYLE['study_river_width']>0 else []
    if plan_only:
        save_placement(cache/'placement.json'); return placement
    # Reuse the exact rendered pixels for the reveal side; labels are a transparent overlay.
    key=hashlib.sha256(json.dumps({'manifest':meta,'style':STYLE,'sparse':sparse_rank,'dense':dense_rank,'renderer':sha(Path(__file__)),'extra_lines':[a['geometry'] for a in editorial.get('add_physical',[]) if a.get('draw_line')],'study_rivers':[(n,g.wkb_hex) for n,g in study_rivers],'city_markers':[(r.feature_id,float(r.POP_MAX),bool(r.capital),bool(r.largest),r.geometry.wkb_hex) for _,r in cities.iterrows()]},sort_keys=True).encode()).hexdigest()[:24]
    base_path=cache/f'base-{key}.png'
    base_hit=base_path.exists()
    if base_hit:
        with Image.open(base_path) as im: base=im.convert('RGBA')
    else:
        base=draw('dense'); atomic_write(base_path,lambda p:base.save(p,format='PNG',compress_level=3))
    base_done=time.perf_counter()
    atomic_write(out/f'{code}_dense_front.png',lambda p:shutil.copyfile(base_path,p))
    if overlay.size!=base.size: raise ValueError('Mismatched map canvases')
    save_placement(out/'placement.json')
    reveal=Image.alpha_composite(base,overlay)
    atomic_write(out/f'{code}_dense_back.png',lambda p:reveal.save(p,format='PNG',compress_level=3))
    stats={'country':code,'base_cache_hit':base_hit,'load_and_base_s':round(base_done-start,3),'render_total_s':round(time.perf_counter()-start,3),'dimensions':list(base.size),'cities':len(cities),'lake_polygons':len(hydro_lakes),'river_reaches':len(shown_hydro)}
    print(json.dumps(stats),flush=True)
    return stats
