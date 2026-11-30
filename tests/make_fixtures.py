# Generates SYNTHETIC responses in each API's real format (offline parser test only).
import json, math, os, sys, datetime as dt
out = sys.argv[1]
def days(start, end):
    d = start
    while d <= end:
        yield d; d += dt.timedelta(days=1)
S, E = dt.date(2016,1,1), dt.date(2026,11,26)
def boj(name, unit, dates, vals, f):
    js = {"STATUS":200,"MESSAGEID":"M181000I","MESSAGE":"ok","DATE":"2026-11-30T09:00:00","PARAMETER":{},"NEXTPOSITION":None,
          "RESULTSET":[{"SERIES_CODE":"X","NAME_OF_TIME_SERIES":name,"UNIT":unit,"FREQUENCY":"DAILY","CATEGORY":"","LAST_UPDATE":20261130,
                        "VALUES":{"SURVEY_DATES":dates,"VALUES":vals}}]}
    json.dump(js, open(os.path.join(out,f),"w"))
dd = list(days(S,E)); bd = [d for d in dd if d.weekday()<5]
boj("Call","percent per annum",[int(d.strftime('%Y%m%d')) for d in dd],
    [None if d.weekday()>=5 else round(max(-0.05, (d.year-2023.5)*0.4),3) for d in dd],"boj_fm01.json")
boj("FX","Yen per U.S. Dollar",[int(d.strftime('%Y%m%d')) for d in dd],
    [None if d.weekday()>=5 else round(110+20*math.sin(d.toordinal()/400)+ (d.year-2016)*3,2) for d in dd],"boj_fm08.json")
months=[(y,m) for y in range(2016,2027) for m in range(1,13) if (y,m)<=(2026,10)]
boj("REER","CY 2020=100",[y*100+m for y,m in months],[round(100-(y-2020)*6+m*0.1,1) for y,m in months],"boj_fm09_real.json")
boj("NEER","CY 2020=100",[y*100+m for y,m in months],[round(100-(y-2020)*4,1) for y,m in months],"boj_fm09_nom.json")
# MOF
hdr="Date,1Y,2Y,3Y,4Y,5Y,6Y,7Y,8Y,9Y,10Y,15Y,20Y,25Y,30Y,40Y"
with open(os.path.join(out,"mof_hist.csv"),"w") as f:
    f.write("Interest Rate,,,,,,,,,,,,,,,(Unit : %)\n"+hdr+"\n1974/9/24,10.327,9.362,8.83,8.515,8.348,8.29,8.24,8.121,8.127,-,-,-,-,-,-\n")
    for d in bd:
        if d < dt.date(2026,11,1):
            t=(d.year-2016)/10; f.write(f"{d.year}/{d.month}/{d.day},"+",".join(f"{t*1.5+i*0.1:.3f}" for i in range(15))+"\n")
with open(os.path.join(out,"mof_curr.csv"),"w") as f:
    f.write("Interest Rate (November 2026),,,,,,,,,,,,,,,(Unit : %)\n"+hdr+"\n")
    for d in bd:
        if d >= dt.date(2026,11,1): f.write(f"{d.year}/{d.month}/{d.day},"+",".join(f"{1.6+i*0.1:.3f}" for i in range(15))+"\n")
    f.write(",,,,,,,,,,,,,,,\n\"  If you cannot download the latest csv data, please clear the browser's cache and download again.\",,,,,,,,,,,,,,,\n")
# OECD CPI (unsorted on purpose, like the real API)
cols="DATAFLOW,REF_AREA,FREQ,METHODOLOGY,MEASURE,UNIT_MEASURE,EXPENDITURE,ADJUSTMENT,TRANSFORMATION,TIME_PERIOD,OBS_VALUE,OBS_STATUS,UNIT_MULT,BASE_PER,DURABILITY,DECIMALS"
rows=[]
for e,g in (("_T",0.012),("_TXCP01_NRG",0.008)):
    for y in range(2015,2027):
        for m in range(1,13):
            if (y,m)>(2026,10): continue
            v=100*math.exp(g*((y-2015)*12+m)/12)
            rows.append(f"OECD.SDD.TPS:DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL(1.0),JPN,M,N,CPI,IX,{e},N,_Z,{y}-{m:02d},{v:.4f},A,,2015,,2")
rows=rows[120:]+rows[:120]
open(os.path.join(out,"oecd_cpi.csv"),"w").write(cols+"\r\n"+"\r\n".join(rows)+"\r\n")
cols2="DATAFLOW,FREQ,ADJUSTMENT,REF_AREA,SECTOR,COUNTERPART_SECTOR,TRANSACTION,INSTR_ASSET,ACTIVITY,EXPENDITURE,UNIT_MEASURE,PRICE_BASE,TRANSFORMATION,TABLE_IDENTIFIER,TIME_PERIOD,OBS_VALUE,REF_YEAR_PRICE,BASE_PER,CONF_STATUS,DECIMALS,OBS_STATUS,UNIT_MULT,CURRENCY"
r2=[]
for tr in ("G1","GY"):
    for y in range(2016,2027):
        for q in range(1,5):
            if (y,q)>(2026,3): continue
            v=(0.3 if tr=="G1" else 1.0)*math.sin(y+q) ; v=-8 if (y,q)==(2020,2) and tr=="G1" else v
            r2.append(f"OECD.SDD.NAD:DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD(1.1),Q,Y,JPN,S1,S1,B1GQ,_Z,_Z,_Z,PC,L,{tr},T0102,{y}-Q{q},{v:.6f},,,F,1,A,0,_Z")
open(os.path.join(out,"oecd_gdp.csv"),"w").write(cols2+"\r\n"+"\r\n".join(r2)+"\r\n")
for y in range(2016,2027):
    recs=[{"effectiveDate":d.isoformat(),"type":"EFFR","percentRate":round(max(0.08,(y-2016)*0.45),2)} for d in bd if d.year==y][::-1]
    json.dump({"refRates":recs},open(os.path.join(out,f"nyfed_{y}.json"),"w"))
