"""Resolve a declared world scope against Natural Earth, with ISO numeric GHSL keys."""
import json
import geopandas as gpd

# 193 UN members and two observer states; this is a scope policy, not map settings.
WORLD = frozenset('''AFG ALB DZA AND AGO ATG ARG ARM AUS AUT AZE BHS BHR BGD BRB BLR BEL BLZ BEN BTN BOL BIH BWA BRA BRN BGR BFA BDI CPV KHM CMR CAN CAF TCD CHL CHN COL COM COG COD CRI CIV HRV CUB CYP CZE DNK DJI DMA DOM ECU EGY SLV GNQ ERI EST SWZ ETH FJI FIN FRA GAB GMB GEO DEU GHA GRC GRD GTM GIN GNB GUY HTI HND HUN ISL IND IDN IRN IRQ IRL ISR ITA JAM JPN JOR KAZ KEN KIR PRK KOR KWT KGZ LAO LVA LBN LSO LBR LBY LIE LTU LUX MDG MWI MYS MDV MLI MLT MHL MRT MUS MEX FSM MDA MCO MNG MNE MAR MOZ MMR NAM NRU NPL NLD NZL NIC NER NGA MKD NOR OMN PAK PLW PAN PNG PRY PER PHL POL PRT QAT ROU RUS RWA KNA LCA VCT WSM SMR STP SAU SEN SRB SYC SLE SGP SVK SVN SLB SOM ZAF SSD ESP LKA SDN SUR SWE CHE SYR TJK TZA THA TLS TGO TON TTO TUN TUR TKM TUV UGA UKR ARE GBR USA URY UZB VUT VEN VNM YEM ZMB ZWE PSE VAT'''.split())
assert len(WORLD) == 195


def discover(root, extras=(), overrides=None):
    ne = gpd.read_file(root/'ne_data/ne_10m_admin_0_countries.shp', ignore_geometry=True)
    scope = WORLD | set(extras)
    rows = []
    for iso in sorted(scope):
        match = ne[ne.ADM0_A3.eq(iso)]
        if match.empty:
            match = ne[ne.ISO_A3_EH.eq(iso)]
        if len(match) != 1:
            raise ValueError(f'{iso}: expected one boundary feature, got {len(match)}')
        r = match.iloc[0]
        numeric = next((int(str(v)) for v in (r.UN_A3, r.ISO_N3_EH) if str(v).isdigit() and int(v)>0), None)
        pop = max(1, float(r.POP_EST))
        # Conservative default, fewer labels in sparsely populated states.
        count = 6 if pop < 200000 else 10 if pop < 2000000 else 14 if pop < 20000000 else 16
        row = dict(code=r.ADM0_A3, iso=iso, name=r.NAME_EN or r.ADMIN, unloc=numeric, cities=count, custom_terrain=False)
        if overrides and row['code'] in overrides:
            row.update(overrides[row['code']])
        rows.append(row)
    return rows
