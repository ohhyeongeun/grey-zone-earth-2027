"""WDI 2023 seed and scenario geography. Run against SQLite."""
import json
from pathlib import Path

from sqlalchemy import Engine

ROOT=Path(__file__).resolve().parent

PROVINCES="""KOR-11 서울 Seoul 37.57 126.98
KOR-26 부산 Busan 35.18 129.08
KOR-27 대구 Daegu 35.87 128.60
KOR-28 인천 Incheon 37.46 126.71
KOR-29 광주 Gwangju 35.16 126.85
KOR-30 대전 Daejeon 36.35 127.38
KOR-31 울산 Ulsan 35.54 129.31
KOR-50 세종 Sejong 36.48 127.29
KOR-41 경기 Gyeonggi 37.29 127.05
KOR-42 강원 Gangwon 37.88 127.73
KOR-43 충북 Chungbuk 36.64 127.49
KOR-44 충남 Chungnam 36.66 126.67
KOR-45 전북 Jeonbuk 35.82 127.11
KOR-46 전남 Jeonnam 34.82 126.46
KOR-47 경북 Gyeongbuk 36.57 128.51
KOR-48 경남 Gyeongnam 35.24 128.69
KOR-49 제주 Jeju 33.49 126.53
USA-CA 캘리포니아 California 38.58 -121.49
JPN-13 도쿄 Tokyo 35.69 139.69
CHN-BJ 베이징 Beijing 39.90 116.41"""
GATES="""HORMUZ 호르무즈 26.6 56.3
MALACCA 말라카 3 101
SUEZ 수에즈 30.5 32.3
PANAMA 파나마 9.1 -79.7
BAB_EL_MANDEB 바브엘만데브 12.6 43.3
GIBRALTAR 지브롤터 35.96 -5.6
BOSPORUS 보스포루스 41.1 29.06
TAIWAN 대만해협 24 119
DOVER 도버 51 1.5
NSR 북극항로 74 110"""
COMPANIES="""Samsung-Electronics KOR SEMICONDUCTOR
Hanwha-Aerospace KOR DEFENSE
TSMC TWN SEMICONDUCTOR
NVIDIA USA SEMICONDUCTOR
ExxonMobil USA ENERGY_SMR
Maersk DNK SHIPPING
Mitsubishi-Heavy-Industries JPN DEFENSE
JPMorgan-Chase USA FINANCE"""

def seed(db):
    db.execute("""INSERT OR IGNORE INTO rw_data_sources
    VALUES ('WDI23','World Bank WDI 2023','https://data.worldbank.org/','CC-BY-4.0','ANNUAL','2026-12-18')""")
    entity="INSERT OR IGNORE INTO rw_entities VALUES(?,?,?,?,?,?,?,?,?,?)"
    unit="""INSERT OR IGNORE INTO rw_admin_units
    (unit_id,country_id,parent_unit_id,adm_level,name_ko,name_en,lat,lon) VALUES (?,?,?,?,?,?,?,?)"""
    for iso,_,ko,en,region,capital,lat,lon,gdp,pop,status in json.loads((ROOT/'countries.json').read_text('utf8')):
        kind={'AUTONOMOUS':'AUTONOMOUS_TERRITORY','DISPUTED':'DISPUTED_REGION'}.get(status,status)
        db.execute(entity,(iso,kind,status,en,ko,None,region,lat,lon,json.dumps({"capital":capital})))
        db.execute(unit,(iso,iso,None,0,ko,en,lat,lon))
        for code,value,measure,indicator in [('GDP_NOMINAL',gdp,'USD_BN','NY.GDP.MKTP.CD'),('POP_TOTAL_M',pop,'MILLION','SP.POP.TOTL')]:
            db.execute("""INSERT OR IGNORE INTO rw_observations VALUES
            (?,?,?,?,NULL,?,?,'2023-12-31','2026-12-16','2026-12-18','WDI23',?,?,?)""",
            ('WDI23_'+iso+code,iso,code,value,measure,'USD' if code=='GDP_NOMINAL' else None,indicator,
             'VERIFIED' if value is not None else 'UNVERIFIED','OBSERVED' if value is not None else 'UNKNOWN'))
    for line in GATES.splitlines():
        code,ko,x,y=line.split()
        db.execute(entity,('CHOK_'+code,'CHOKEPOINT','MARITIME',code,ko,None,None,x,y,'{}'))
    for line in COMPANIES.splitlines():
        name,iso,industry=line.split()
        db.execute(entity,('CORP_'+name,'PUBLIC_CORP','LISTED',name,name,iso,None,None,None,json.dumps({"industry":industry})))
    for line in PROVINCES.splitlines():
        uid,ko,en,x,y=line.split()
        iso=uid[:3]
        code={'KOR':'KR','JPN':'JP','USA':'US','CHN':'CN'}[iso]+uid[3:]
        db.execute("""INSERT OR IGNORE INTO rw_provinces
        (province_id,country_id,adm1_code,name_en,name_ko,lat,lon) VALUES(?,?,?,?,?,?,?)""",(uid,iso,code,en,ko,x,y))
        db.execute(unit,(uid,iso,iso,1,ko,en,x,y))
    db.execute(unit,('KOR-30-230','KOR','KOR-30',2,'대덕구','Daedeok',36.35,127.42))
    db.execute(unit,('KOR-30-230-540','KOR','KOR-30-230',3,'신탄진동','Sintanjin',36.45,127.43))

def prepare_database(engine: Engine):
    raw=engine.raw_connection()
    try:
        db=raw.driver_connection
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='sim_worlds'").fetchone():
            import sqlite3
            stmt=''
            for filename in ('schema.sql','schema_provinces.sql','schema_admin_hierarchy.sql'):
                for line in (ROOT/filename).read_text('utf8').splitlines(True):
                    stmt+=line
                    if sqlite3.complete_statement(stmt):
                        db.execute(stmt)
                        stmt=''
        seed(db)
        raw.commit()
    except BaseException:
        raw.rollback()
        raise
    finally:
        raw.close()

if __name__=='__main__':
    from tick_orchestrator import db_engine
    prepare_database(db_engine)
