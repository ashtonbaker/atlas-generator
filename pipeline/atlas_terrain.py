import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling
from rasterio.merge import merge
from rasterio.windows import from_bounds
from scipy.ndimage import gaussian_filter
from matplotlib.colors import to_rgb
from pathlib import Path
from zipfile import ZipFile
from contextlib import ExitStack
import re
# ESA CCI class palette, based on supplied GeoTIFF metadata
PALETTE={0:'#e5dfcf',10:'#dedbb3',11:'#dedbb3',12:'#c5c7a2',20:'#d4d7ad',30:'#d0d2aa',40:'#bdc7a3',50:'#90ae8a',60:'#9ab18c',61:'#8eaa82',62:'#a7ba96',70:'#8ca88c',71:'#829e84',72:'#a6b89a',80:'#a0b098',81:'#92a58c',82:'#afbd9f',90:'#92ab88',100:'#aebc97',110:'#c3c9a5',120:'#c6c4a5',121:'#c6c4a5',122:'#c6c4a5',130:'#cbd0ab',140:'#c5c8b1',150:'#d3c8b0',151:'#c8c8ac',152:'#d0c7ab',153:'#d7ccb7',160:'#a5b89d',170:'#a0b9aa',180:'#b5c4aa',190:'#c1ada1',200:'#d5c9b9',201:'#cec7b9',202:'#d9c8b1',210:'#b7d4df',220:'#f3f5ef'}
def terrain(dem_zip,landcover,bb,transform,crs,h,w,strength=1.0):
    with ZipFile(dem_zip) as z, ExitStack() as stack:
        names=[]
        for n in z.namelist():
            m=re.search(r'([NS])(\d+)_00_([EW])(\d+)_00_DEM\.tif$',n)
            if not m: continue
            lat=int(m[2])*(1 if m[1]=='N' else -1); lon=int(m[4])*(1 if m[3]=='E' else -1)
            if lon+1>=bb[0] and lon<=bb[2] and lat+1>=bb[1] and lat<=bb[3]: names.append(n)
        sources=[stack.enter_context(rasterio.open(f'zip://{Path(dem_zip).resolve()}!{n}')) for n in names]
        mosaic,mt=merge(sources,bounds=bb,res=1/1200,dtype='float32',nodata=np.nan)
        dem=np.full((h,w),np.nan,np.float32)
        reproject(mosaic[0],dem,src_transform=mt,src_crs=sources[0].crs,src_nodata=np.nan,dst_transform=transform,dst_crs=crs,dst_nodata=np.nan,resampling=Resampling.average)
    if np.any(~np.isfinite(dem)): raise ValueError('DEM coverage incomplete for map frame')
    with rasterio.open(landcover) as src:
        win=from_bounds(*bb,transform=src.transform).round_offsets().round_lengths(); lc=src.read(1,window=win); classes=np.zeros((h,w),np.uint8)
        reproject(lc,classes,src_transform=src.window_transform(win),src_crs=src.crs,dst_transform=transform,dst_crs=crs,resampling=Resampling.nearest)
    lut=np.tile(np.array(to_rgb(PALETTE[0])),(256,1))
    for k,v in PALETTE.items(): lut[k]=to_rgb(v)
    rgb=gaussian_filter(lut[classes],sigma=(1.4,1.4,0))
    high=np.clip((dem-1800)/1700,0,1)*.23
    rgb=rgb*(1-high[...,None])+np.array(to_rgb('#dcd3c3'))*high[...,None]
    def illumination(sigma):
        sm=gaussian_filter(dem,sigma); gy,gx=np.gradient(sm,abs(transform.e),transform.a); gy=-gy
        norm=np.sqrt(1+gx*gx+gy*gy); lights=[]
        for az,weight in [(315,.58),(270,.18),(0,.16),(45,.08)]:
            a=np.deg2rad(az); el=np.deg2rad(42)
            lights.append(weight*(np.sin(el)-np.cos(el)*(gx*np.sin(a)+gy*np.cos(a)))/norm)
        return sum(lights)-np.sin(np.deg2rad(42))
    shade=np.clip((.74*illumination(.48)+.26*illumination(3.0))*1.52*strength,-.48,.28)
    rgb=np.where(shade[...,None]<0,rgb*(1+shade[...,None]*.73),rgb+(1-rgb)*shade[...,None]*.85)
    print(f'DEM: {len(names)} tiles; elevation {dem.min():.0f}–{dem.max():.0f} m; {len(np.unique(classes))} land-cover classes',flush=True)
    rgb[classes==210]=to_rgb(PALETTE[210])
    return np.clip(rgb,0,1)
