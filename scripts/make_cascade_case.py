"""Generates the SYNTHETIC two-stage example: a small river cascade with an upstream reservoir, written twice,
as a two-zone case for Stage 1 and a seven-bus case with candidate lines and substations for Stage 2.
Invented numbers; this is not a real power system."""
import os, json, numpy as np, pandas as pd

root=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..')
rng=np.random.default_rng(7); h=np.arange(8760); hod=h%24; doy=h//24
load=0.62+0.22*np.sin((hod-8)/24*2*np.pi).clip(0)+0.16*np.sin((hod-17)/24*2*np.pi).clip(0)+0.04*np.cos((doy-80)/365*2*np.pi)
load=load*(1+0.02*rng.standard_normal(8760)); load/=load.max()
sol=np.clip(np.sin((hod-6)/12*np.pi),0,None)*(0.8+0.2*rng.random(8760))*(0.85+0.15*np.cos((doy-40)/365*2*np.pi))
profiles=pd.DataFrame(dict(hour=h,load=load.round(4),solar=sol.round(4)))
# monthly local inflow (hm3) at each site: a wet season from June to October, as on many West African rivers
wet=np.array([0.25,0.2,0.2,0.3,0.6,1.2,1.9,2.4,2.6,2.0,1.0,0.45])
inflows=pd.DataFrame(dict(month=range(1,13),top=(180*wet).round(1),mid=(90*wet).round(1),low=(60*wet).round(1)))
sites=pd.DataFrame([dict(site='top',inflow='top',downstream='mid',storage_hm3=900,min_frac=0.1,init_frac=0.5,reservoir='hydro_top'),
                    dict(site='mid',inflow='mid',downstream='low',storage_hm3=0,min_frac=0,init_frac=0,reservoir=''),
                    dict(site='low',inflow='low',downstream='',storage_hm3=0,min_frac=0,init_frac=0,reservoir='')])
growth=pd.DataFrame(dict(year=range(2026,2081),factor=[round(1.045**min(y-2026,25)*1.02**max(0,y-2051),4) for y in range(2026,2081)]))
imports=lambda node:pd.DataFrame([dict(name='border_import',node=node,max_mw=40,price_usd_mwh=130,annual_gwh=150,
                                       export_max_mw=40,export_price_usd_mwh=60)])
cfg=dict(description='SYNTHETIC river cascade for the two-stage example. Invented numbers; not a real power system.',
         base_year=2026,discount_rate=0.08,voll_usd_mwh=1500,reserve_up_frac_load=0.05)

def write(O,nodes,gens,branches,cand_gen,cand_lines,imp_node,ref):
    os.makedirs(O,exist_ok=True)
    profiles.to_csv(f'{O}/profiles.csv',index=False); inflows.to_csv(f'{O}/inflows.csv',index=False)
    sites.to_csv(f'{O}/hydro_sites.csv',index=False); growth.to_csv(f'{O}/growth.csv',index=False)
    pd.DataFrame(nodes).to_csv(f'{O}/nodes.csv',index=False); pd.DataFrame(gens).to_csv(f'{O}/generators.csv',index=False)
    pd.DataFrame(branches).to_csv(f'{O}/branches.csv',index=False); pd.DataFrame(cand_gen).to_csv(f'{O}/candidates_gen.csv',index=False)
    if cand_lines: pd.DataFrame(cand_lines).to_csv(f'{O}/candidates_lines.csv',index=False)
    imports(imp_node).to_csv(f'{O}/imports.csv',index=False)
    json.dump(dict(cfg,ref_node=ref),open(f'{O}/case.json','w'),indent=1)

def gens(n_low,n_city):
    return [dict(name='hydro_low',node=n_low,type='hydro',mw=60,vom=1,site='low',mwh_per_hm3=70,profile=''),
            dict(name='hfo_city',node=n_city,type='thermal',mw=50,heat_rate=9.5,fuel_usd_mmbtu=15,vom=8,retire=2034,profile=''),
            dict(name='diesel_city',node=n_city,type='thermal',mw=30,heat_rate=10.5,fuel_usd_mmbtu=20,vom=10,retire=2031,profile='')]

def cands(n_mid,n_top,n_city):
    return [dict(name='hydro_mid_s',node=n_mid,type='hydro',capex_usd_kw=3200,fom_usd_kw_yr=40,life=80,max_mw=70,vom=1,site='mid',mwh_per_hm3=130,first_year=2031),
            dict(name='hydro_mid_l',node=n_mid,type='hydro',capex_usd_kw=2900,fom_usd_kw_yr=35,life=80,max_mw=110,vom=1,site='mid',mwh_per_hm3=130,first_year=2033),
            dict(name='hydro_top',node=n_top,type='hydro',capex_usd_kw=4200,fom_usd_kw_yr=45,life=80,max_mw=60,vom=1,site='top',mwh_per_hm3=100,first_year=2036),
            dict(name='solar_city',node=n_city,type='solar',capex_usd_kw=750,fom_usd_kw_yr=12,life=25,max_mw=600,profile='solar',max_mw_per_year=40),
            dict(name='bess_city',node=n_city,type='bess',capex_usd_kw=900,fom_usd_kw_yr=10,life=15,max_mw=300,energy_hours=4,rte=0.87),
            dict(name='engines_city',node=n_city,type='thermal',capex_usd_kw=1000,fom_usd_kw_yr=20,life=25,max_mw=400,heat_rate=8.8,fuel_usd_mmbtu=14,vom=6)]

# Stage 1: two zones, coast (load, thermal, solar, border) and river (all hydro)
write(os.path.join(root,'open_pcm_expand','examples','cascade_zonal'),
      [dict(node=1,name='Coast',peak_MW=150),dict(node=2,name='River',peak_MW=10)],
      gens(2,1),[dict(name='coast_river',**{'from':1,'to':2},MVA=400,x_pu=0.05,loss_pct=2.0)],
      cands(2,2,1),[],1,1)
# Stage 2: seven buses; buses 5 (mid dam) and 6 (top dam) exist only once a candidate line reaches them
write(os.path.join(root,'open_pcm_expand','examples','cascade_nodal'),
      [dict(node=1,name='City',peak_MW=110),dict(node=2,name='Hub',peak_MW=25),dict(node=3,name='Mine',peak_MW=15),
       dict(node=4,name='LowDam',peak_MW=5),dict(node=5,name='MidDam',peak_MW=0),dict(node=6,name='TopDam',peak_MW=5),dict(node=7,name='Border',peak_MW=0)],
      gens(4,1),
      [dict(name='L12',**{'from':1,'to':2},MVA=120,x_pu=0.06,loss_pct=1.5),dict(name='L24',**{'from':2,'to':4},MVA=90,x_pu=0.08,loss_pct=1.5),
       dict(name='L23',**{'from':2,'to':3},MVA=40,x_pu=0.12,loss_pct=2.0),dict(name='L27',**{'from':2,'to':7},MVA=60,x_pu=0.10,loss_pct=1.5)],
      cands(5,6,1),
      [dict(name='new_L45',**{'from':4,'to':5},max_mw=150,x_pu=0.07,km=35,usd_per_km=450000,life=40),
       dict(name='new_L56',**{'from':5,'to':6},max_mw=100,x_pu=0.09,km=45,usd_per_km=400000,life=40),
       dict(name='new_L12b',**{'from':1,'to':2},max_mw=150,x_pu=0.06,capex_usd_mw=120000,life=40),
       dict(name='new_L14',**{'from':1,'to':4},max_mw=150,x_pu=0.09,km=60,usd_per_km=500000,life=40,binary=1),
       dict(name='new_L23b',**{'from':2,'to':3},max_mw=60,x_pu=0.12,capex_usd_mw=90000,life=40)],
      7,1)
print('written')
