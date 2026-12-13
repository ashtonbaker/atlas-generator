#!/usr/bin/env python3
"""Download a regional COP90 mosaic and crop ESA CCI land cover. Run locally."""
import argparse, math, zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
import rasterio
from rasterio.merge import merge
from rasterio.windows import from_bounds, Window
from rasterio.warp import transform_bounds

DEM_ROOT = 'https://opentopography.s3.sdsc.edu/raster/COP90/COP90_hh/'
LC_URL = 'https://data.naturalcapitalalliance.stanford.edu/download/global/esa_CCI/ESA-CCI-LULC-300m-P1Y-2022-v2.1.1.tif'

def download_tile(task):
    url, dest = task
    if dest.exists():
        try:
            with rasterio.open(dest) as src: src.read(1, window=Window(0,0,1,1))
            return dest
        except Exception: dest.unlink()
    temp = dest.with_suffix('.part')
    with requests.get(url, stream=True, timeout=(15,120)) as r:
        if r.status_code == 404:
            print('Not found:', dest.name, flush=True); return None
        r.raise_for_status()
        with temp.open('wb') as f:
            for block in r.iter_content(1024*1024): f.write(block)
    with rasterio.open(temp) as src: src.read(1, window=Window(0,0,1,1))
    temp.replace(dest)
    print('Downloaded:', dest.name, flush=True)
    return dest

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bbox', nargs=4,type=float,default=[5.5,45.5,11.0,48.5],metavar=('WEST','SOUTH','EAST','NORTH'))
    parser.add_argument('--out',type=Path,default=Path('swiss_terrain'))
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--skip-dem',action='store_true')
    parser.add_argument('--skip-landcover',action='store_true')
    args=parser.parse_args(); west,south,east,north=args.bbox
    if not (-180<=west<east<=180 and -90<=south<north<=90): parser.error('Invalid bbox or antimeridian crossing')
    out=args.out; tiles=out/'tiles'; tiles.mkdir(parents=True,exist_ok=True)
    outputs=[]
    if not args.skip_dem:
        tasks=[]
        for lat in range(math.floor(south),math.ceil(north)):
            for lon in range(math.floor(west),math.ceil(east)):
                name=f'Copernicus_DSM_30_{"N" if lat>=0 else "S"}{abs(lat):02d}_00_{"E" if lon>=0 else "W"}{abs(lon):03d}_00_DEM.tif'
                tasks.append((DEM_ROOT+name,tiles/name))
        print(f'Fetching {len(tasks)} DEM tiles')
        with ThreadPoolExecutor(max_workers=args.workers) as pool: files=list(pool.map(download_tile,tasks))
        if not any(files): raise RuntimeError('No DEM tiles returned')
        if any(f is None for f in files): print('WARNING: missing tiles; inspect coverage before use')
        dest=out/'copernicus90.tif'
        # Rasterio merge writes directly to disk; avoids constructing the full array in RAM.
        merge([str(f) for f in files if f],bounds=tuple(args.bbox),dst_path=dest,dst_kwds={'compress':'deflate','predictor':1,'tiled':True,'BIGTIFF':'IF_SAFER'},mem_limit=128)
        outputs.append(dest)
        with zipfile.ZipFile(out/'cop90_tiles.zip','w',compression=zipfile.ZIP_STORED) as z:
            for f in files:
                if f is not None: z.write(f,f.name)
        print('Renderer DEM input:',out/'cop90_tiles.zip')
    if not args.skip_landcover:
        dest=out/'esa_cci_2022.tif'
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_HTTP_TIMEOUT='120',GDAL_HTTP_CONNECTTIMEOUT='20'):
            with rasterio.open('/vsicurl/'+LC_URL) as src:
                bounds=transform_bounds('EPSG:4326',src.crs,*args.bbox,densify_pts=21)
                win=from_bounds(*bounds,transform=src.transform)
                # Round outward to preserve all requested coverage.
                c,r=math.floor(win.col_off),math.floor(win.row_off)
                win=Window(c,r,math.ceil(win.col_off+win.width)-c,math.ceil(win.row_off+win.height)-r).intersection(Window(0,0,src.width,src.height))
                data=src.read(window=win)
                profile=src.profile.copy(); profile.update(width=data.shape[2],height=data.shape[1],transform=src.window_transform(win),compress='deflate',tiled=True,blockxsize=256,blockysize=256)
                with rasterio.open(dest,'w',**profile) as dst:
                    dst.write(data)
                    try: dst.write_colormap(1,src.colormap(1))
                    except ValueError: pass
                    dst.update_tags(**src.tags())
        outputs.append(dest)
    if not outputs: parser.error('Nothing selected')
    with zipfile.ZipFile(out/'swiss_terrain.zip','w',compression=zipfile.ZIP_STORED) as z:
        for f in outputs: z.write(f,f.name)
    print('Upload:',out/'swiss_terrain.zip')
if __name__=='__main__': main()
