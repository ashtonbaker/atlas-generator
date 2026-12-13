"""Offline tests for the global terrain planner and tile pipeline."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import rasterio
from rasterio.transform import from_bounds,from_origin
from shapely.geometry import box
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from adaptive_terrain import (terrain_plan,tiles,etopo_name,cop_stem,warp_tile,
                              adaptive_terrain,COVER,hillshade,MAX_WORK_CELLS)

class TerrainTests(unittest.TestCase):
    def test_resolution_and_memory_budget(self):
        for pixel,source in [(4000,'etopo15'),(1200,'etopo15'),(250,'glo90'),(80,'glo30'),(5,'glo30')]:
            p=terrain_plan(from_origin(0,0,pixel,pixel),1600,1600)
            self.assertEqual(p['requested_source'],source)
            self.assertAlmostEqual(p['target_dem_m'],pixel/2.5)
            self.assertLessEqual(np.prod(p['working_shape']),MAX_WORK_CELLS)
        self.assertFalse(p['target_met'])
    def test_tile_names_and_dateline_split(self):
        self.assertEqual(tiles([(179.5,-1,180,0),(-180,-1,-179.5,0)],1),[(-1,-180),(-1,179)])
        self.assertEqual(etopo_name(45,-45),'ETOPO_2022_v1_15s_N60W045_surface.tif')
        self.assertEqual(cop_stem('glo90',46,7),'Copernicus_DSM_COG_30_N46_00_E007_00_DEM')
        self.assertEqual(cop_stem('glo30',-1,-5),'Copernicus_DSM_COG_10_S01_00_W005_00_DEM')
    def test_local_raster_warp_and_shading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); bounds=(0,0,40000,40000); tr=from_bounds(*bounds,200,200)
            yy,xx=np.mgrid[0:200,0:200]; dem=(2000*np.exp(-((xx-100)**2+(yy-100)**2)/1000)).astype('float32')
            tile=root/'elevation.tif'
            for path,data,dtype in [(tile,dem,'float32'),(root/COVER,np.full_like(dem,10,dtype=np.uint8),'uint8')]:
                with rasterio.open(path,'w',driver='GTiff',width=200,height=200,count=1,crs='EPSG:3857',transform=tr,dtype=dtype) as ds: ds.write(data,1)
            dst=np.full((200,200),np.nan,np.float32)
            self.assertTrue(warp_tile(tile,dst,tr,'EPSG:3857'))
            np.testing.assert_allclose(dst,dem,atol=.01)
            self.assertGreater(float(np.ptp(hillshade(dst,tr))),.05)
            with patch('adaptive_terrain.tile_path',return_value=tile):
                rgb,info=adaptive_terrain(root,from_bounds(*bounds,160,160),'EPSG:3857',160,160,[box(*bounds)],offline=True)
            self.assertEqual(info['status'],'adaptive',info)
            self.assertEqual(rgb.shape,(160,160,3)); self.assertTrue(np.isfinite(rgb).all()); self.assertGreater(float(np.ptp(rgb)),.1)
            with patch('adaptive_terrain.tile_path',return_value=None):
                rgb,info=adaptive_terrain(root,from_bounds(*bounds,160,160),'EPSG:3857',160,160,[box(*bounds)],offline=True)
            self.assertIsNone(rgb); self.assertEqual(info['status'],'fallback')
