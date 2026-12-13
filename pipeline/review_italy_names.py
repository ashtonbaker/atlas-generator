"""Apply explicit Italian atlas naming choices to an existing editorial cache."""
import argparse,json,shutil
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--source-cache',type=Path,required=True);p.add_argument('--candidates',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
a.out.mkdir(parents=True,exist_ok=True)
for n in ['manifest.json','vectors.json.gz','terrain.npz','selection.json','feature_candidates.json','editorial.json']:
 shutil.copyfile(a.source_cache/n,a.out/n)
d=json.loads(a.candidates.read_text());e=json.loads((a.out/'editorial.json').read_text());old=json.loads((a.out/'feature_candidates.json').read_text());assert d['country']==e['country']=='ITA'
e['physical_changes']=[x for x in e['physical_changes'] if not x['id'].startswith('lake:')]
for x in old['physical_candidates']:
 if x['kind']=='lake':e['physical_changes'].append(dict(id=x['id'],select=False,source='Overture/HydroLAKES name review',reason='Replace legacy lake labels with matched named polygons'))
e['add_physical']=[x for x in e['add_physical'] if x['name']!='Po River']
for local,name in [('Lago di Garda','Lake Garda'),('Lago Maggiore','Lake Maggiore'),('Lago di Como','Lake Como'),('Lago Trasimeno','Lake Trasimeno'),('Lago di Bolsena','Lake Bolsena')]:
 x=next(x for x in d['lakes'] if x['name']==local)
 e['add_physical'].append(dict(name=name,kind='lake',geometry=x['geometry'],source='Overture Maps / OpenStreetMap ODbL-1.0; HydroLAKES geometry; '+x['overture_ids'][0],reason='Recognizable lake; polygon overlap coefficient '+str(x['overlap_fraction'])))
for local,name in [('Po','Po River'),('Tevere','Tiber River'),('Adige','Adige River'),('Arno','Arno River'),('Volturno','Volturno River')]:
 x=next(x for x in d['rivers'] if x['name']==local)
 e['add_physical'].append(dict(name=name,kind='river',geometry=x['geometry'],source='Overture Maps / OpenStreetMap ODbL-1.0; matched HydroRIVERS anchor; '+x['overture_ids'][0],reason='Editorially selected important river; preliminary spatial match; discharge not used as verified identity'))
e['review_status']='Italian Overture naming experiment; spatial matches preliminary, not independently fact-checked; no new GeoNames peak data supplied'
(a.out/'editorial.json').write_text(json.dumps(e,ensure_ascii=False,indent=2));shutil.copyfile(a.candidates,a.out/'names_candidates.json')
