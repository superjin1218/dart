"""Local HTTP entry point for the disclosure research workspace."""
import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import collector, jobs, model, query, findings
from .store import BITMAX, ROOT, add_relation, database, digest, dump, entity, gap, initialize, now, resource, rows, setting, setval

WEB=ROOT/"web"
Snapshot=Literal["public","reconstructed"]


@asynccontextmanager
async def lifecycle(app):
    initialize()
    from .register import enrich
    with database() as db:
        enrich(db)
    jobs.start()
    yield
    jobs.stop()


app=FastAPI(title="공시연구소",version="1.0",lifespan=lifecycle)


@app.middleware("http")
async def local_only(request:Request,next_):
    host=request.url.hostname
    if host not in {"localhost","127.0.0.1","::1","testserver"}:
        return JSONResponse({"detail":"로컬 주소로 접속하세요."},status_code=403)
    origin=request.headers.get("origin")
    if request.method not in ("GET","HEAD","OPTIONS") and origin and (urlsplit(origin).netloc!=request.headers.get("host")):
        return JSONResponse({"detail":"같은 로컬 화면에서 요청하세요."},status_code=403)
    return await next_(request)


def cutoff(day):
    return (day or date.fromisoformat(now()[:10])).isoformat()


def missing(value):
    if value is None:
        raise HTTPException(404,"기록을 찾을 수 없습니다.")
    return value


@app.get("/")
def index():
    return FileResponse(WEB/"index.html")


app.mount("/static",StaticFiles(directory=WEB),name="static")


@app.get("/v1/status")
def status():
    with database() as db:
        backend=setting(db,"model_provider","codex")
        return dict(**query.overview(db),clock=now(),market_through=setting(db,"market_through") or None,
            dart=bool(collector.dart_key()),provider=backend,model=model.api_model() if backend=="api" else model.MODEL,effort="medium",history_targets=int(setting(db,"history_targets","0")),
            jobs=rows(db,"SELECT state,count(*) AS n FROM run GROUP BY state"),revision=query.revision(db))


@app.get("/v1/auth")
def auth():
    backend=model.provider()
    return dict(dart=bool(collector.dart_key()),codex=model.auth(),api_key=bool(model.api_key()),
                provider=backend,model=model.api_model() if backend=="api" else model.MODEL,effort="medium")


class ProviderChoice(BaseModel):
    provider:Literal["codex","api"]


@app.post("/v1/provider")
def choose_provider(body:ProviderChoice):
    with database() as db:
        setval(db,"model_provider",body.provider)
    return {"provider":body.provider}


@app.get("/v1/entities")
def entities(q:str=Query("",max_length=160)):
    with database() as db:
        return query.entities(db,q)


@app.get("/v1/entities/{subject:path}/network")
def network(subject:str,public_cutoff:date|None=None,snapshot_mode:Snapshot="reconstructed",hops:int=Query(1,ge=1,le=6),include_drafts:bool=False):
    with database() as db:
        return missing(query.network(db,subject,cutoff(public_cutoff),snapshot_mode,hops,include_drafts))


@app.get("/v1/instruments")
def instruments(subject:str=BITMAX):
    with database() as db:
        return rows(db,"""SELECT instrument,count(*) as n FROM (
            SELECT instrument FROM instrument_event UNION ALL SELECT instrument FROM ledger_row
            UNION ALL SELECT DISTINCT instrument FROM security_map WHERE instrument NOT IN (SELECT instrument FROM ledger_row)
            ) WHERE substr(instrument,1,?)=? GROUP BY instrument ORDER BY instrument""",
                    (len(subject)+1,subject+":"))


@app.get("/v1/entities/{subject:path}/history")
def actor_history(subject:str,public_cutoff:date|None=None,snapshot_mode:Snapshot="reconstructed",offset:int=Query(0,ge=0)):
    with database() as db:
        ent=missing(db.execute("SELECT name,aliases FROM entity WHERE id=?",(subject,)).fetchone())
        names=list(dict.fromkeys([ent["name"],*json.loads(ent["aliases"])]))
        names=[n for n in names if len(n.strip())>=2]
        if subject.startswith("C:") and subject[2:].isdigit():
            names.append(subject[2:])
        clause=" OR ".join("instr(s.body,?)>0" for n in names) or "0"
        base=" FROM span s JOIN document d ON d.id=s.doc WHERE ("+clause+")"
        args=list(names)
        if snapshot_mode=="public":
            base+=" AND d.published<=?"
            args.append(cutoff(public_cutoff))
        total=db.execute("SELECT count(*)"+base,args).fetchone()[0]
        hits=rows(db,"SELECT s.id,s.anchor,s.body,d.title,d.location,d.published,d.type"+base+
            " ORDER BY d.published DESC,s.rowid LIMIT 60 OFFSET ?",(*args,offset))
        return {"total":total,"sources":hits,"offset":offset,"aliases":names,"identity_status":"이름 일치 자료 · 당사자 확인 필요"}


@app.get("/v1/instruments/{instrument}/ledger")
def ledger(instrument:str,public_cutoff:date|None=None,snapshot_mode:Snapshot="reconstructed"):
    with database() as db:
        return query.ledger(db,instrument,cutoff(public_cutoff),snapshot_mode)


@app.get("/v1/scenario")
def scenario(price:str=Query("2612",max_length=24),percent:str=Query("100",max_length=16)):
    with database() as db:
        try:
            if not all(re.fullmatch(r"\d{1,16}(?:\.\d{1,8})?",n) for n in (price,percent)):
                raise ValueError("십진수로 입력하세요.")
            return query.scenario(db,price,percent)
        except (ValueError,InvalidOperation) as exc:
            raise HTTPException(422,str(exc)) from None


@app.get("/v1/findings/{finding:path}/evidence")
def evidence(finding:str):
    with database() as db:
        out=query.evidence(db,finding)
        if out is None:
            rel=db.execute("SELECT span FROM relation WHERE id=?",(finding,)).fetchone()
            out=query.evidence(db,rel[0]) if rel else None
        if out is None:
            for card in findings.flags(db,BITMAX,cutoff(None)):
                if card["id"]==finding:
                    return {**card,"support":[query.evidence(db,k) for k in card["evidence"]],
                            "counterevidence":[query.evidence(db,k) for k in card["counter"]]}
        return missing(out)


@app.get("/v1/findings")
def finding_cards(subject:str=BITMAX,public_cutoff:date|None=None):
    with database() as db:
        return findings.flags(db,subject,cutoff(public_cutoff))


@app.get("/v1/search")
def search(q:str=Query(min_length=1,max_length=500),public_cutoff:date|None=None,limit:int=Query(40,ge=1,le=200)):
    with database() as db:
        return query.lookup(db,q,cutoff(public_cutoff),limit)


@app.get("/v1/documents")
def documents(q:str="",offset:int=Query(0,ge=0)):
    with database() as db:
        return rows(db,"SELECT id,title,location,published,state,type FROM document WHERE instr(title,?)>0 ORDER BY published DESC,id LIMIT 100 OFFSET ?",(q,offset))


@app.get("/v1/document")
def document(id:str,offset:int=Query(0,ge=0),at:str|None=None):
    with database() as db:
        row=missing(db.execute("SELECT id,title,type,location,published,state,hash FROM document WHERE id=?",(id,)).fetchone())
        if at:
            pos=db.execute("SELECT count(*) FROM span WHERE doc=? AND rowid<(SELECT rowid FROM span WHERE id=? AND doc=?)",(id,at,id)).fetchone()[0]
            offset=max(0,pos-2)
        total=db.execute("SELECT count(*) FROM span WHERE doc=?",(id,)).fetchone()[0]
        return dict(**dict(row),spans=rows(db,"SELECT id,anchor,body FROM span WHERE doc=? ORDER BY rowid LIMIT 80 OFFSET ?",(id,offset)),total=total,offset=offset)


@app.get("/v1/filings")
def filings(q:str="",offset:int=Query(0,ge=0)):
    with database() as db:
        where=" WHERE instr(stock,?) OR instr(name,?) OR instr(title,?) OR instr(receipt,?)"
        args=(q,)*4
        return dict(total=db.execute("SELECT count(*) FROM filing"+where,args).fetchone()[0],
            items=rows(db,"SELECT * FROM filing"+where+" ORDER BY day DESC,receipt DESC LIMIT 100 OFFSET ?",(*args,offset)))


@app.get("/v1/comparison")
def comparison(before:str,after:str,offset:int=Query(0,ge=0)):
    from difflib import SequenceMatcher
    with database() as db:
        def parts(key):
            missing(db.execute("SELECT 1 FROM document WHERE id=?",(key,)).fetchone())
            return rows(db,"SELECT id,anchor,body FROM span WHERE doc=? ORDER BY rowid",(key,))
        a,b=parts(before),parts(after)
        if not a or not b:
            raise HTTPException(409,"두 문서 모두 판독 가능한 원문 구간이 필요합니다.")
        matcher=SequenceMatcher(None,[r["body"] for r in a],[r["body"] for r in b])
        output=[];count=0
        for tag,ai,aj,bi,bj in matcher.get_opcodes():
            if tag=="equal":
                continue
            for n in range(max(aj-ai,bj-bi)):
                if offset<=count<offset+60:
                    output.append({"change":tag,"before":a[ai+n] if ai+n<aj else None,"after":b[bi+n] if bi+n<bj else None})
                count+=1
        return {"before":before,"after":after,"total":count,"rows":output,"offset":offset}


@app.get("/v1/comparable")
def comparable():
    with database() as db:
        return rows(db,"""SELECT id,title,published FROM document d WHERE EXISTS(SELECT 1 FROM span WHERE doc=d.id)
                        ORDER BY CASE WHEN type IN ('공시 원문','공식 공시 대조표') THEN 0 ELSE 1 END,published DESC,title""")


def filing_prefix(receipt):
    if receipt.startswith("KIND-"):
        return "kind/case-"+receipt.removeprefix("KIND-")+"/"
    return "dart/"+receipt+"/"


@app.get("/v1/filings/{receipt}/detail")
def filing_detail(receipt:str):
    with database() as db:
        f=missing(db.execute("SELECT * FROM filing WHERE receipt=?",(receipt,)).fetchone())
        timing=db.execute("SELECT * FROM discovery WHERE receipt=?",(receipt,)).fetchone()
        versions=rows(db,"SELECT * FROM assessment WHERE receipt=? ORDER BY finished DESC,rowid DESC",(receipt,))
        for version in versions:
            version["result"]=json.loads(version["result"])
        prefix=filing_prefix(receipt)
        documents=rows(db,"SELECT id,title,state,location FROM document WHERE substr(id,1,?)=? ORDER BY rowid DESC",(len(prefix),prefix))
        return dict(**dict(f),timing=dict(timing) if timing else {},analyses=versions,documents=documents,
                    amendments=rows(db,"SELECT * FROM amendment WHERE new_doc=? OR old_doc=?",(receipt,receipt)))


@app.get("/v1/filings/{receipt}/report")
def draft_report(receipt:str):
    from .research import report_text
    from fastapi.responses import PlainTextResponse
    with database() as db:
        f=missing(db.execute("SELECT * FROM filing WHERE receipt=?",(receipt,)).fetchone())
        a=db.execute("SELECT result FROM assessment WHERE receipt=? ORDER BY finished DESC,rowid DESC LIMIT 1",(receipt,)).fetchone()
        from . import agents
        draft=report_text(f,json.loads(a[0])) if a else (
            "# 금융감독원 조사 요청 초안\n\n"+f["name"]+" · "+f["title"]+" · "+receipt+
            "\n공시일 "+f["day"]+" · 전체 공시 분석 대기\n")
        linked=[w for w in agents.warnings(db) if w["receipt"]==receipt
                or any(h["receipt"]==receipt for h in w.get("history",[]))]
        if not a and not linked:
            raise HTTPException(404,"공시 분석과 검증 근거를 기다리고 있습니다.")
        for warning in linked:
            for change in warning.get("history",[]):
                if change["receipt"]!=receipt:
                    continue
                d=change["details"]
                draft+="\n\n## 에이전트 검증 기록\n\n"+change["status"]+" · "+change["updated"]+"\n\n"
                for label,key in [("시나리오","scenario"),("수혜 후보","beneficiary"),("주주 영향","impact"),("대안 설명","alternative")]:
                    draft+=label+" · "+str(d.get(key) or "미확인")+"\n\n"
                if d.get("match"):
                    m=d["match"]
                    draft+="경로가 유사한 비교 사건 · "+m["case_id"]+" · "+m["case_title"]+"\n"+m.get("case_url","")+"\n\n"
                    for edge in m.get("matched_edges",[]):
                        draft+="공시에서 대조한 관계 · "+edge["source_label"]+" → "+edge["predicate"]+" → "+edge["target_label"]+"\n> "+edge["quote"]+"\n"+edge.get("url","")+"\n\n"
                    for edge in m.get("missing_edges",[]):
                        draft+="확인되지 않은 비교 경로 · "+" → ".join(edge[k] for k in ("role_from","relation","role_to"))+"\n"
                for c in d.get("conditions",[]):
                    draft+=c["label"]+" · "+c["state"]+"\n"
                    if c.get("quote"):
                        draft+="> "+c["quote"]+"\n"+c.get("url","")+"\n"
                    draft+="\n"
                basis=d.get("basis") or {}
                if basis.get("quote"):
                    draft+="판단 근거\n> "+basis["quote"]+"\n"+basis.get("url","")+"\n"
        return PlainTextResponse(draft)


@app.get("/v1/casebook")
def case_summaries(as_of:date|None=None,q:str=Query("",max_length=200),
                   investigation:Literal["핵심 거래 대조","일부만 대조","원문 미확보"]|None=None):
    from . import atlas
    day=as_of.isoformat() if as_of else None
    items=atlas.summaries(day)
    if investigation:
        items=[item for item in items if (item["investigation"] or {}).get("status")==investigation]
    tokens=q.casefold().split()
    if tokens:
        def matches(item):
            body=dump(atlas.detail(item["id"],day)).casefold()
            return all(token in body for token in tokens)
        items=[item for item in items if matches(item)]
    return items


@app.get("/v1/casebook/view",response_class=HTMLResponse)
@app.get("/v1/casebook/export",response_class=HTMLResponse)
def casebook_html(request:Request,as_of:date|None=None):
    from . import casebook
    headers={}
    if request.url.path.endswith("/export"):
        headers["Content-Disposition"]='attachment; filename="shareholder-casebook.html"'
    return HTMLResponse(casebook.html(as_of.isoformat() if as_of else None),headers=headers)


@app.get("/v1/casebook/{case_id}")
def case_detail(case_id:str,as_of:date|None=None):
    from . import atlas
    return missing(atlas.detail(case_id,as_of.isoformat() if as_of else None))


@app.get("/v1/research/{collection}")
def catalogue(collection:Literal["cases","patterns","skills"]):
    if collection=="skills":
        return [{"name":p.parent.name,"description":p.read_text(encoding="utf-8-sig")}
                for p in sorted((ROOT/"skills").glob("*/SKILL.md"))]
    from .research import catalogue as read
    return read(collection)


@app.get("/v1/research/patterns/{pattern_id}/skill")
def read_pattern_skill(pattern_id:str):
    from .replay import pattern_skill
    from .research import catalogue as read
    from fastapi.responses import PlainTextResponse
    pattern=missing(next((p for p in read("patterns") if p["id"]==pattern_id),None))
    return PlainTextResponse(pattern_skill(pattern))


@app.post("/v1/filings/{receipt}/recheck",status_code=202)
def recheck_filing(receipt:str,idempotency_key:str|None=Header(None,max_length=200)):
    from uuid import uuid4
    revision=idempotency_key or uuid4().hex
    request_key="filing-recheck/"+receipt+"/"+revision
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        prior=db.execute("SELECT id AS run_id,state FROM run WHERE request_key=?",(request_key,)).fetchone()
        if prior:
            return dict(prior)
        missing(db.execute("SELECT 1 FROM filing WHERE receipt=?",(receipt,)).fetchone())
        prefix=filing_prefix(receipt)
        source=db.execute("""SELECT id FROM document WHERE substr(id,1,?)=? AND type='공시 원문'
                             AND state IN ('본문 판독','부분 판독') ORDER BY rowid DESC LIMIT 1""",
                          (len(prefix),prefix)).fetchone()
        if not source:
            raise HTTPException(409,"재검증할 공시 원문을 먼저 확보하세요.")
        return accepted(db,"agents",{"document":source[0],"receipt":receipt,"revision":revision},request_key)


@app.get("/v1/filings/{receipt}/graph")
def filing_graph(receipt:str):
    from . import agents
    with database() as db:
        missing(db.execute("SELECT 1 FROM filing WHERE receipt=?",(receipt,)).fetchone())
        return agents.graph(db,receipt)


@app.get("/v1/warnings/revision")
def warning_revision():
    with database() as db:
        return [db.execute("SELECT coalesce(max(rowid),0) FROM warning_event").fetchone()[0],
                db.execute("SELECT coalesce(max(rowid),0) FROM pattern_signal").fetchone()[0],
                db.execute("SELECT coalesce(max(id),0) FROM warning_feedback").fetchone()[0]]


@app.get("/v1/warnings")
def warning_list(as_of:date|None=None):
    from . import agents
    with database() as db:
        return agents.warnings(db,as_of=as_of.isoformat() if as_of else None)


@app.get("/v1/warnings/{warning_id}/comparison")
def warning_comparison(warning_id:str,case_id:str=Query("",max_length=100),as_of:date|None=None):
    from . import agents, atlas
    with database() as db:
        day=as_of.isoformat() if as_of else None
        event=missing(next((w for w in agents.warnings(db,include_history=False,as_of=day) if w["id"]==warning_id), None))
        detail=event["details"]
        # Compare both graphs with only evidence public by this assessment's filing date.
        day=event["day"]
        match=detail.get("match") or {}
        selected=case_id or match.get("case_id")
        reference=atlas.detail(selected,day) if selected else None
        filing=agents.graph(db,event["receipt"],event["run_id"])
        filing.update(title=event["subject"]+" · "+event["receipt"])
        return {"as_of":day,"filing":filing,"case":reference,"case_id":selected,
                "match":match if selected==match.get("case_id") else {}}



class WarningFeedback(BaseModel):
    verdict:Literal["correct","incorrect","partial"]
    note:str=Field(min_length=1,max_length=2000)


@app.post("/v1/warnings/{warning_id}/feedback")
def warning_feedback(warning_id:str,body:WarningFeedback):
    from . import agents
    if not body.note.strip():
        raise HTTPException(422,"검토 근거를 입력하세요.")
    with database() as db:
        return missing(agents.feedback(db,warning_id,body.verdict,body.note.strip()))


@app.post("/v1/warnings/{warning_id}/recheck",status_code=202)
def recheck_warning(warning_id:str,idempotency_key:str|None=Header(None)):
    from uuid import uuid4
    from . import agents
    with database() as db:
        warning=missing(next((w for w in agents.warnings(db,include_history=False) if w["id"]==warning_id),None))
        revision=idempotency_key or uuid4().hex
        document=warning["details"]["document"]
        receipt=warning["details"]["source_receipt"]
        return accepted(db,"agents",{"document":document,"receipt":receipt,"revision":revision},
                        "recheck/"+warning_id+"/"+revision)


@app.get("/v1/coverage")
def coverage(q:str="",offset:int=Query(0,ge=0)):
    with database() as db:
        args=(q,)*3
        where=" WHERE instr(subject,?) OR instr(detail,?) OR instr(state,?)"
        return dict(total=db.execute("SELECT count(*) FROM coverage"+where,args).fetchone()[0],items=rows(db,"SELECT * FROM coverage"+where+" ORDER BY CASE WHEN id='H17/primary' THEN 0 ELSE 1 END,id LIMIT 100 OFFSET ?",(*args,offset)),
            imports=rows(db,"SELECT section,state,count(*) n FROM input GROUP BY section,state ORDER BY section,state"),
            unchecked=db.execute("SELECT count(*) FROM input WHERE state='' OR state IS NULL").fetchone()[0],
            dangling=db.execute("SELECT count(*) FROM relation r LEFT JOIN span s ON s.id=r.span WHERE s.id IS NULL").fetchone()[0])


@app.get("/v1/inputs")
def inputs(section:str="",offset:int=Query(0,ge=0)):
    with database() as db:
        return rows(db,"SELECT * FROM input WHERE (?='' OR section=?) ORDER BY file,section,ref LIMIT 100 OFFSET ?",(section,section,offset))


class Investigation(BaseModel):
    stock_code:str|None=Field(None,pattern=r"^\d{6}$")
    subject:str|None=Field(None,max_length=160)
    public_cutoff:date|None=None


def accepted(db,kind,args,key):
    try:
        rid=jobs.enqueue(db,kind,args,key)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None
    return dict(run_id=rid,state=db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone()[0])


@app.post("/v1/investigations",status_code=202)
def investigate(body:Investigation,idempotency_key:str|None=Header(None)):
    subject=("C:"+body.stock_code) if body.stock_code else body.subject
    if not subject:
        raise HTTPException(422,"종목코드 또는 주체 ID를 입력하세요.")
    with database() as db:
        if not re.fullmatch(r"C:\d{6}",subject) and not db.execute("SELECT 1 FROM entity WHERE id=?",(subject,)).fetchone():
            raise HTTPException(404,"주체를 찾을 수 없습니다.")
        return accepted(db,"history",{"subject":subject,"cutoff":cutoff(body.public_cutoff)},idempotency_key)


@app.post("/v1/filings/{receipt}/screen",status_code=202)
def screen(receipt:str,idempotency_key:str|None=Header(None)):
    if not re.fullmatch(r"\d{14}",receipt):
        raise HTTPException(422,"접수번호는 숫자 14자리입니다.")
    with database() as db:
        existing=db.execute("SELECT id FROM document WHERE id LIKE ? AND state IN ('본문 판독','부분 판독') ORDER BY rowid DESC LIMIT 1",("dart/"+receipt+"/%",)).fetchone()
        if existing:
            args={"document":existing[0],"receipt":receipt}
            jobs.enqueue(db,"assess",args,"assess/"+existing[0])
            return accepted(db,"agents",args,idempotency_key or "agents/"+existing[0])
        return accepted(db,"filing",{"receipt":receipt},idempotency_key or "filing/"+receipt)


@app.get("/v1/investigations")
def runs(offset:int=Query(0,ge=0)):
    with database() as db:
        return rows(db,"SELECT * FROM run ORDER BY updated DESC,rowid DESC LIMIT 100 OFFSET ?",(offset,))


@app.get("/v1/investigations/{rid}")
def run(rid:str):
    with database() as db:
        r=dict(missing(db.execute("SELECT * FROM run WHERE id=?",(rid,)).fetchone()))
        r["result"]=json.loads(r["checkpoint"])
        return r


@app.get("/v1/investigations/{rid}/events")
async def events(rid:str,request:Request,after:int=0,last_event_id:int|None=Header(None)):
    run(rid)
    async def stream():
        cursor=max(after,last_event_id or 0)
        while not await request.is_disconnected():
            with database() as db:
                records=rows(db,"SELECT * FROM log WHERE run=? AND id>? ORDER BY id",(rid,cursor))
                state=db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone()[0]
            for r in records:
                cursor=r["id"]
                yield f"id: {cursor}\ndata: {dump(r)}\n\n"
            if state not in ("queued","running"):
                break
            yield ": heartbeat\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(stream(),media_type="text/event-stream")


@app.post("/v1/investigations/{rid}/cancel")
def cancel(rid:str):
    with database() as db:
        r=missing(db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone())
        if r[0] in ("queued","running","waiting","retry"):
            jobs.event(db,rid,"cancelled","사용자 취소 · 확보한 근거 보존")
        return {"run_id":rid}


@app.post("/v1/investigations/{rid}/retry",status_code=202)
def retry(rid:str):
    with database() as db:
        r=missing(db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone())
        if r[0] in ("waiting","retry","failed","cancelled"):
            jobs.event(db,rid,"queued","재개 요청")
        return {"run_id":rid}


class Question(BaseModel):
    question:str=Field(min_length=1,max_length=1000)
    public_cutoff:date|None=None
    use_model:bool=True
    subject:str|None=None


@app.post("/v1/questions")
def ask(body:Question,idempotency_key:str|None=Header(None)):
    day=cutoff(body.public_cutoff)
    with database() as db:
        records,paths=findings.investigate_question(db,body.question,body.subject,day)
        out={"sources":records,"paths":paths,"statements":[],"state":"evidence_only","public_cutoff":day}
        if body.use_model and records:
            out.update(accepted(db,"answer",{"question":body.question,"cutoff":day,"evidence_ids":[r["id"] for r in records[:20]]},idempotency_key))
        return out


@app.get("/v1/candidates")
def candidates(offset:int=Query(0,ge=0),state:str="검토 대기"):
    with database() as db:
        return rows(db,"SELECT * FROM candidate WHERE status=? ORDER BY rowid LIMIT 100 OFFSET ?",(state,offset))


class Review(BaseModel):
    id:str
    decision:Literal["보류","기각","원문 대조"]
    note:str=Field(min_length=2,max_length=1000)
    source:str|None=None
    target:str|None=None
    event_day:date|None=Field(None,alias="date")
    new_identity:bool=False


@app.post("/v1/review")
def review(body:Review):
    with database() as db:
        r=missing(db.execute("SELECT * FROM candidate WHERE id=?",(body.id,)).fetchone())
        if r["status"]!="검토 대기":
            raise HTTPException(409,"이미 검토한 항목입니다.")
        data=json.loads(r["body"])
        spans=data.get("evidence_span_ids",[])
        if body.decision=="원문 대조":
            if not spans or any(not db.execute("SELECT 1 FROM span WHERE id=? AND doc=?",(s,r["doc"])).fetchone() for s in spans):
                raise HTTPException(422,"같은 공시의 근거 구간이 필요합니다.")
            from .checks import record_review
            try:
                if body.new_identity and r["kind"]=="entity_mentions" and not body.source:
                    prefix={"Person":"person","Partnership":"fund","Fund":"fund","PublicAuthority":"gov"}.get(data["entity_type"],"private")
                    body.source="M:"+digest(r["id"].encode())[:20]
                    entity(db,dict(id=body.source,name=data["surface_name"],type=prefix,aliases=[],summary=body.note))
                    jobs.enqueue(db,"history",{"subject":body.source},"history/"+body.source)
                record_review(db,r,data,body.source,body.event_day)
            except ValueError as exc:
                raise HTTPException(422,str(exc)) from None
            if r["kind"]=="assertion_candidates" and (body.source or body.target):
                if r["kind"]!="assertion_candidates" or not all((body.source,body.target,body.event_day)) or data["object"]["value_kind"]!="entity_mention":
                    raise HTTPException(422,"관계 후보, 양쪽 주체와 유효 날짜가 필요합니다.")
                if not all(db.execute("SELECT 1 FROM entity WHERE id=?",(k,)).fetchone() for k in (body.source,body.target)):
                    raise HTTPException(422,"주체 ID를 확인하세요.")
                for local,actor in [(data["subject_local_id"],body.source),(data["object"]["reference_id"],body.target)]:
                    if not db.execute("SELECT 1 FROM identity_map WHERE batch=? AND mention=? AND actor=?",(r["batch"],local,actor)).fetchone():
                        raise HTTPException(422,"해당 공시 구간의 주체 식별 결정을 먼저 확인하세요.")
                import yaml
                vocabulary=yaml.safe_load(resource("KOSDAQ_Ontology_v0_2.yaml"))["predicates"]
                if data["predicate"] not in vocabulary:
                    raise HTTPException(422,"온톨로지 관계 매핑이 필요합니다.")
                published=db.execute("SELECT published FROM document WHERE id=?",(r["doc"],)).fetchone()[0]
                add_relation(db,dict(id="review/"+body.id,source=body.source,target=body.target,kind=data["predicate"],
                    date=body.event_day.isoformat(),label=data["source_wording"],detail=body.note),published,spans[0],"공시 원문 대조")
        db.execute("UPDATE candidate SET status=? WHERE id=?",(body.decision,body.id))
        gap(db,"review/"+body.id,r["doc"],"후보 검토",body.decision,body.note)
        return {"state":body.decision}

