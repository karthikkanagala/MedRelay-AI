import csv
import datetime as dt
import json
import math
import pathlib
import random
from collections import defaultdict

R=random.Random(20261208)
import argparse

parser=argparse.ArgumentParser(description='Generate the fictional MedRelay AI seed dataset.')
parser.add_argument('--output', default='data/seed')
parser.add_argument('--overwrite', action='store_true', help='Allow overwriting the generated seed files')
args=parser.parse_args()
root=pathlib.Path(args.output)
if root.exists() and any(root.iterdir()) and not args.overwrite:
 raise SystemExit('Output folder is not empty. Choose a new folder or pass --overwrite explicitly.')
root.mkdir(parents=True,exist_ok=True)
ASOF=dt.date(2026,12,8); start=ASOF-dt.timedelta(days=365)
def day(n):return (ASOF+dt.timedelta(days=n)).isoformat()
def write(name,headers,rows):
 p=root/(name+'.csv'); n=0
 with p.open('w',newline='',encoding='utf-8') as f:
  w=csv.writer(f);w.writerow(headers)
  for row in rows:w.writerow(row);n+=1
 return n
FACILITY_NAMES={
 1:'Godavari Rural Primary Health Centre (Simulated)',
 2:'West Godavari District Hospital (Simulated)',
 3:'Bhimavaram Community Health Centre (Simulated)',
 4:'Palakollu Rural Health Centre (Simulated)',
 5:'Rajamahendravaram District Medical Centre (Simulated)',
 6:'Eluru Community Hospital (Simulated)',
 7:'Narasapuram Primary Health Centre (Simulated)',
 8:'Vijayawada Regional Medical Centre (Simulated)',
 9:'Tanuku Community Medical Centre (Simulated)',
 10:'Tadepalligudem Rural Health Centre (Simulated)',
 11:'Andhra Regional Medicine Distribution Centre (Simulated)',
 12:'Amalapuram Community Hospital (Simulated)',
 13:'Akiveedu Primary Health Centre (Simulated)',
 14:'Kakinada Regional Health Centre (Simulated)',
 15:'Godavari District Medical Warehouse Annex PHC (Simulated)',
}
SUPPLIER_NAMES={
 1:'Godavari Pharma Distribution (Simulated)',
 2:'Aarogya Medical Supplies (Simulated)',
 3:'Bharat Essential Medicines (Simulated)',
 4:'Sanjeevani Healthcare Logistics (Simulated)',
 5:'Dakshin Pharma Services (Simulated)',
}
counts={}
fac=[]
for i in range(1,16):
 typ='PHC' if i in (1,4,7,10,13,14,15) else 'CHC' if i in (3,6,9,12) else 'district_hospital' if i in (2,5) else 'urban_hospital' if i==8 else 'warehouse'
 fac.append((f'F{i:03}',FACILITY_NAMES[i],typ,'rural' if typ in ('PHC','CHC') else 'urban',round(16.5+R.uniform(-.22,.22),4),round(81.5+R.uniform(-.22,.22),4),R.randint(20,95) if typ=='PHC' else R.randint(5,35),day(-R.choice([0,0,0,1,1,2,5]) if i not in (1,2,3,4) else 0),'F011' if i!=11 else '',1))
counts['facilities']=write('facilities',['facility_id','name','facility_type','area_type','latitude','longitude','access_difficulty_score','last_verified_date','parent_facility_id','active'],fac)
medspec=[('Oral rehydration salts','20.5 g','powder','sachet',8,0),('Paracetamol','500 mg','tablet','tablet',2,0),('Amoxicillin','500 mg','capsule','capsule',6,0),('Metformin','500 mg','tablet','tablet',3,0),('Amlodipine','5 mg','tablet','tablet',2,0),('Salbutamol','100 mcg/dose','inhaler','inhaler',140,0),('Zinc sulfate','20 mg','tablet','tablet',3,0),('Cetirizine','10 mg','tablet','tablet',2,0),('Omeprazole','20 mg','capsule','capsule',4,0),('Ferrous sulfate','200 mg','tablet','tablet',2,0),('Folic acid','5 mg','tablet','tablet',1,0),('Azithromycin','500 mg','tablet','tablet',15,0),('Ceftriaxone','1 g','injection','vial',45,0),('Insulin regular','100 IU/mL','injection','vial',160,1),('Hydrocortisone','100 mg','injection','vial',60,0),('Adrenaline','1 mg/mL','injection','ampoule',22,0),('Atropine','0.6 mg/mL','injection','ampoule',15,0),('Sodium chloride','0.9% 500 mL','infusion','bottle',30,0),('Ringer lactate','500 mL','infusion','bottle',35,0),('Dextrose','5% 500 mL','infusion','bottle',28,0),('Ibuprofen','400 mg','tablet','tablet',3,0),('Doxycycline','100 mg','capsule','capsule',5,0),('Losartan','50 mg','tablet','tablet',4,0),('Enalapril','5 mg','tablet','tablet',3,0),('Glibenclamide','5 mg','tablet','tablet',2,0),('Clotrimazole','1% 20 g','cream','tube',35,0),('Povidone iodine','10% 100 mL','solution','bottle',45,0),('Lidocaine','2% 30 mL','injection','vial',30,0),('Magnesium sulfate','50% 2 mL','injection','ampoule',18,0),('Oxytocin','10 IU/mL','injection','ampoule',25,1)]
meds=[(f'M{i:03}',*s,3 if i in (1,13,14,15,16,17,18,19,20,29,30) else 2 if i<13 else 1,3 if i==1 else 7) for i,s in enumerate(medspec,1)]
counts['medicines']=write('medicines',['medicine_id','generic_name','strength','formulation','unit','unit_cost_inr','cold_chain_required','demo_criticality','demo_min_shelf_life_days'],meds)
sups=[(f'S{i:03}',SUPPLIER_NAMES[i],[4,6,8,3,10][i-1], [0.1,0.2,0.3,0.08,0.4][i-1],int(i in (1,4)),1) for i in range(1,6)]
counts['suppliers']=write('suppliers',['supplier_id','name','nominal_lead_days','synthetic_delay_probability','cold_chain_capable','authorized'],sups)
sm=[]; sh=[]
for m in meds:
 for s in sups:
  if (m[6] and not s[4]) or (int(m[0][1:])%5==0 and s[0] not in ('S001','S004')):continue
  sm.append((s[0],m[0],round(m[5]*(.85+R.random()*.3),2),R.choice([10,20,25]),R.choice([500,1000,2000])))
for s in sups:
 for k in range(60):
  ordered=start+dt.timedelta(days=k*5+R.randrange(3)); expected=ordered+dt.timedelta(days=s[2]); actual=expected+dt.timedelta(days=R.randint(1,7) if R.random()<s[3] else 0)
  sh.append((f'SH{s[0][1:]}-{k+1:03}',s[0],ordered.isoformat(),expected.isoformat(),actual.isoformat(),(actual-expected).days))
counts['supplier_medicines']=write('supplier_medicines',['supplier_id','medicine_id','unit_price_inr','minimum_order_qty','daily_capacity_units'],sm)
counts['supplier_delivery_history']=write('supplier_delivery_history',['delivery_id','supplier_id','order_date','expected_date','actual_date','delay_days'],sh)
routes=[]
for a in fac:
 for b in fac:
  if a==b:continue
  dist=max(2,round(math.hypot((a[4]-b[4])*111,(a[5]-b[5])*107)*1.3,1)); hours=round(.5+dist/35,2)
  if (a[0],b[0]) in [('F002','F001'),('F003','F001'),('F003','F004'),('F002','F004')]:dist,hours={'F002':(8,1),'F003':(24,2)}[a[0]]
  routes.append((f'R-{a[0]}-{b[0]}',a[0],b[0],dist,hours,round(100+dist*8,2),R.choice([100,200,300,500]),int(R.random()<.6),int(R.random()>.04) if (a[0],b[0]) not in [('F002','F001'),('F003','F001'),('F003','F004'),('F002','F004')] else 1,1))
counts['transport_routes']=write('transport_routes',['route_id','from_facility_id','to_facility_id','distance_km','travel_hours','fixed_trip_cost_inr','capacity_units','cold_chain_capable','available','authorized'],routes)
base={}; targets={}; history=[]; batches=[]; orders=[]; reserves=[]
show={'F001':(10,30,0),'F002':(13,100,20),'F003':(2,210,10),'F004':(8,25,0)}
for f in fac:
 for m in meds:
  fid,mid=f[0],m[0]; demo=show.get(fid) if mid=='M001' else None
  scale=2.2 if f[2] in ('district_hospital','urban_hospital') else .7 if f[2]=='PHC' else 1.1
  mu=demo[0] if demo else max(1,round(scale*(R.uniform(1,12) if m[3] in ('tablet','capsule','powder') else R.uniform(.7,5))))
  target=demo[1] if demo else max(0,round(mu*R.uniform(2,40)))
  reserve=demo[2] if demo else min(target//3,round(mu*R.uniform(0,3)))
  base[fid,mid]=mu; targets[fid,mid]=target
  stock=mu*14
  for n in range(365):
   date=start+dt.timedelta(days=n); opening=stock
   season=1+.18*math.sin(2*math.pi*(date.timetuple().tm_yday-170)/365)
   dow=1.12 if date.weekday()<5 else .78
   demand=max(0,round(R.gauss(mu*season*dow, max(.8,mu*.18))))
   if demo and n>=335:demand=max(1,round(R.gauss(mu,max(.5,mu*.12))))
   if not demo and R.random()<.012:demand=round(demand*2.5)
   received=0
   if stock<mu*5 and R.random()<.67:received=mu*R.randint(8,22)
   available=opening+received; used=min(available,demand); end=available-used; adjustment=0
   if n==364:adjustment=target-end;end=target
   unmet=demand-used; censored=int(unmet>0 and R.random()<.3)
   history.append((date.isoformat(),fid,mid,opening,received,'' if censored else demand,used,'' if censored else unmet,int(unmet>0),censored,adjustment,end))
   stock=end
  if target:
   if demo and fid=='F003':parts=[(160,14,'usable'),(50,180,'usable')]
   elif demo:parts=[(target,180,'usable')]
   else:
    q=round(target*R.uniform(.18,.65)); parts=[(q,R.choice([7,12,20,30,90,150]),'quarantined' if R.random()<.025 else 'usable'),(target-q,R.randint(100,300),'usable')]
   for k,(q,expiry,status) in enumerate(parts,1):
    if not q:continue
    bid=f'B-{fid}-{mid}-{k}'
    batches.append((bid,fid,mid,q,day(-R.randint(15,60)),day(expiry),status,f[7],int(m[6]),round(m[5],2)))
  if reserve:reserves.append((fid,mid,reserve,'protected emergency buffer'))
  if demo and fid in ('F001','F002','F004'):
   lead={'F001':12,'F002':6,'F004':11}[fid]; qty=120
  elif not demo and target<mu*10 and R.random()<.75:lead=R.randint(3,15);qty=mu*R.randint(10,24)
  else:continue
  orders.append((f'PO{len(orders)+1:04}',fid,mid,'S001',qty,day(-2),day(lead),'confirmed'))
counts['daily_consumption']=write('daily_consumption',['date','facility_id','medicine_id','opening_stock','received_qty','requested_qty','dispensed_qty','unmet_qty','stockout_flag','censored_demand_flag','snapshot_adjustment_qty','closing_stock'],history)
counts['inventory_batches']=write('inventory_batches',['batch_id','facility_id','medicine_id','quantity','received_date','expiry_date','quality_status','last_verified_date','cold_chain_required','unit_cost_inr'],batches)
counts['emergency_reserves']=write('emergency_reserves',['facility_id','medicine_id','reserve_qty','reason'],reserves)
counts['purchase_orders']=write('purchase_orders',['purchase_order_id','facility_id','medicine_id','supplier_id','quantity','order_date','expected_arrival_date','status'],orders)
scenarios=[('SC01','Baseline','none','','',0,0,''),('SC02','Godavari Supplier Delay','supplier_delay','F001','M001',0,5,''),('SC03','Monsoon Diarrhoeal Outbreak','demand_surge','F001','M001',60,0,''),('SC04','Godavari Flood Route Closure','route_closure','','',0,0,'R-F003-F001'),('SC05','Bhimavaram Batch Recall','batch_recall','F003','M001',0,0,'B-F003-M001-1'),('SC06','Coastal Andhra Cyclone Emergency','combined','F001','M001',60,5,'R-F003-F001')]
counts['scenarios']=write('scenarios',['scenario_id','name','scenario_type','facility_id','medicine_id','demand_increase_pct','supplier_delay_days','affected_entity_id'],scenarios)
# Import example, intentionally not an additional inventory snapshot to load automatically.
counts['sample_import']=write('sample_import',['facility_id','medicine_id','batch_id','quantity','expiry_date','quality_status'],[(b[1],b[2],b[0],b[3],b[5],b[6]) for b in batches[:10]])
# integrity
sums=defaultdict(int)
for b in batches:sums[b[1],b[2]]+=b[3]
assert all(sums[k]==v for k,v in targets.items())
assert len(history)==15*30*365
assert all(row[3]+row[4]-row[6]+row[10]==row[11] and row[11]>=0 for row in history)
assert all(r[5]=='' or int(r[5])-r[6]==r[7] for r in history)
assert all(row[4]<row[5] for row in batches)
assert all(dt.date.fromisoformat(row[7])<=ASOF for row in batches)
assert all(row[7]==next(f[7] for f in fac if f[0]==row[1]) for row in batches)
assert all(r[2]!=r[1] for r in routes)
assert len({b[0] for b in batches})==len(batches)
assert all((p[3],p[2]) in {(a[0],a[1]) for a in sm} for p in orders)
assert all(h[4]<=ASOF.isoformat() for h in sh)
manifest={'synthetic':True,'seed':20261208,'as_of_date':ASOF.isoformat(),'history_start':start.isoformat(),'history_end':day(-1),'row_counts':counts,'demo':{'medicine_id':'M001','recipient':'F001','near_donor':'F002','expiry_donor':'F003','competing_recipient':'F004'},'checks':['history row count','daily inventory conservation','known demand reconciliation','current batch totals equal last historical closing stock','batch dates and IDs','supplier product eligibility','historical supplier delivery dates']}
(root/'manifest.json').write_text(json.dumps(manifest,indent=2), encoding='utf-8')
(root/'README.md').write_text('''# MedRelay AI synthetic seed dataset
All records, facilities, routes, prices, stock levels and policies are fictional. Medicine names are illustrative; this is not clinical or procurement guidance. Simulation clock: 2026-12-08; history ends 2026-12-07. Never use the real system clock to age this fixed snapshot. IDs are strings; dates ISO 8601; quantities integer product units; costs INR; flags 0/1.\n\n## Load order and meaning\n- facilities.csv: facility master, parent ID, location coordinates (fictional), access score (0–100 heuristic), last verification date. Import parent links after all facilities exist.\n- medicines.csv: exact product identity and synthetic costs/criticality/minimum remaining shelf-life policies.\n- suppliers.csv, supplier_medicines.csv: suppliers, available products, prices, order minimums and capacities. Synthetic delay probability is a scenario input, not a measured prediction.\n- supplier_delivery_history.csv: historical order, expected and actual dates; train/evaluate chronologically.\n- transport_routes.csv: directed routes, fixed cost per trip, capacities in product units, travel hours, cold-chain and authorization flags. Daily simulation may conservatively round travel time up to days; do not infer real travel times.\n- daily_consumption.csv: 365 observations per facility/product. Opening + received - dispensed + snapshot adjustment = closing. Blank requested/unmet fields on censored rows mean unknown, not zero. Stockout flag indicates unmet demand. Snapshot adjustments occur on the final day to reconcile with the designed starting scenario; they are explicit signed synthetic corrections, not demand or model inputs. Historical stock is aggregate, not a batch-level ledger. Warehouse records represent downstream requests/dispatches, not patient consumption.\n- inventory_batches.csv: opening physical inventory snapshot as of simulation date. Include only usable/unexpired/unreserved stock for allocation. Historical closing stock equals total physical batch quantities, including quarantined stock. Initialize the batch ledger with these balances, do not replay aggregate historical receipts into it.\n- emergency_reserves.csv: facility-product minimum protected buffer, not a separate physical batch; do not double subtract it.\n- purchase_orders.csv: future receipts; expected dates are not guarantees.\n- scenarios.csv: optional scenario presets; combined scenario applies demand surge, delay and route closure.\n- sample_import.csv: preview-only import exercise using existing IDs; do not append it as stock or double-count.\n- manifest.json: row counts, dates and validation checks.\n\n## Training\nUse date-ordered splits, e.g. first 255 days train, next 55 validation, final 55 test. Use only past observed features; shift lag and rolling inputs per facility/product. Exclude or conservatively impute unknown requested demand; never use current stock, same-day dispensed, unmet, or stockout labels to predict same-day requested demand. Use a baseline and CPU model. Evaluate actual metrics on known targets. No trained model or benchmark is included.\n\n## Demo\nM001 (ORS): F001 has 30 units and recent demand around 10/day; F002 has 100 units, demand around 13/day and 20 emergency reserve; F003 has 210 units including 160 expiring on 2026-12-22 and low recent demand; F004 has 25 units and demand around 8/day. F001 replenishment is expected in 12 days. This creates a candidate shortage and rescue scenario; exact recommendations depend on the model and safety policy. Validate through simulation, do not hardcode outputs.\n\n## Git\nIgnore /data/seed/ if using this supplied pack locally, plus generated DBs and models. For a reproducible public submission include a small deterministic generator that recreates the schema and scenarios, or deliberately track the compressed seed archive only if rules permit and remote repository size remains comfortably below 10 MB. Do not commit both large CSVs and the archive.\n''', encoding='utf-8')
print(json.dumps(manifest,indent=2))
print('Generated seed dataset at',root.resolve())
