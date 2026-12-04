"""SQLite source register, evidence index and repeatable corpus import."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BITMAX = "C:377030"
KST = timezone(timedelta(hours=9))


def now():
    return datetime.now(KST).isoformat(timespec="seconds")


def home():
    return Path(os.environ.get("KOSDAQ_DATA", str(ROOT / "data"))).resolve()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def package():
    return zipfile.ZipFile(ROOT / "KOSDAQ_GraphRAG_Architecture_Package.zip")


def resource(name):
    packaged=ROOT/"research"/"resources"/name
    if packaged.is_file():
        return packaged.read_bytes()
    with package() as archive:
        return archive.read(name)


@contextmanager
def database():
    home().mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(home() / "research.sqlite3", timeout=25)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS entity(id TEXT PRIMARY KEY,name TEXT,type TEXT,aliases TEXT,data TEXT);
CREATE TABLE IF NOT EXISTS relation(id TEXT PRIMARY KEY,src TEXT REFERENCES entity,dst TEXT REFERENCES entity,
 kind TEXT,day TEXT,published TEXT,label TEXT,detail TEXT,amount TEXT,status TEXT,span TEXT,data TEXT);
CREATE INDEX IF NOT EXISTS rel_src ON relation(src,day);
CREATE INDEX IF NOT EXISTS rel_dst ON relation(dst,day);
CREATE TABLE IF NOT EXISTS document(id TEXT PRIMARY KEY,title TEXT,location TEXT,published TEXT,
 type TEXT,hash TEXT,state TEXT,content TEXT);
CREATE TABLE IF NOT EXISTS span(id TEXT PRIMARY KEY,doc TEXT REFERENCES document,anchor TEXT,body TEXT);
CREATE INDEX IF NOT EXISTS span_doc ON span(doc);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(id UNINDEXED,body, tokenize='trigram');
CREATE TABLE IF NOT EXISTS input(file TEXT,section TEXT,ref TEXT,state TEXT,detail TEXT,PRIMARY KEY(file,section,ref));
CREATE TABLE IF NOT EXISTS seed(id TEXT PRIMARY KEY,data TEXT);
CREATE TABLE IF NOT EXISTS setting(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS corp(code TEXT PRIMARY KEY,stock TEXT,name TEXT);
CREATE INDEX IF NOT EXISTS corp_stock ON corp(stock);
CREATE TABLE IF NOT EXISTS filing(receipt TEXT PRIMARY KEY,corp TEXT,stock TEXT,name TEXT,title TEXT,day TEXT,state TEXT,priority INTEGER);
CREATE INDEX IF NOT EXISTS filing_stock ON filing(stock,day);
CREATE TABLE IF NOT EXISTS run(id TEXT PRIMARY KEY,request_key TEXT UNIQUE,kind TEXT,args TEXT,state TEXT,
 progress TEXT,created TEXT,updated TEXT,checkpoint TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY,run TEXT REFERENCES run,at TEXT,state TEXT,msg TEXT);
CREATE TABLE IF NOT EXISTS candidate(id TEXT PRIMARY KEY,run TEXT,batch TEXT,kind TEXT,doc TEXT,body TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS coverage(id TEXT PRIMARY KEY,subject TEXT,kind TEXT,state TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS instrument_event(instrument TEXT,relation TEXT REFERENCES relation,PRIMARY KEY(instrument,relation));
CREATE TABLE IF NOT EXISTS amendment(new_doc TEXT,old_doc TEXT,field TEXT,status TEXT,PRIMARY KEY(new_doc,old_doc,field));
CREATE TABLE IF NOT EXISTS identity_map(batch TEXT,mention TEXT,actor TEXT REFERENCES entity,PRIMARY KEY(batch,mention));
CREATE TABLE IF NOT EXISTS security_map(batch TEXT,mention TEXT,instrument TEXT,PRIMARY KEY(batch,mention));
CREATE TABLE IF NOT EXISTS ledger_row(id TEXT,instrument TEXT,kind TEXT,day TEXT,published TEXT,span TEXT REFERENCES span,body TEXT,PRIMARY KEY(id,instrument));
CREATE TABLE IF NOT EXISTS discovery(receipt TEXT PRIMARY KEY,market TEXT,found TEXT,fetched TEXT);
CREATE TABLE IF NOT EXISTS assessment(document TEXT PRIMARY KEY REFERENCES document(id),receipt TEXT,provider TEXT,model TEXT,finished TEXT,result TEXT);
CREATE INDEX IF NOT EXISTS assessment_receipt ON assessment(receipt);
"""


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def setting(db, key, default=""):
    row = db.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def setval(db, key, value):
    db.execute("INSERT OR REPLACE INTO setting VALUES (?,?)", (key, str(value)))


def doc(db, key, title, loc, published, kind, fingerprint, state, body=""):
    db.execute("INSERT OR IGNORE INTO document VALUES (?,?,?,?,?,?,?,?)",
               (key, title, loc, published, kind, fingerprint, state, body))


def span(db, key, document, anchor, body):
    if db.execute("INSERT OR IGNORE INTO span VALUES (?,?,?,?)", (key, document, anchor, body)).rowcount:
        db.execute("INSERT INTO search VALUES (?,?)", (key, body))


def item(db, file, section, ref, state, detail=""):
    db.execute("INSERT OR REPLACE INTO input VALUES (?,?,?,?,?)", (file, section, str(ref), state, detail))


def gap(db, key, subject, kind, state, detail):
    db.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?)", (key, subject, kind, state, detail))


def entity(db, e):
    db.execute("INSERT OR IGNORE INTO entity VALUES (?,?,?,?,?)",
               (e["id"], e["name"], e["type"], dump(e.get("aliases", [])), dump(e)))


def add_relation(db, e, published, evidence, status):
    amount = e.get("amountEok")
    amount = format(Decimal(str(amount)) * 100000000, "f") if amount is not None else None
    db.execute("INSERT OR IGNORE INTO relation VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (e["id"], e["source"], e["target"], e["kind"], e.get("date"), published, e["label"],
                e.get("detail", ""), amount, status, evidence, dump(e)))
    issuer = e.get("issuer")
    if not issuer and e["kind"] in {"cb","bw","refix","redeem","amend","exchange","calloption","rights"}:
        # Assign only an identified issuer; the direction of a repayment can be reversed.
        if BITMAX in (e["source"], e["target"]):
            issuer = BITMAX
        elif e["kind"] in {"cb","bw","rights"} and re.fullmatch(r"C:\d{6}", e["target"]):
            issuer = e["target"]
    if issuer:
        label=e["label"].upper()
        kind=next((k for k,word in (("EB","교환사채"),("BW","신주인수권부사채"),("CB","전환사채"))
                   if k in label or word in label),None)
        if not kind:
            kind={"cb":"CB","bw":"BW","refix":"CB","redeem":"CB","amend":"CB","exchange":"CB"}.get(e["kind"])
        for number in series(e["label"]):
            if kind:
                db.execute("INSERT OR IGNORE INTO instrument_event VALUES (?,?)",
                           (f"{issuer}:{kind}{number}", e["id"]))


def series(label):
    found = []
    for match in re.finditer(r"(\d+(?:[·ㆍ,]\d+)*)\s*회(?:차)?\s*(?:CB|BW|EB)?|\b(?:CB|BW|EB)\s*(\d+)", label, re.I):
        found.extend(re.findall(r"\d+", match[1] or match[2]))
    return list(dict.fromkeys(found))


def markdown(db, key, title, text, location, published, kind="조사 기록"):
    doc(db, key, title, location, published, kind, digest(text.encode()), "기록 보존", text)
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            span(db, f"{key}@{i}", key, f"{i}행", line)


def seed_case(db, z):
    register = json.loads(z.read("Research_Seed_Register.json"))
    for r in register["records"]:
        key = r["id"]
        db.execute("INSERT OR REPLACE INTO seed VALUES (?,?)", (key, dump(r)))
        doc(db, key, r["title"], r["source_url"], r.get("document_published_at"), "조사 시드",
            digest(dump(r).encode()), r["verification_status"], dump(r))
        span(db, key + "@summary", key, "설계 ZIP 조사 요약", r["factual_summary"])
        item(db, "Research_Seed_Register.json", "records", key, "색인")
        for i, question in enumerate(r.get("next_collection_required", [])):
            gap(db, f"{key}/{i}", key, "후속 조사", "확인 대기", question)
    for filename in ("Won_Youngsik_Bitmax_Chronology.md","KOSDAQ_GraphRAG_LLM_Architecture.md"):
        markdown(db, "zip/" + filename, filename, z.read(filename).decode("utf-8-sig"), filename,
                 "2026-12-03", "패키지 문서")
    seed_calculation(db,json.loads(z.read("Bitmax_CB6_Plan_Calculation.json")))


def seed_calculation(db,calc):
    setval(db, "plan", dump(calc))
    # Row references were checked against the KIND filing. Derived notes are labelled separately.
    d = "KIND-CB6-0428"
    doc(db, d, "비트맥스 제6회 전환사채 발행결정", calc["source_url"], "2026-04-28",
        "공식 공시 대조표", "", "원문 표 대조", "")
    labels = {"face":("2. 권면총액","6회차 발행계획 61,650,000,000원"),
              "shares":("9. 전환에 관한 사항","전환가 2,612원, 공시 전환가능 주식 23,602,603주"),
              "base":("미상환 주권 관련 사채 표, 기발행주식 총수","기발행 10,694,360주"),
              "cash":("납입방법 표, 4행","현금 납입계획 800,000,000원"),
              "repay":("조달자금의 구체적 사용 목적, 4행","라르고스브릭2호 보유 4회 CB 800,000,000원 상환 예정"),
              "cancel":("미상환 주권 관련 사채 표, 각주","대용납입된 구 사채 60,850,000,000원 등록말소 예정")}
    for i, leg in enumerate(calc["old_principal_legs"], 1):
        labels[leg["old_series"]] = (f"납입방법 표 {i}행 · 미상환 사채 표 {i}행",
            f"{leg['old_series']} 대용납입 {int(leg['principal_krw']):,}원 · 종전 전환가 {int(leg['old_conversion_price_krw']):,}원")
    for k, (anchor, note) in labels.items():
        span(db, d+"@"+k, d, anchor, note)
    for key,src,dst,kind,label,sid,amt in [
        ("plan","F:버덴트아우룸2호",BITMAX,"cb","6회 CB 발행계획","face","616.5"),
        ("repay",BITMAX,"F:라르고스브릭2호","redeem","4회 CB 현금상환 계획","repay","8")]:
        add_relation(db,dict(id="KIND:0428:"+key,source=src,target=dst,kind=kind,date="2026-04-28",
                     label=label,detail=labels[sid][1],amountEok=amt,issuer=BITMAX),"2026-04-28",d+"@"+sid,"공시 원문 대조 · 계획")
    for code in (BITMAX,"C:016670"):
        row=db.execute("SELECT name FROM entity WHERE id=?", (code,)).fetchone()
        if row:
            gap(db, "history/"+code, row[0],"공시 전체 이력","수집 대기","확보 가능한 최초 공시부터 본문·첨부·정정을 대조")
    gap(db,"H17/primary",BITMAX,"정정 원문","원문 미확보","20261201000257 · 제6회 CB 최신 조건 검토")
    db.execute("INSERT OR IGNORE INTO filing VALUES (?,?,?,?,?,?,?,?)",
               ("20261201000257","", "377030","비트맥스","[기재정정] 주요사항보고서(전환사채권발행결정, 제6회)","2026-12-01","원문 미확보",1))


def initialize():
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        from .agents import install
        install(db)
        from .research import seed_public
        graphfile = ROOT / "관계도/graph_data.json"
        if not graphfile.exists():
            seed_public(db,standalone=True)
            return
        gbytes = graphfile.read_bytes()
        h = digest(gbytes)
        if setting(db,"import_complete") == h:
            seed_public(db)
            return
        if setting(db,"import_complete"):
            raise RuntimeError("기존 그래프가 바뀌었습니다. KOSDAQ_DATA에 새 폴더를 지정해 새 기준선을 만드세요.")
        g = json.loads(gbytes)
        day = g["meta"]["updated"]
        path = "관계도/graph_data.json"
        doc(db, "legacy", "원영식 관계도 원장", path, day, "조사 기록", h, "기록 보존")
        for e in g["nodes"]:
            entity(db,e)
            span(db, "node/"+e["id"], "legacy", e["id"], dump(e))
            item(db,path,"nodes",e["id"],"색인")
        for e in g["edges"]:
            key = "edge/"+e["id"]
            span(db,key,"legacy",e["id"],e["label"]+" · "+e.get("detail",""))
            # This is the publication date of the local observation, not a guessed filing date.
            add_relation(db,e,day,key,"기존 조사 · "+e["status"])
            item(db,path,"edges",e["id"],"색인")
        for r in g["eras"]:
            item(db,path,"eras",r["id"],"보존",dump(r))
        item(db,path,"meta","meta","보존",dump(g["meta"]))
        for folder in ("reports","research_notes"):
            for p in sorted((ROOT/folder).rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(ROOT).as_posix()
                if p.suffix==".md":
                    body = p.read_text(encoding="utf-8-sig")
                    markdown(db,rel,body.splitlines()[0].lstrip("# "),body,rel,day)
                    item(db,rel,"file",rel,"색인")
                elif p.suffix==".json":
                    data=json.loads(p.read_bytes())
                    doc(db,rel,p.name,rel,day,"조사 데이터",digest(p.read_bytes()),"기록 보존")
                    for section, records in data.items():
                        for i,r in enumerate(records):
                            ref = str(r.get("id",r.get("from","")))
                            target = ref if db.execute("SELECT 1 FROM entity WHERE id=? UNION SELECT 1 FROM relation WHERE id=?",(ref,ref)).fetchone() else g["meta"].get("idMap",{}).get(ref)
                            state = ("원장 연결" if target else "대조 필요") if section in {"nodes","edges"} else "변경 이력"
                            item(db,rel,section,i,state,dump({"original":r,"target":target}))
                            if state=="대조 필요":
                                gap(db,f"{rel}/{section}/{i}",ref,"원장 ID 대조",state,rel)
        with zipfile.ZipFile(ROOT/"reports.zip") as backup:
            for info in backup.infolist():
                if info.is_dir():
                    continue
                p=ROOT/info.filename
                same=p.is_file() and digest(p.read_bytes())==digest(backup.read(info))
                item(db,"reports.zip","archive",info.filename,"동일 사본" if same else "대조 필요")
        with package() as z:
            for f in json.loads(z.read("MANIFEST.json"))["files"]:
                if digest(z.read(f["name"])) != f["sha256"]:
                    raise ValueError("패키지 해시 불일치 "+f["name"])
                item(db,"설계 ZIP","manifest",f["name"],"해시 일치",f["sha256"])
            seed_case(db,z)
        setval(db,"import_complete",h)
        seed_public(db)

