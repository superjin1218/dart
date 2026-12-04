"""Deterministic evidence inventory and grounded projections from disclosure candidates."""
import json
import re

from .store import add_relation, digest, dump, entity, gap, item, rows

NUMBER=re.compile(r"(?<![\d.,])(?:제\s*)?\d[\d,]*(?:\.\d+)?\s*(?:조\s*원|억\s*원|백만\s*원|천\s*원|원|%|％|회차|회|주|억|BTC)(?![A-Za-z])",re.I)


def audit_block(db, doc_id, sid, text):
    values=[dict(text=m.group().strip(),start=m.start(),end=m.end()) for m in NUMBER.finditer(text)]
    item(db,doc_id,"source_span",sid,"원문 보존 · 대조 대기",dump(values))


def local_ids(value):
    kinds={"entity_mentions":"mention_id","instrument_mentions":"instrument_local_id",
           "assertion_candidates":"candidate_id","term_candidates":"term_local_id","event_candidates":"event_local_id",
           "research_gaps":"gap_id","conflicts":"conflict_id"}
    found={}
    for key,field in kinds.items():
        for record in value.get(key,[]):
            identity=record[field]
            if not identity or identity in found:
                raise ValueError("문서 로컬 ID 중복")
            found[identity]=key
    def walk(v):
        if isinstance(v,list):
            for child in v:
                walk(child)
        if not isinstance(v,dict):
            return
        for k,child in v.items():
            if k in ("issuer_mention_id","entity_mention_id","payer_mention_id","payee_mention_id","subject_mention_id") and child is not None and found.get(child)!="entity_mentions":
                raise ValueError("주체 참조 오류")
            if k=="instrument_local_id" and child is not None and found.get(child)!="instrument_mentions":
                raise ValueError("증권 참조 오류")
            if k in ("subject_local_id","reference_id") and child is not None and child not in found:
                raise ValueError("로컬 참조 오류")
            if k in ("reference_ids","supporting_candidate_ids","target_local_ids","local_candidate_ids","instrument_local_ids") and any(x not in found for x in child):
                raise ValueError("복수 로컬 참조 오류")
            walk(child)
    walk(value)


def project(db,doc_id,batch,output,blocks):
    """Only project identities backed by a registry ID and relationships with exact source wording."""
    from .jobs import enqueue
    doc=db.execute("SELECT published,title FROM document WHERE id=?",(doc_id,)).fetchone()
    mapping={}
    for m in output["entity_mentions"]:
        for identifier in m["identifiers"]:
            val=identifier["value"]
            if not any(val in blocks.get(s,"") for s in identifier["evidence_span_ids"]):
                continue
            if identifier["namespace"]=="DART_CORP_CODE":
                hit=db.execute("SELECT * FROM corp WHERE code=?",(val,)).fetchone()
            elif identifier["namespace"]=="KRX_STOCK_CODE":
                hit=db.execute("SELECT * FROM corp WHERE stock=?",(val,)).fetchone()
            else:
                continue
            if not hit or m["surface_name"].replace(" ","") not in hit["name"].replace(" ",""):
                continue
            actor="C:"+hit["stock"] if hit["stock"] else "DART:"+hit["code"]
            entity(db,dict(id=actor,name=hit["name"],type="listed" if hit["stock"] else "private",aliases=[],corp_code=hit["code"]))
            mapping[m["mention_id"]]=actor
            db.execute("INSERT OR REPLACE INTO identity_map VALUES (?,?,?)",(batch,m["mention_id"],actor))
            break
        if m["mention_id"] not in mapping:
            gap(db,batch+"/identity/"+m["mention_id"],m["surface_name"],"신원·전체 이력","식별 대조 필요",
                "원문 구간 "+", ".join(m["evidence_span_ids"]))
    known={"EQUITY_INTEREST","FUND_PARTICIPATION","SERVES_AS_DIRECTOR","REPRESENTS","MANAGES","DELEGATES_VOTING_TO"}
    for a in output["assertion_candidates"]:
        src=mapping.get(a["subject_local_id"]);dst=mapping.get(a["object"]["reference_id"])
        # A model quote alone cannot verify the meaning of a financial/legal relationship.
        if src and dst and a["predicate"] in known:
            item(db,doc_id,"identity_pair",batch+"/"+a["candidate_id"],"주체 식별 · 관계 검토 대기",dump([src,dst]))
    scoped=db.execute("""SELECT 1 FROM filing f JOIN coverage c ON c.id='history/C:'||f.stock
                        WHERE f.receipt=? LIMIT 1""",(doc_id.split("/")[1],)).fetchone()
    if scoped:
        for actor in set(mapping.values()):
            enqueue(db,"history",{"subject":actor},"history/"+actor)
            if not db.execute("SELECT 1 FROM coverage WHERE id=?",("history/"+actor,)).fetchone():
                gap(db,"history/"+actor,actor,"주체 전체 이력","수집 대기","공식 식별자 확인 · 연결 주체 전체 이력")


def record_review(db,row,data,source,event_day):
    """Make a reviewed mention usable by subsequent instrument and event reviews."""
    kind,batch=row["kind"],row["batch"]
    if kind=="entity_mentions":
        if not source or not db.execute("SELECT 1 FROM entity WHERE id=?",(source,)).fetchone():
            raise ValueError("원장 주체 ID를 선택해 신원을 확인하세요.")
        db.execute("INSERT OR REPLACE INTO identity_map VALUES (?,?,?)",(batch,data["mention_id"],source))
        return
    if kind=="instrument_mentions":
        actor=db.execute("SELECT actor FROM identity_map WHERE batch=? AND mention=?",(batch,data["issuer_mention_id"])).fetchone()
        if not actor:
            raise ValueError("발행 주체의 신원 대조가 먼저 필요합니다.")
        series=str(data.get("series_label") or "")
        number=re.fullmatch(r"(?:제\s*)?(\d+)\s*(?:회(?:차)?)?",series)
        label=number[1] if number else series.strip()
        if not label or len(label)>120:
            raise ValueError("증권 회차·명칭 대조 필요")
        security=actor[0]+":"+data["kind"]+label
        db.execute("INSERT OR REPLACE INTO security_map VALUES (?,?,?)",(batch,data["instrument_local_id"],security))
        return
    if kind not in ("term_candidates","event_candidates"):
        return
    mentions=[data["instrument_local_id"]] if kind=="term_candidates" else data["instrument_local_ids"]
    for mention in mentions:
        result=db.execute("SELECT instrument FROM security_map WHERE batch=? AND mention=?",(batch,mention)).fetchone()
        if not result:
            raise ValueError("해당 증권의 발행사·회차 대조가 먼저 필요합니다.")
        day=(event_day.isoformat() if event_day else (data["time"]["occurred_at"]["value"] or data["time"]["observed_as_of"]["value"]))
        if not day:
            raise ValueError("근거에서 확인한 사건일 또는 관측일이 필요합니다.")
        published=db.execute("SELECT published FROM document WHERE id=?",(row["doc"],)).fetchone()[0]
        db.execute("INSERT OR IGNORE INTO ledger_row VALUES (?,?,?,?,?,?,?)",
                   (row["id"],result[0],kind,day,published,data["evidence_span_ids"][0],dump(data)))

