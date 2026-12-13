"""Offline regression tests: no downloaded geographic data required."""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

import geopandas as gpd
import numpy as np
from shapely.geometry import Point, LineString, box, mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'pipeline'), str(ROOT / 'scripts')]
from atlas_pipeline import (STYLE, atomic_write, encode_table, decode_table,
                            feature_id, write_assets, load_assets, render_cached)
from editorial import apply_editorial
from download_atlas_overture import local_rows, write


class AtlasTests(unittest.TestCase):
    def test_geometry_roundtrip(self):
        gdf = gpd.GeoDataFrame({'name': ['A']}, geometry=[Point(1, 2)], crs=4326)
        decoded = decode_table(encode_table(gdf, ['name']), 4326)
        self.assertEqual(decoded.name.tolist(), ['A'])
        self.assertTrue(decoded.geometry.iloc[0].equals(Point(1, 2)))
        self.assertEqual(decoded.crs.to_epsg(), 4326)
        self.assertEqual(feature_id('land', 'A', Point(1, 2)), feature_id('land', 'A', decoded.geometry.iloc[0]))

    def test_atomic_failure_preserves_original(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / 'file'
            dest.write_text('original')
            def fail(path):
                path.write_text('partial')
                raise RuntimeError('test')
            with self.assertRaises(RuntimeError):
                atomic_write(dest, fail)
            self.assertEqual(dest.read_text(), 'original')
            self.assertEqual(len(list(Path(d).iterdir())), 1)

    def test_local_overture_filter(self):
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d)/'in.gz', Path(d)/'out.gz'
            def feature(name, subtype):
                return {'type':'Feature','id':str(name), 'geometry':mapping(LineString([(0,0),(1,1)])), 'properties':{'names':{'primary':name},'subtype':subtype}}
            rows = [feature('Aare','river'), feature('','river'), feature('Minor','stream')]
            with gzip.open(src,'wt') as f:
                f.write('{"type":"FeatureCollection","features":[\n'+',\n'.join(map(json.dumps,rows))+'\n]}\n')
            self.assertEqual(write(local_rows(src, ('river',)), dest), {'river':1})
            with gzip.open(dest,'rt') as f:
                self.assertEqual(json.load(f)['features'][0]['id'], 'Aare')

    def test_synthetic_render_and_river_cache(self):
        # All geometries in a fictitious projected map; not a real country.
        with tempfile.TemporaryDirectory() as d:
            cache=Path(d)/'cache'; cache.mkdir(); out=Path(d)/'maps'
            crs='EPSG:3857'; bounds=[0,0,100000,80000]; h,w=80,100
            def table(geoms, **cols):
                return gpd.GeoDataFrame(cols, geometry=geoms, crs=crs)
            empty=table([]); line=LineString([(12000,24000),(35000,33000),(65000,36000),(90000,51000)])
            city=table([Point(30000,60000)],display=['Example'], POP_MAX=[100000],capital=[True],largest=[True],LATITUDE=[.5],LONGITUDE=[.3],feature_id=['city:1'],auto_selected=[True])
            tables={k:(empty,[]) for k in ['urban','coast','borders','target_borders','roads','hydro_lakes','lakes','shown_rivers','neighbors']}
            tables['shown_hydro']=(table([line],DIS_AV_CMS=[50],ORD_STRA=[5]),['DIS_AV_CMS','ORD_STRA'])
            tables['cities']=(city,['display','POP_MAX','capital','largest','LATITUDE','LONGITUDE'])
            tables['city_candidates']=(city,list(city.columns.drop('geometry')))
            physical=[(0,1,'Example River',line,'river')]; rid=feature_id('river','Example River',line)
            mask=np.ones((h,w),dtype=bool); zero=np.zeros((h,w),dtype=bool)
            write_assets(cache,dict(code='TST',name='Test',width=w,height=h,bounds=bounds,crs=crs),tables,physical,box(-1,-1,0,0),np.ones((h,w,3))*.8,mask,mask,zero,np.zeros((h,w),dtype=np.uint8))
            plan=dict(city_ids=['city:1'],physical_include=[rid],physical_exclude=[],physical_selected=[rid],label_limits={'river':5,'lake':5,'land':5,'marine':5})
            (cache/'selection.json').write_text(json.dumps(plan))
            first=render_cached(cache,out)
            from PIL import Image
            with Image.open(out/'TST_dense_front.png') as f, Image.open(out/'TST_dense_back.png') as b:
                self.assertEqual(f.size,b.size)
                original=np.array(f); self.assertTrue(np.any(original!=np.array(b)))
            self.assertEqual(json.loads((out/'placement.json').read_text())['study_rivers'], ['Example River'])
            self.assertFalse(first['base_cache_hit'])
            self.assertTrue(render_cached(cache,out)['base_cache_hit'])
            render_cached(cache,out,style={'study_river_width':0})
            with Image.open(out/'TST_dense_front.png') as f:
                self.assertTrue(np.any(original!=np.array(f)))
            self.assertEqual(json.loads((out/'placement.json').read_text())['study_rivers'], [])
            with (cache/'vectors.json.gz').open('ab') as f: f.write(b'corruption')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                load_assets(cache)

if __name__=='__main__': unittest.main()
