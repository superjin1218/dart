"""Durable local job queue. One process owns collection and one thread owns model calls."""
import json
import re
import threading
import time
import uuid
from datetime import date

from . import collector, model, query
from .store import BITMAX, database, dump, gap, now, rows, setval, setting

STOP=threading.Event()
THREADS=[]


class Cancelled(Exception):
    pass


def event(db,rid,state,msg):
    db.execute("UPDATE run SET state=?,progress=?,updated=? WHERE id=?",(state,msg,now(),rid))
    db.execute("INSERT INTO log(run,at,state,msg) VALUES (?,?,?,?)",(rid,now(),state,msg))


def enqueue(db,kind,args,key=None):
    key=key or uuid.uuid4().hex
    rid=uuid.uuid4().hex
    inserted=db.execute("INSERT OR IGNORE INTO run(id,request_key,kind,args,state,progress,created,updated) VALUES (?,?,?,?,?,?,?,?)",
                        (rid,key,kind,dump(args),"queued","접수",now(),now())).rowcount
    if inserted:
        event(db,rid,"queued","접수")
        return rid
    row=db.execute("SELECT id,kind,args FROM run WHERE request_key=?",(key,)).fetchone()
    if row["kind"]!=kind or json.loads(row["args"])!=args:
        raise ValueError("동일 요청 키에 다른 입력이 있습니다.")
    return row["id"]


def bootstrap(db):
    # Each lead collects a bounded event window for the issuer and identified peers.
    for day,stocks in collector.CASE_WINDOWS:
        for stock in stocks:
            enqueue(db,"leads",{"stock":stock,"day":day},f"leads/{stock}/{day}")
    enqueue(db,"filing",{"receipt":"20261201000257"},"filing/20261201000257")



def perform(kind,args,rid,check,progress):
    if kind=="market":
        collector.market(check,progress)
        return "시장 공시 목록 대조 완료"
    if kind=="recover":
        day=date.fromisoformat(args["day"])
        for market in ("Y","K"):
            collector.enumerate_dates(day,day,None,check,market_code=market)
        return "양 시장 중단 기간 대조 완료"
    if kind=="agents":
        from .agents import run
        run(args["document"],args["receipt"],check,progress,revision=args.get("revision",""))
        return "관계도와 시나리오 검증 완료"
    if kind=="leads":
        collector.case_filings(args,check,progress)
        return "사건과 거래상대방 공시 대조 완료"
    if kind=="assess":
        from .research import assess
        result=assess(args["document"],args["receipt"],check,progress)
        return f"인용 대조 완료 · {len(result['items'])}개 항목"
    if kind=="history":
        return collector.history(args,check,progress) or "공시 목록 대조 · 개별 원문 판독 진행"
    if kind=="filing":
        receipt=args["receipt"]
        with database() as db:
            have=db.execute("SELECT 1 FROM filing WHERE receipt=?",(receipt,)).fetchone()
        if not have:
            day=date.fromisoformat(receipt[:8])
            for market in ("Y","K"):
                collector.enumerate_dates(day,day,None,check,market_code=market)
            with database() as db:
                if not db.execute("SELECT 1 FROM filing WHERE receipt=?",(receipt,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO filing VALUES (?,?,?,?,?,?,?,?)",
                               (receipt,"","","발행인 식별 대기","접수번호 지정 공시",day.isoformat(),"접수번호 지정",1))
        raw=collector.request("document.xml",rcept_no=receipt)
        doc_id=collector.ingest(receipt,raw,check)
        with database() as db:
            enqueue(db,"agents",{"document":doc_id,"receipt":receipt},"agents/"+doc_id)
            enqueue(db,"assess",{"document":doc_id,"receipt":receipt},"assess/"+doc_id)
            enqueue(db,"extract",{"document":doc_id},"extract/"+doc_id)
        return "본문 판독 · 추출 후보 대조 대기"
    if kind=="extract":
        return model.extract(rid,args["document"],check,progress)
    if kind=="kind":
        doc_id=collector.kind_document(args["seed"],check)
        with database() as db:
            enqueue(db,"extract",{"document":doc_id},"extract/"+doc_id)
        return "KIND 공시 원문 보존 · 추출 대기"
    if kind=="answer":
        with database() as db:
            records=[r for key in args.get("evidence_ids",[]) if (r:=query.evidence(db,key)) and r["published"] and r["published"]<=args["cutoff"]]
            if not records:
                records=query.lookup(db,args["question"],args["cutoff"],25)
        answer=model.answer(args["question"],records,check)
        with database() as db:
            db.execute("UPDATE run SET checkpoint=? WHERE id=?",(dump(answer),rid))
        return "근거 인용 검증 완료"
    raise ValueError("작업 종류 오류")


def one(model_queue):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        kinds={"market":"('market')","agents":"('agents')",True:"('assess','extract','answer')",False:"('recover','history','filing','kind','leads')"}[model_queue]
        select=f"""SELECT * FROM run WHERE state='queued' AND kind IN {kinds}
             ORDER BY CASE WHEN kind IN ('answer','assess','filing','market') THEN 0
             WHEN kind='recover' THEN 1 ELSE 2 END,
             CASE WHEN kind IN ('assess','filing') THEN json_extract(args,'$.receipt') END DESC,created,rowid LIMIT 1"""
        job=db.execute(select).fetchone()
        if not job:
            return False
        rid=job["id"]
        event(db,rid,"running","처리 중")
    def check():
        if STOP.is_set():
            raise InterruptedError()
        with database() as db:
            r=db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone()
        if r and r[0]=="cancelled":
            raise Cancelled()
    def progress(msg):
        check()
        with database() as db:
            event(db,rid,"running",msg)
    try:
        check()
        result=perform(job["kind"],json.loads(job["args"]),rid,check,progress)
        state="completed_with_gaps" if job["kind"] in ("history","extract","filing") else "completed"
    except Cancelled:
        return True
    except InterruptedError:
        state,result="queued","서비스 재시작 시 재개"
    except model.ModelTimeout as e:
        state,result="retry",str(e)
    except collector.AccessNeeded as e:
        state,result="waiting",str(e)
    except collector.SourceError as e:
        state,result="retry",str(e)
        if job["kind"]=="kind":
            seed=json.loads(job["args"])["seed"]
            with database() as db:
                gap(db,"kind/"+seed,seed,"공식 원문","확보 대기",result)
    except Exception as e:
        state,result="failed",type(e).__name__+" · "+str(e)[:300]
    with database() as db:
        if db.execute("SELECT state FROM run WHERE id=?",(rid,)).fetchone()[0]!="cancelled":
            event(db,rid,state,result)
    return True


def schedule(db):
    bucket=str(int(time.time())//60)
    if setting(db,"scheduler")==bucket:
        return
    setval(db,"scheduler",bucket)
    market=db.execute("SELECT id,state FROM run WHERE kind='market' ORDER BY rowid DESC LIMIT 1").fetchone()
    if not market or market["state"] not in ("queued","running","waiting"):
        enqueue(db,"market",{},"market/"+bucket)
    db.execute("""UPDATE run SET state='queued' WHERE state='retry' AND kind<>'market' AND
        (SELECT count(*) FROM log WHERE log.run=run.id AND log.state='retry')<4""")
    if collector.dart_key():
        db.execute("UPDATE run SET state='queued' WHERE state='waiting' AND kind IN ('market','recover','filing','history','leads')")
    if db.execute("SELECT 1 FROM run WHERE state='waiting' AND kind IN ('assess','agents','extract','answer') LIMIT 1").fetchone():
        ready=model.api_key() if setting(db,"model_provider","codex")=="api" else model.auth()
        if ready:
            db.execute("UPDATE run SET state='queued' WHERE state='waiting' AND kind IN ('assess','agents','extract','answer') AND datetime(updated)<datetime('now','-5 minutes')")


def loop(is_model):
    while not STOP.is_set():
        try:
            if is_model=="market":
                with database() as db:
                    schedule(db)
            if not one(is_model):
                STOP.wait(2)
        except Exception as exc:
            import logging
            logging.getLogger("uvicorn.error").exception("작업 큐 점검")
            STOP.wait(4)


def start():
    with database() as db:
        db.execute("UPDATE run SET state='queued' WHERE state='running'")
        db.execute("""UPDATE run SET state='queued' WHERE state='waiting' AND kind='history'
                      AND json_extract(args,'$.subject') IN (SELECT id FROM entity WHERE type IN ('person','fund','gov'))""")
        bootstrap(db)
        for r in db.execute("SELECT id,data FROM seed"):
            if json.loads(r["data"])["source_url"].startswith("https://kind.krx.co.kr/external/"):
                enqueue(db,"kind",{"seed":r["id"]},"kind/"+r["id"])
        schedule(db)
    STOP.clear()
    for flag in ("market","agents",False,True):
        t=threading.Thread(target=loop,args=(flag,),daemon=True)
        THREADS.append(t);t.start()


def stop():
    STOP.set()
    for t in THREADS:
        t.join(timeout=3)
    THREADS.clear()

