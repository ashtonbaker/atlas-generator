"""Apply reviewed selections and sourced supplemental features without reopening GIS data."""
import json
import geopandas as gpd
import pandas as pd
from shapely.geometry import shape, box

def apply_editorial(cache, meta, pool, physical, neighbors, plan, feature_id):
    path=cache/'editorial.json'
    if not path.exists(): return pool,physical,neighbors,plan,{}
    e=json.loads(path.read_text()); assert e['country']==meta['code']
    crs=meta['crs']; frame=box(*meta['bounds'])
    def project(feature):
        if not feature.get('source') or not feature.get('reason'): raise ValueError('Supplement requires provenance and rationale')
        g=gpd.GeoSeries([shape(feature['geometry'])],crs=4326).to_crs(crs).iloc[0]
        if not g.is_valid or g.is_empty or not frame.intersects(g): raise ValueError('Invalid supplemental geometry: '+feature['name'])
        return g.intersection(frame)
    pool=pool.copy(); plan=dict(plan); plan['city_ids']=list(plan['city_ids']); physical=list(physical)
    for a in e.get('add_cities',[]):
        g=project(a); assert g.geom_type=='Point' and a['population']>=0
        row=dict(feature_id=a['id'],display=a['name'],POP_MAX=a['population'],capital=False,largest=False,LATITUDE=a['geometry']['coordinates'][1],LONGITUDE=a['geometry']['coordinates'][0],auto_selected=False,geometry=g)
        if a['id'] in set(pool.feature_id): raise ValueError('Duplicate city id')
        pool=gpd.GeoDataFrame(pd.concat([pool,gpd.GeoDataFrame([row],geometry='geometry',crs=crs)],ignore_index=True),geometry='geometry',crs=crs)
        plan['city_ids'].append(a['id'])
    for a in e.get('city_changes',[]):
        ids=set(pool.feature_id); i=a['id']; assert i in ids
        if 'name' in a: pool.loc[pool.feature_id==i,'display']=a['name']
        if a.get('select') is True and i not in plan['city_ids']: plan['city_ids'].append(i)
        if a.get('select') is False and i in plan['city_ids']: plan['city_ids'].remove(i)
    # Source candidate IDs remain stable when display labels are changed.
    selected=set(plan.get('physical_selected',[])); inc=set(plan.get('physical_include',[])); exc=set(plan.get('physical_exclude',[]))
    by_id={feature_id(k,n,g):(p,r,n,g,k) for p,r,n,g,k in physical}
    for a in e.get('physical_changes',[]):
        i=a['id']; old=by_id[i]; p,r,n,g,k=old
        if a.get('select') is False: selected.discard(i); inc.discard(i); exc.add(i)
        if 'name' in a:
            new=(p,r,a['name'],g,k); physical[physical.index(old)]=new; j=feature_id(k,a['name'],g)
            for s in [selected,inc,exc]:
                if i in s: s.remove(i); s.add(j)
            i=j
        if a.get('select') is True: exc.discard(i); selected.add(i); inc.add(i)
    for a in e.get('add_physical',[]):
        g=project(a); k=a['kind']; assert k in ['river','lake','land','marine']; assert k!='river' or g.geom_type=='LineString'
        item=(-2,0,a['name'],g,k); i=feature_id(k,a['name'],g)
        if i not in {feature_id(k,n,g) for _,_,n,g,k in physical}: physical.append(item)
        selected.add(i); inc.add(i)
    for a in e.get('add_neighbors',[]):
        g=project(a)
        if a['name'] not in set(neighbors.NAME_EN):
            neighbors=gpd.GeoDataFrame(pd.concat([neighbors,gpd.GeoDataFrame([{'NAME_EN':a['name'],'geometry':g}],crs=crs)],ignore_index=True),geometry='geometry',crs=crs)
    plan.update(physical_selected=sorted(selected),physical_include=sorted(inc),physical_exclude=sorted(exc))
    return pool,physical,neighbors,plan,e
