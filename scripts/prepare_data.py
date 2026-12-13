#!/usr/bin/env python3
"""Organize atlas inputs, optionally download missing public source archives."""
import argparse
import csv
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from data_paths import hydro_layer
import pyogrio
import rasterio

NE = 'https://naturalearth.s3.amazonaws.com/'
GHSL = 'GHS_WUP_MTUC_GLOBE_R2025A_V1_1_statistics.zip'
GHSL_URL = 'https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_WUP_MTUC_GLOBE_R2025A/V1-1/' + GHSL
PHYSICAL = ('land', 'lakes', 'rivers_lake_centerlines', 'coastline', 'geography_regions_polys', 'geography_marine_polys', 'geography_regions_elevation_points', 'bathymetry_K_200', 'bathymetry_J_1000', 'bathymetry_I_2000', 'bathymetry_H_3000')
CULTURAL = ('admin_0_countries', 'admin_0_boundary_lines_land', 'urban_areas', 'roads', 'populated_places')
HYDRO = [('hydrolakes', 'HydroLAKES_polys_v10.gdb', 'https://data.hydrosheds.org/file/hydrolakes/HydroLAKES_polys_v10.gdb.zip', ['Lake_name','Lake_area']), ('hydrorivers', 'HydroRIVERS_v10.gdb', 'https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10.gdb.zip', ['DIS_AV_CMS','ORD_STRA'])]
COVER = 'ESA-CCI-LULC-300m-P1Y-2022-v2.1.1.tif'
COVER_URL = 'https://data.naturalcapitalalliance.stanford.edu/download/global/esa_CCI/' + COVER


def fetch(url, dest):
    """Stream to temporary path; never overwrite an existing download."""
    if dest.exists():
        return dest
    temp = dest.with_name(dest.name + '.partial')
    print(f'Downloading {dest.name} from {url}', flush=True)
    with urlopen(Request(url, headers={'User-Agent':'atlas-generator/0.1'}), timeout=120) as src, temp.open('wb') as out:
        shutil.copyfileobj(src, out, length=1024*1024)
    if dest.suffix == '.zip' and not zipfile.is_zipfile(temp):
        raise ValueError(f'{url} did not return a valid ZIP')
    temp.replace(dest)
    return dest


def extract_flat(archive, dest, suffixes):
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            name = Path(member.filename).name
            if member.is_dir() or name.startswith('.') or Path(name).suffix.lower() not in suffixes:
                continue
            target = dest / name
            if target.exists():
                continue
            temp = target.with_name(name + '.partial')
            with z.open(member) as src, temp.open('wb') as out:
                shutil.copyfileobj(src, out)
            temp.replace(target)


def extract_gdb(archive, dest, fields):
    """Find the actual FileGDB in a possibly nested archive without extracting unrelated files."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=dest.parent) as td:
        folder = Path(td) / dest.name
        folder.mkdir()
        entries = [m for m in z.infolist() if not m.is_dir() and any(p.lower().endswith('.gdb') for p in Path(m.filename).parts[:-1]) and '__MACOSX' not in Path(m.filename).parts]
        if not entries:
            raise ValueError(f'No FileGDB files in {archive}')
        for m in entries:
            target = folder / Path(m.filename).name
            if target.exists():
                raise ValueError(f'Duplicate FileGDB filename in {archive}: {target.name}')
            with z.open(m) as src, target.open('wb') as out:
                shutil.copyfileobj(src, out)
        hydro_layer(folder, fields)
        folder.rename(dest)


def prepare(root, download=False, swiss_terrain=False):
    root = root.resolve(); root.mkdir(parents=True, exist_ok=True)
    ne = root / 'ne_data'; ne.mkdir(exist_ok=True)
    errors = []
    def check(label, fn):
        try:
            result = fn(); print(f'OK {label}: {result}', flush=True)
        except Exception as exc:
            errors.append(f'{label}: {exc}'); print(f'ERROR {errors[-1]}', flush=True)
    def vectors():
        for archive in sorted(root.glob('ne_10m_*.zip')) + ([root/'10m_physical.zip'] if (root/'10m_physical.zip').exists() else []):
            extract_flat(archive, ne, {'.shp','.shx','.dbf','.prj','.cpg'})
        for category, names in [('physical', PHYSICAL), ('cultural', CULTURAL)]:
            for name in names:
                stem = 'ne_10m_' + name
                def one():
                    shp = ne/(stem+'.shp')
                    if not all(shp.with_suffix(ext).is_file() for ext in ('.shp','.shx','.dbf','.prj')):
                        archive = root/(stem+'.zip')
                        if download: fetch(NE+'10m_'+category+'/'+archive.name, archive)
                        if archive.exists(): extract_flat(archive, ne, {'.shp','.shx','.dbf','.prj','.cpg'})
                    info = pyogrio.read_info(shp)
                    if not info['crs']: raise ValueError('Missing CRS')
                    return info['geometry_type']
                check(stem, one)
    vectors()
    def raster():
        tif = ne/'NE1_HR_LC_SR.tif'; archive = root/'NE1_HR_LC_SR.zip'
        if not tif.exists():
            if download: fetch(NE+'10m_raster/'+archive.name, archive)
            extract_flat(archive, ne, {'.tif','.tfw','.prj'})
        with rasterio.open(tif) as src:
            if src.count < 3 or not src.crs: raise ValueError('Expected georeferenced RGB raster')
            return f'{src.width} × {src.height}'
    check('Natural Earth terrain', raster)
    for group, name, url, fields in HYDRO:
        def hydro():
            dest = root/'hydro_data'/group/name
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                candidates = sorted(p for p in root.rglob(name) if p.is_dir() and p != dest)
                # Prefer the actual geodatabase over any outer wrapper.
                actual = [p for p in candidates if any(p.glob('*.gdbtable'))]
                if len(actual) > 1: raise ValueError(f'Multiple geodatabases: {actual}')
                if actual:
                    hydro_layer(actual[0], fields)
                    shutil.move(str(actual[0]), str(dest))
                elif candidates:
                    raise ValueError(f'Found directory but no .gdbtable files: {candidates}')
                else:
                    archive = root/(name+'.zip')
                    if download: fetch(url, archive)
                    extract_gdb(archive, dest, fields)
            path, layer = hydro_layer(dest, fields)
            return f'{path} ({layer})'
        check(group, hydro)
    def population():
        dest = root/'ghsl_urban_centres_2025.csv'; archive = root/GHSL
        if not dest.exists():
            if download: fetch(GHSL_URL, archive)
            if not archive.exists(): raise FileNotFoundError(archive)
            tmp = dest.with_name(dest.name+'.partial')
            subprocess.run([sys.executable, str(Path(__file__).with_name('extract_ghsl_2025.py')), str(archive), str(tmp)], check=True)
            tmp.replace(dest)
        with dest.open(newline='', encoding='utf-8') as f:
            rows = csv.DictReader(f)
            if not {'UCname','UNLocID','POP','Lat','Lon','CapitalFlag','Year'}.issubset(rows.fieldnames or []): raise ValueError('Unexpected population CSV schema')
            count = sum(row['Year']=='2025' for row in rows)
            if count != 12140: raise ValueError(f'Expected 12,140 reference-year rows for GHSL R2025A v1.1; got {count}')
        return f'{count:,} records'
    check('GHSL population', population)
    if swiss_terrain:
        def dem():
            dest = root/'COP90_50tiles.zip'
            if not dest.exists() and download:
                work = root/'swiss_terrain'
                subprocess.run([sys.executable,str(Path(__file__).with_name('download_swiss_terrain.py')),'--bbox','3','44','13','49','--out',str(work),'--skip-landcover'],check=True)
                shutil.move(str(work/'cop90_tiles.zip'), str(dest))
            with zipfile.ZipFile(dest) as z:
                count = sum(Path(n).name.startswith('Copernicus_DSM_30_') and n.endswith('_DEM.tif') for n in z.namelist())
                if not count: raise ValueError('No original COP90 tiles')
            return f'{count} tiles; geographic coverage checked during rendering'
        check('Swiss DEM', dem)
    if download or swiss_terrain or (root/COVER).exists():
        def cover():
            dest=root/COVER
            if download: fetch(COVER_URL,dest)
            with rasterio.open(dest) as src:
                if not src.crs: raise ValueError('Missing CRS')
                return f'{src.width} × {src.height}'
        check('Global ESA land cover',cover)
    if errors:
        raise SystemExit(f'{len(errors)} input checks failed; see messages above. Existing raw archives were preserved.')
    print('All requested input checks passed.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', type=Path, default=Path('data'))
    p.add_argument('--download', action='store_true', help='Fetch missing core datasets; several GB on fresh setup. Use implies acceptance of source data terms; see docs/SOURCES.md.')
    p.add_argument('--swiss-terrain', action='store_true', help='Also prepare the optional high-resolution Swiss terrain inputs')
    a=p.parse_args(); prepare(a.data,a.download,a.swiss_terrain)

if __name__=='__main__': main()
