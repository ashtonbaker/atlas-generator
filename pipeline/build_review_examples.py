"""Curated ten-country example; resolves requests to actual local source geometries."""
import argparse,json,zipfile
from pathlib import Path
import geopandas as gpd
import pandas as pd
from shapely.geometry import box,Point,mapping
from shapely.ops import unary_union,linemerge
from atlas_pipeline import load_assets
from pyproj import Transformer

def main():
 p=argparse.ArgumentParser();p.add_argument('--cache-root',type=Path,required=True);p.add_argument('--ne',type=Path,required=True);p.add_argument('--geonames',type=Path,required=True);a=p.parse_args()
 layers={k:gpd.read_file(a.ne/f'ne_10m_{k}.shp') for k in ['rivers_lake_centerlines','geography_marine_polys','geography_regions_elevation_points','admin_0_countries']}
 with zipfile.ZipFile(a.geonames) as z: gn=pd.read_csv(z.open('cities500.txt'),sep='\t',header=None,usecols=[0,1,4,5,7,8,14],keep_default_na=False,low_memory=False)
 for code in ['CHE','EGY','TUR','ITA','GBR','THA','ZAF','JPN','DEU','POL']:
  cache=a.cache_root/code; d=json.loads((cache/'feature_candidates.json').read_text()); meta,tables,physical,_,_=load_assets(cache); crs=meta['crs']; frame=box(*meta['bounds']); plan=json.loads((cache/'selection.json').read_text()); selected=set(plan['physical_selected']); ci={x['name']:x for x in d['city_candidates']}; ph=d['physical_candidates']; e=dict(country=code,review_status='editorial prototype; not full fact-check',city_changes=[],physical_changes=[],add_cities=[],add_physical=[],add_neighbors=[],unresolved=[])
  def city(n,reason,select=None,rename=None):
   x=dict(id=ci[n]['id'],reason=reason,source='GHSL WUP 2025 candidate');
   if select is not None:x['select']=select
   if rename:x['name']=rename
   e['city_changes'].append(x)
  def phys(n,reason,select=None,rename=None):
   candidates=[x for x in ph if x['name']==n]; x0=next((x for x in candidates if x['id'] in selected),candidates[0]); x=dict(id=x0['id'],reason=reason,source='Natural Earth/HydroLAKES cached candidate');
   if select is not None:x['select']=select
   if rename:x['name']=rename
   e['physical_changes'].append(x)
  def new_city(n,cc,reason):
   r=gn[(gn[1]==n)&(gn[8]==cc)].sort_values(14,ascending=False).iloc[0]; e['add_cities'].append(dict(id=f'geonames:{r[0]}',name=n,population=int(r[14]),population_definition='GeoNames reported settlement population; not GHSL-comparable',geometry=mapping(Point(r[5],r[4])),source=f'https://www.geonames.org/{r[0]}/',reason=reason))
  def supplement(layer,n,kind,label=None,draw_line=False):
   df=layers[layer]; cols=['name','name_en']; subset=df[df[cols].eq(n).any(axis=1)].to_crs(crs); subset=subset[subset.intersects(frame)]
   if subset.empty: e['unresolved'].append(f'{n}: no matching source geometry'); return
   g=unary_union([x.intersection(frame) for x in subset.geometry]);
   if kind=='river':
    if g.geom_type!='LineString':
     try:g=linemerge(g)
     except ValueError:pass
    ls=[g] if g.geom_type=='LineString' else [x for x in getattr(g,'geoms',[]) if x.geom_type=='LineString']; g=max(ls,key=lambda x:x.length)
   if kind=='land' and g.geom_type=='MultiPoint':g=list(g.geoms)[0]
   e['add_physical'].append(dict(name=label or n,kind=kind,geometry=mapping(gpd.GeoSeries([g],crs=crs).to_crs(4326).iloc[0]),source=f'Natural Earth 1:10m {layer}; source name {n}',reason='Defining geographic feature missing from default scale-filtered candidates',draw_line=draw_line))
  def river(n,label=None,draw=False):supplement('rivers_lake_centerlines',n,'river',label or n+' River',draw)
  def marine(n):supplement('geography_marine_polys',n,'marine')
  def peak(n,label):supplement('geography_regions_elevation_points',n,'land',label)
  def neighbor(n):
   df=layers['admin_0_countries']; g=unary_union(df[df.NAME_EN==n].to_crs(crs).geometry).intersection(frame)
   if g.is_empty:return
   e['add_neighbors'].append(dict(name=n,geometry=mapping(gpd.GeoSeries([g],crs=crs).to_crs(4326).iloc[0]),source='Natural Earth 1:10m admin_0_countries',reason='Relevant visible maritime neighbor'))
  if code=='CHE':
   city('Olten','Favor Alpine regional coverage',False);new_city('Chur','CH','Graubünden capital; important Alpine transport hub')
   phys('Lake Como','Outside Switzerland; prioritize Swiss lakes',False);phys('Lake Brienz','Important lake adjacent to Thun/Interlaken corridor',True);phys('Lake Zug','Relevant Swiss lake',True)
   # Use a documented Aare gauge to identify the actual local HydroRIVERS segment, not a guessed full river path.
   q=Point(*Transformer.from_crs(4326,crs,always_xy=True).transform(7.448,46.9331)); h=tables['shown_hydro']; distances=h.geometry.distance(q); i=distances.idxmin(); g=h.loc[i].geometry; segs=[g] if g.geom_type=='LineString' else list(g.geoms); g=min(segs,key=lambda v:v.distance(q));
   if g.distance(q)<1500:e['add_physical'].append(dict(name='Aare River',kind='river',geometry=mapping(gpd.GeoSeries([g],crs=crs).to_crs(4326).iloc[0]),source='HydroRIVERS local reach matched to Bern-Schönau gauging station https://www.hydrodaten.admin.ch/de/2135.html ; station coordinates https://api-datasette.konzept.space/existenz-api/hydro_locations?_facet=lat&_facet=water_body_name&_sort=water_body_name&water_body_name=Aare',reason='Aare absent from Natural Earth named lines; local reach only (not full named river)',match_distance_m=round(g.distance(q),1)))
   else:e['unresolved'].append('Aare: no close hydro reach')
  elif code=='EGY':
   city('Al-Qahirah (Cairo)','Use familiar English name',rename='Cairo');city('Arish','Represent northern Sinai',True);city('Suhaj','Prefer conventional English transliteration',rename='Sohag');phys('Lake Toshka  1','Lower educational priority',False);phys('Lake Toshka  2','Lower educational priority',False);river('Suez Canal','Suez Canal',True);marine('Gulf of Suez');marine('Gulf of Aqaba'); e['unresolved'].append('Sinai Peninsula label needs a verified label anchor or region polygon')
  elif code=='TUR':
   city('Mersin','Prioritize larger regional center and avoid neighboring markers',False);city('Adana','Major regional center',True);city('Erzurum','Represent eastern highlands',True)
   for x,y in [('Izmir','İzmir'),('Eskisehir','Eskişehir'),('Diyarbakir','Diyarbakır')]:city(x,'Restore Turkish spelling',rename=y)
   phys('Lake Keban Baraji','Duplicate of Keban reservoir',False);phys('Lake Keban Dam','Use reservoir terminology',rename='Keban Reservoir');phys('Taurus mountains','Capitalization',rename='Taurus Mountains');phys('Sea of Crete','Lower priority than Turkish straits',False);marine('Sea of Marmara');marine('Bosporus');marine('Dardanelles');peak('Mount Ararat','Mount Ararat');
  elif code=='ITA':
   city('Roma (Rome)','Common English name',rename='Rome');city('Venice','Historically and geographically defining lagoon city',True);phys('Appennino Ligure','Source polygon named APPENNINI; English label',rename='Apennines');river('Po');peak('Monte Etna','Mount Etna');
  elif code=='GBR':
   for n in ['Portsmouth','Brighton']:city(n,'Make room for nationally significant cities',False)
   for n in ['Cardiff','Liverpool','Leeds']:city(n,'Major regional city or national capital within UK',True)
   phys('Cruach nam Miseag','Natural Earth original name Grampian Mts.',rename='Grampian Mountains');phys('Norwegian Sea','Lower relevance to UK frame',False);river('Thames');river('Severn');peak('Ben Nevis','Ben Nevis');neighbor('France');e['unresolved'].append('Pennines and Scottish Highlands: need more complete named region geometry')
  elif code=='THA':
   city('Krung Thep Maha Nakhon (Bangkok)','Use internationally familiar name',rename='Bangkok');city('Lop Buri','Make room for former capital',False);city('Phra Nakhon Si Ayutthaya','Historical capital on Chao Phraya',True, 'Ayutthaya');city('Nakhon Sawan','River confluence and regional hub',True);phys('Gulf of Tonkin','Low direct relevance',False);phys('South China Sea','Prioritize Thai coastal waters',False);river('Chao Phraya')
  elif code=='ZAF':
   for n in ['Kanyamazane','Madadeni','Reeston','Paballelo','Seweding']:city(n,'GHSL cluster label is not the conventional regional city name; use distinct sourced settlement',False)
   for n in ['Mbombela','Newcastle','East London','Upington','Mthatha']:new_city(n,'ZA','Conventional named regional settlement; supplementary population not comparable to GHSL')
   phys('Lake Hendrik Verwoerd','Current name of reservoir',rename='Gariep Dam');phys('Lake Vaaldam','Conventional English reservoir name',rename='Vaal Dam');phys('Karas Mountains','Prioritize major South African landforms',False);phys('Witwatersrand','Urban and mining geography',True);river('Limpopo')
  elif code=='JPN':
   city('Tōkyō (Tokyo)','Common English name',rename='Tokyo');city('Oita','Represent Shikoku and central Honshu instead',False);city('Matsuyama','Major city on Shikoku',True);city('Nagano','Represent inland central Honshu',True);peak('Fuji','Mount Fuji');phys('Korea Strait','Significant regional strait',True);neighbor('South Korea');neighbor('North Korea');neighbor('Russia');neighbor('China');e['unresolved'].append('Japanese Alps and Shinano River missing from source candidates; require named geometry')
  elif code=='DEU':
   city('Freiburg im Breisgau','Prioritize larger Rhine-Ruhr city',False);city('Dusseldorf','Major regional capital',True,'Düsseldorf');phys('Vosges Mountains','Mostly outside Germany',False);phys('Lake Muritz','Restore German spelling',rename='Lake Müritz');phys('Ore Mountains','Important Czech-German border range',True);e['unresolved'].append('Black Forest and Ruhr region label candidates require additional named geography')
  elif code=='POL':
   for x,y in [('Warszawa (Warsaw)','Warsaw'),('Krakow','Kraków'),('Lodz','Łódź'),('Poznan','Poznań'),('Gdansk','Gdańsk')]:city(x,'Standard English or Polish spelling',rename=y)
   city('Toruń','Historic Vistula city',True);phys('Lake Vistula Lagoon','Lagoon, not lake',rename='Vistula Lagoon');phys('Lake Sniardwy','Restore Polish spelling',rename='Lake Śniardwy')
  (cache/'editorial.json').write_text(json.dumps(e,ensure_ascii=False,indent=2));print(code,len(e['city_changes']),len(e['add_cities']),len(e['physical_changes']),len(e['add_physical']),flush=True)
if __name__=='__main__':main()
