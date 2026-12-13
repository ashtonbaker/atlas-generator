#!/usr/bin/env python3
"""Build one country's projected vector and raster cache. Re-run to change extent or selection."""
import argparse
from pathlib import Path
from atlas_pipeline import preprocess

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--country',required=True)
    p.add_argument('--name',required=True)
    p.add_argument('--cache-dir',type=Path,required=True,help='Root directory; country code appended')
    p.add_argument('--cities',type=int,default=15)
    p.add_argument('--width',type=int,default=1600,help='Terrain raster width; figure exports at 1600px')
    p.add_argument('--ghsl',type=Path); p.add_argument('--unloc',type=int)
    p.add_argument('--hydrolakes',type=Path); p.add_argument('--hydrorivers',type=Path)
    p.add_argument('--dem-zip',type=Path); p.add_argument('--landcover',type=Path)
    a=p.parse_args()
    preprocess(a.data,a.country,a.name,a.cache_dir/a.country,max_cities=a.cities,width=a.width,dem_zip=a.dem_zip,landcover=a.landcover,ghsl=a.ghsl,unloc=a.unloc,hydrolakes=a.hydrolakes,hydrorivers=a.hydrorivers)
if __name__=='__main__': main()
