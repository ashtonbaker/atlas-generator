"""Resolution-driven, cached elevation tiles. All coordinates use WGS84 tile keys."""
from contextlib import contextmanager
from functools import lru_cache
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import array_bounds
from rasterio.warp import reproject, Resampling, transform_bounds
from scipy.ndimage import gaussian_filter
from matplotlib.colors import to_rgb
from atlas_terrain import PALETTE

COVER = 'ESA-CCI-LULC-300m-P1Y-2022-v2.1.1.tif'
COVER_URL = 'https://data.naturalcapitalalliance.stanford.edu/download/global/esa_CCI/' + COVER
SOURCES = {'etopo15': 111320/240, 'glo90': 111320/1200, 'glo30': 111320/3600}
ETOPO = 'https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/15s/15s_surface_elev_gtif/'
MAX_WORK_CELLS = 10_000_000  # bound peak memory per rendering worker
MAX_TILES = 400  # guard against malformed/dispersed global frames


def terrain_plan(transform, h, w, oversampling=2.5):
    if not 1 <= oversampling <= 4:
        raise ValueError('terrain oversampling must be 1–4')
    pixel = float(min(abs(transform.a), abs(transform.e)))
    if not math.isfinite(pixel) or pixel <= 0:
        raise ValueError('Invalid projected pixel size')
    target = pixel / oversampling
    source = next((name for name, spacing in SOURCES.items() if spacing <= target), 'glo30')
    ratio = min(oversampling, max(1., math.sqrt(MAX_WORK_CELLS/(h*w))))
    # Use a bounded working grid; this does not change the requested source.
    hh, ww = max(h, int(h*ratio)), max(w, int(w*ratio))
    return dict(ground_m_per_pixel=pixel, target_dem_m=target, requested_source=source,
                nominal_dem_m=SOURCES[source], requested_oversampling=oversampling,
                working_shape=[hh,ww], working_oversampling=min(hh/h,ww/w),
                target_met=SOURCES[source] <= target)


def geographic_parts(transform, crs, h, w):
    # GDAL reports right < left for an antimeridian-crossing geographic bbox.
    west,south,east,north = transform_bounds(crs,'EPSG:4326',*array_bounds(h,w,transform),densify_pts=41)
    south=max(-90.,south-.005); north=min(90.,north+.005)
    if not all(math.isfinite(x) for x in (west,south,east,north)) or north<=south:
        raise ValueError('Invalid inverse-projected terrain bounds')
    if east < west:
        return [(max(-180.,west-.005),south,180.,north),(-180.,south,min(180.,east+.005),north)]
    return [(max(-180.,west-.005),south,min(180.,east+.005),north)]


def tiles(parts, step):
    # Return tile SOUTHWEST corners. ETOPO's filename instead uses NW.
    return sorted({(lat,lon) for west,south,east,north in parts
        for lat in range(max(-90,math.floor(south/step)*step),min(90,math.ceil(north/step)*step),step)
        for lon in range(max(-180,math.floor(west/step)*step),min(180,math.ceil(east/step)*step),step)})


def coord(v,n,pos,neg): return f'{pos if v>=0 else neg}{abs(v):0{n}d}'
def cop_stem(source,lat,lon):
    return f'Copernicus_DSM_COG_{30 if source=="glo90" else 10}_{coord(lat,2,"N","S")}_00_{coord(lon,3,"E","W")}_00_DEM'
def etopo_name(lat,lon):
    return f'ETOPO_2022_v1_15s_{coord(lat+15,2,"N","S")}{coord(lon,3,"E","W")}_surface.tif'


@contextmanager
def file_lock(path):
    # POSIX locks automatically release on exit/crash. Windows may duplicate a
    # request, but unique temp files and atomic rename still protect the cache.
    try: import fcntl
    except ImportError: fcntl=None
    with path.open('a+b') as f:
        if fcntl: fcntl.flock(f,fcntl.LOCK_EX)
        try: yield
        finally:
            if fcntl: fcntl.flock(f,fcntl.LOCK_UN)


def acquire(url,dest,offline=False,validate=None):
    if dest.is_file(): return dest
    if offline: return None
    dest.parent.mkdir(parents=True,exist_ok=True)
    with file_lock(dest.with_name(dest.name+'.lock')):
        if dest.is_file(): return dest
        fd,temp=tempfile.mkstemp(dir=dest.parent,suffix='.partial'); os.close(fd); temp=Path(temp)
        try:
            print('Downloading terrain:',dest.name,flush=True)
            with urlopen(Request(url,headers={'User-Agent':'atlas-generator/0.2'}),timeout=45) as src,temp.open('wb') as out:
                shutil.copyfileobj(src,out,length=1024*1024)
            if validate: validate(temp)
            temp.replace(dest)
        finally: temp.unlink(missing_ok=True)
    return dest


def validate_raster(path):
    with rasterio.open(path) as src:
        if not src.crs or not src.count: raise ValueError(f'Invalid DEM/land cover: {path}')
        src.read(1,window=rasterio.windows.Window(0,0,1,1))


@lru_cache(maxsize=8)
def zip_tiles(root):
    result={}; archive=Path(root)/'COP90_50tiles.zip'
    if archive.is_file():
        with ZipFile(archive) as z:
            for member in z.namelist():
                m=re.search(r'([NS])(\d+)_00_([EW])(\d+)_00_DEM\.tif$',member)
                if m: result[(int(m[2])*(1 if m[1]=='N' else -1),int(m[4])*(1 if m[3]=='E' else -1))]=f'zip://{archive.resolve()}!{member}'
    return result


@lru_cache(maxsize=16)
def cop_index(root,source,offline):
    bucket=f'https://copernicus-dem-{90 if source=="glo90" else 30}m.s3.amazonaws.com/'
    def validate(p):
        if not re.search(r'Copernicus_DSM_COG_\d+_[NS]\d+_00_[EW]\d+_00_DEM',p.read_text()): raise ValueError('Unrecognized Copernicus tile index')
    p=acquire(bucket+'tileList.txt',Path(root)/'dem'/source/'tileList.txt',offline,validate)
    if p is None: return None
    return set(re.findall(r'Copernicus_DSM_COG_\d+_[NS]\d+_00_[EW]\d+_00_DEM',p.read_text()))


def tile_path(root,source,lat,lon,offline=False):
    folder=Path(root)/'dem'/source
    if source=='etopo15':
        name=etopo_name(lat,lon); return acquire(ETOPO+name,folder/name,offline,validate_raster)
    if source=='glo90' and (lat,lon) in zip_tiles(str(root)): return zip_tiles(str(root))[(lat,lon)]
    stem=cop_stem(source,lat,lon); dest=folder/(stem+'.tif')
    if dest.is_file(): return dest
    if offline: return None
    index=cop_index(str(root),source,offline)
    if stem not in index: return None  # ocean or unavailable public GLO-30 tile
    bucket=f'https://copernicus-dem-{90 if source=="glo90" else 30}m.s3.amazonaws.com/'
    return acquire(bucket+stem+'/'+stem+'.tif',dest,offline,validate_raster)


def warp_tile(path,dest,transform,crs,only_missing=False):
    """Read only the tile's projected destination window; merge valid samples."""
    with rasterio.open(path) as src:
        x0,y0,x1,y1=transform_bounds(src.crs,crs,*src.bounds,densify_pts=21)
        if not all(math.isfinite(x) for x in (x0,y0,x1,y1)): return False
        c0=max(0,math.floor((x0-transform.c)/transform.a)-2); c1=min(dest.shape[1],math.ceil((x1-transform.c)/transform.a)+2)
        r0=max(0,math.floor((transform.f-y1)/-transform.e)-2); r1=min(dest.shape[0],math.ceil((transform.f-y0)/-transform.e)+2)
        if c1<=c0 or r1<=r0: return False
        view=dest[r0:r1,c0:c1]
        if only_missing and np.all(np.isfinite(view)): return False
        tmp=np.full(view.shape,np.nan,np.float32)
        # Average when reducing a source grid; interpolate when increasing it.
        src_spacing=max(abs(src.transform.a),abs(src.transform.e))
        if src.crs.is_geographic: src_spacing=abs(src.transform.e)*111320  # latitude spacing is conservative for these products
        reproject(rasterio.band(src,1),tmp,dst_transform=transform*rasterio.Affine.translation(c0,r0),dst_crs=crs,dst_nodata=np.nan,
                  resampling=Resampling.average if abs(transform.a)>=src_spacing else Resampling.bilinear,warp_mem_limit=32)
        valid=np.isfinite(tmp)
        if only_missing: valid &= ~np.isfinite(view)
        view[valid]=tmp[valid]
        return bool(valid.any())


def reduce_grid(arr,shape,transform,crs,final_transform):
    out=np.empty(shape,np.float32)
    reproject(arr,out,src_transform=transform,src_crs=crs,dst_transform=final_transform,dst_crs=crs,resampling=Resampling.average,warp_mem_limit=32)
    return out


def hillshade(dem,transform):
    shade=np.zeros(dem.shape,np.float32)
    for sigma,scale in ((.48,.74),(3.,.26)):
        sm=gaussian_filter(dem,sigma); gy,gx=np.gradient(sm,abs(transform.e),abs(transform.a)); del sm
        gy *= -1
        norm=np.sqrt(1+gx*gx+gy*gy); illum=np.zeros(dem.shape,np.float32)
        el=math.radians(42)
        for az,weight in ((315,.58),(270,.18),(0,.16),(45,.08)):
            a=math.radians(az); illum += weight*(math.sin(el)-math.cos(el)*(gx*math.sin(a)+gy*math.cos(a)))/norm
        shade += scale*(illum-math.sin(el))
    return np.clip(shade*1.52,-.48,.28)


def adaptive_terrain(root,transform,crs,h,w,land_geometries,oversampling=2.5,offline=False):
    """Return (RGB or None, diagnostics). Missing land never silently becomes sea level."""
    root=Path(root); info=terrain_plan(transform,h,w,oversampling); info.update(sources={},warnings=[],retry=False)
    cover=root/COVER
    if not cover.is_file():
        info.update(status='fallback',retry=not offline,target_met=False); info['warnings'].append('Global ESA land cover missing'); return None,info
    hh,ww=info['working_shape']; work=transform*rasterio.Affine.scale(w/ww,h/hh)
    try:
        parts=geographic_parts(transform,crs,h,w); info['geographic_bounds']=parts
        requested=info['requested_source']; step=15 if requested=='etopo15' else 1
        keys=tiles(parts,step)
        if len(keys)>MAX_TILES:
            info['warnings'].append(f'Terrain tile limit exceeded ({len(keys)}); using ETOPO'); requested='etopo15'; keys=tiles(parts,15)
        dem=np.full((hh,ww),np.nan,np.float32)
        land=rasterize(((g,1) for g in land_geometries if not g.is_empty),out_shape=(hh,ww),transform=work,fill=0,dtype='uint8').astype(bool)
        def add(source,lat,lon,missing=False):
            path=tile_path(root,source,lat,lon,offline)
            if path is not None and warp_tile(path,dem,work,crs,missing):
                info['sources'][source]=info['sources'].get(source,0)+1
                return True
            return False
        for lat,lon in keys:
            if not add(requested,lat,lon) and requested=='glo30': add('glo90',lat,lon)
        # Public Copernicus has no ocean-only tiles. Fall back to ETOPO only if
        # land in the actual projected frame remains uncovered (not just ocean).
        if requested!='etopo15' and np.any(land & ~np.isfinite(dem)):
            for lat,lon in tiles(parts,15): add('etopo15',lat,lon,True)
        missing=land & ~np.isfinite(dem)
        fraction=float(missing.sum()/max(1,land.sum())); info['missing_land_fraction']=fraction
        if fraction>0.001 or not info['sources']:
            info.update(status='fallback',retry=not offline,target_met=False); info['warnings'].append(f'Insufficient DEM land coverage ({fraction:.2%} missing)'); return None,info
        if fraction: info['warnings'].append(f'Filled {fraction:.3%} unmatched coastal/land cells at sea level')
        dem[~np.isfinite(dem)]=0; dem[~land & (dem<0)]=0
        shade=reduce_grid(hillshade(dem,work),(h,w),work,crs,transform)
        elevation=reduce_grid(dem,(h,w),work,crs,transform); del dem,land,missing
        with rasterio.open(cover) as src:
            classes=np.zeros((h,w),np.uint8)
            reproject(rasterio.band(src,1),classes,dst_transform=transform,dst_crs=crs,resampling=Resampling.nearest,warp_mem_limit=32)
        lut=np.tile(np.array(to_rgb(PALETTE[0]),dtype=np.float32),(256,1))
        for k,v in PALETTE.items(): lut[k]=to_rgb(v)
        rgb=gaussian_filter(lut[classes],sigma=(1.4,1.4,0))
        high=np.clip((elevation-1800)/1700,0,1)*.23
        rgb=rgb*(1-high[...,None])+np.array(to_rgb('#dcd3c3'),np.float32)*high[...,None]
        rgb=np.where(shade[...,None]<0,rgb*(1+shade[...,None]*.73),rgb+(1-rgb)*shade[...,None]*.85)
        rgb[classes==210]=to_rgb(PALETTE[210])
        info['status']='adaptive'; info['actual_coarsest_dem_m']=max(SOURCES[s] for s in info['sources'])
        info['target_met']=info['actual_coarsest_dem_m']<=info['target_dem_m']
        if not info['target_met']: info['warnings'].append('Available elevation data do not meet target spacing throughout the map')
        return np.clip(rgb,0,1),info
    except (OSError,ValueError,RuntimeError) as exc:
        info.update(status='fallback',retry=not offline,target_met=False); info['warnings'].append(f'{type(exc).__name__}: {exc}'); return None,info
