"""Explicit Swiss editorial choices from the name-enrichment review candidates."""
import argparse,json,shutil
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--source-cache',type=Path,required=True);p.add_argument('--candidates',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
a.out.mkdir(parents=True,exist_ok=True)
for n in ['manifest.json','vectors.json.gz','terrain.npz','selection.json','feature_candidates.json','editorial.json']:
 shutil.copyfile(a.source_cache/n,a.out/n)
d=json.loads(a.candidates.read_text());e=json.loads((a.out/'editorial.json').read_text());old=json.loads((a.out/'feature_candidates.json').read_text());assert d['country']==e['country']=='CHE'
# Retain previous reviewed cities and countries. Replace existing lake labels with actual matched outlines.
e['physical_changes']=[x for x in e['physical_changes'] if not x['id'].startswith('lake:')]
for x in old['physical_candidates']:
 if x['kind']=='lake':e['physical_changes'].append(dict(id=x['id'],select=False,source='Overture/HydroLAKES name review',reason='Replace legacy lake labels with matched named polygons'))
e['add_physical']=[x for x in e['add_physical'] if x['name']!='Aare River']
ln={'Le Léman':'Lake Geneva','Bodensee':'Lake Constance','Lac de Neuchâtel':'Lake Neuchâtel','Lago Maggiore':'Lake Maggiore','Vierwaldstättersee':'Lake Lucerne','Zürichsee':'Lake Zürich','Thunersee':'Lake Thun','Bielersee / Lac de Bienne':'Lake Biel','Zugersee':'Lake Zug','Brienzersee':'Lake Brienz','Lago di Lugano':'Lake Lugano'}
for local,name in ln.items():
 x=next(x for x in d['lakes'] if x['name']==local)
 e['add_physical'].append(dict(name=name,kind='lake',geometry=x['geometry'],source='Overture Maps / OpenStreetMap ODbL-1.0; HydroLAKES geometry; '+x['overture_ids'][0],reason='Recognizable Swiss lake, English atlas display name; polygon overlap coefficient '+str(x['overlap_fraction'])))
for n in ['Aare','Reuss','Limmat']:
 x=next(x for x in d['rivers'] if x['name']==n)
 e['add_physical'].append(dict(name=n+' River',kind='river',geometry=x['geometry'],source='Overture Maps / OpenStreetMap ODbL-1.0; matched HydroRIVERS anchor; '+x['overture_ids'][0],reason='Important named Swiss river; overlap-based preliminary match, longest connected anchor '+str(x['anchor_km'])+' km'))
for n in ['Dufourspitze','Matterhorn','Jungfrau','Piz Bernina','Säntis']:
 x=next(x for x in d['peaks'] if x['name']==n)
 e['add_physical'].append(dict(name=f"{n} · {x['elevation_m']:,} m",kind='land',geometry=x['geometry'],source='https://www.geonames.org/'+x['id']+'/',reason='Editorially chosen recognizable or geographically representative summit; elevation as supplied by GeoNames'))
e['review_status']='Swiss Overture/GeoNames prototype; spatial matches preliminary, not independently fact-checked'
(a.out/'editorial.json').write_text(json.dumps(e,ensure_ascii=False,indent=2));shutil.copyfile(a.candidates,a.out/'names_candidates.json')
