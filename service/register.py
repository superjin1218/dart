"""Additional primary observations and traceability for the November research register."""
import json
import re
from collections import defaultdict
from pathlib import Path
from datetime import date
from urllib.parse import urlsplit,parse_qs

from .store import BITMAX, add_relation, digest, doc, dump, entity, gap, item, rows, setval, setting, span


def primary_rows(db):
    def add(source,day,anchor,src,dst,kind,label,pct=None,shares=None,amount=None,observed=None):
        seed=json.loads(db.execute("SELECT data FROM seed WHERE id=?",(source,)).fetchone()[0])
        did="checked/"+source
        sid=did+"@"+anchor
        doc(db,did,seed["title"],seed["source_url"],day,"공식 공시 대조표","","원문 표 대조")
        span(db,sid,did,anchor,label)
        add_relation(db,dict(id=sid,source=src,target=dst,kind=kind,label=label,detail=label,pct=pct,
                     shares=shares,amountEok=amount,date=observed or day),day,sid,"공시 원문 대조 · 당시 관측")
    fund="F:버덴트아우룸2호"
    for i,(src,pct) in enumerate([("P:원성준",48.6),("C:052300",22.4),("C:유에스씨",18),("P:김경곤",11)],1):
        add("H14","2026-05-13",f"조합원 출자 내역 · 버덴트아우룸2호 {i}행",src,fund,"출자",
            f"버덴트아우룸2호 출자비율 {pct}% (2026년 5월 13일 보고)",pct)
    add("H14","2026-05-13","보고자에 대한 구체적인 사항 · 대표자","P:김경진",fund,"대표","김경진 대표조합원")
    add("H14","2026-05-13","보유비율 표 · 보유잠재주식",fund,BITMAX,"cb","CB 등 잠재주식 18,565,513주 · 보고비율 63.45% (의결권 수 미기재)",63.45,18565513)
    for i,(src,pct) in enumerate([("C:052300",53.3),("P:원성준",46.7)],1):
        add("H14","2026-05-13",f"조합원 출자 내역 · 스마트프라임밸류 {i}행",src,"F:스마트프라임밸류","출자",
            f"스마트프라임밸류 출자비율 {pct}% (보고 기준일)",pct)
    add("H07","2021-03-12","요약정보 · 이번 보고서","C:오션인더블유(비상장)","C:052300","equity",
        "비상장 오션의 W홀딩컴퍼니 보유보고 · 특별관계자 포함 113,197,003주 등, 29.60%",29.6,113197003)
    add("H13","2026-05-07","6~11. 취득 대상·결정일·금액·원천·처리계획",BITMAX,fund,"redeem",
        "2회 CB 118.5억 원 만기 전 취득 결정 · 6회 CB로 상계, 말소 예정",amount=118.5,observed="2026-04-28")
    # Independent issuer for the generic ledger. Issuer-only observations have no invented counterparty.
    add("H15","2026-04-24","표지 · 모집 또는 매출 총액","C:016670","C:016670","rights",
        "디모아 지분증권 모집·매출 신고 · 보통주 7,200,000주, 186.12억 원",shares=7200000,amount=186.12)


def reconcile_inputs(db):
    by_signature=defaultdict(list)
    for r in db.execute("SELECT id,data FROM relation WHERE id NOT LIKE 'draft/%'"):
        e=json.loads(r["data"])
        by_signature[(e["source"],e["target"],e.get("date"),e.get("kind"),e["label"])].append(r["id"])
    removed={};merges={}
    for r in db.execute("SELECT section,detail FROM input WHERE section IN ('edgeDeletes','nodeMerges')"):
        raw=json.loads(r["detail"])["original"]
        if r["section"]=="edgeDeletes":
            removed[raw["id"]]=raw
        else:
            merges[raw["from"]]=raw["to"]
    for row in rows(db,"SELECT * FROM input WHERE section IN ('edges','nodes') AND detail<>''"):
        value=json.loads(row["detail"]);e=value["original"];ref=e["id"]
        key=f"{row['file']}/{row['section']}/{row['ref']}"
        sid="input/"+key
        span(db,sid,row["file"],f"{row['section']}[{row['ref']}] · {ref}",dump(e))
        if value["target"]:
            continue
        state="";target=None
        if row["section"]=="edges":
            prefix=Path(row["file"]).name.split("_")[0]
            candidate=prefix+"-"+ref
            if db.execute("SELECT 1 FROM relation WHERE id=?",(candidate,)).fetchone():
                target=candidate
            elif ref in removed:
                state="삭제 이력 대조";target=removed[ref].get("keep")
            else:
                matches=by_signature.get((e["source"],e["target"],e.get("date"),e.get("kind"),e["label"]),[])
                if len(matches)==1:
                    target=matches[0]
        elif ref in merges:
            target=merges[ref]
        if target or state:
            value["target"]=target
            item(db,row["file"],row["section"],row["ref"],state or "원장 연결",dump(value))
            db.execute("DELETE FROM coverage WHERE id=?",(key,))


def enrich(db):
    if not db.execute("SELECT 1 FROM seed WHERE id='H14'").fetchone():
        return
    if setting(db,"register_version")=="3":
        contribution_history(db)
        return
    primary_rows(db)
    reconcile_inputs(db)
    for r in rows(db,"SELECT file,section,ref,detail FROM input WHERE section IN ('patches','nodeMerges','edgeDeletes')"):
        span(db,"input/"+r["file"]+"/"+r["section"]+"/"+r["ref"],r["file"],r["section"]+"["+r["ref"]+"]",r["detail"])
    references={}
    for r in db.execute("SELECT id,data FROM relation"):
        for s in json.loads(r["data"]).get("sources",[]):
            if isinstance(s,dict) and s.get("url"):
                references.setdefault(s["url"],s.get("title") or "기존 기록의 출처")
    for r in db.execute("SELECT content FROM document WHERE type IN ('조사 기록','패키지 문서')"):
        for url in re.findall(r"https?://[^\s)<>\]\"|]+",r["content"] or ""):
            references.setdefault(url.rstrip(".,"),"조사 문서의 출처 링크")
    for url,title in references.items():
        parts=urlsplit(url)
        if parts.hostname not in {"dart.fss.or.kr","kind.krx.co.kr"}:
            continue
        key="source/"+digest(url.encode())[:20]
        doc(db,key,title,url,None,"공시 출처 링크","","원문 확인 대기")
        if parts.hostname=="dart.fss.or.kr":
            q={k.lower():v for k,v in parse_qs(parts.query).items()}
            receipt=q.get("rcpno",[""])[0]
            if not re.fullmatch(r"\d{14}",receipt):
                continue
            try:
                day=date.fromisoformat(receipt[:8]).isoformat()
            except ValueError:
                continue
            stock="377030" if receipt=="20260428000479" else ""
            db.execute("INSERT OR IGNORE INTO filing VALUES (?,?,?,?,?,?,?,?)",
                (receipt,"",stock,"비트맥스" if stock else "발행인 대조 대기",title,day,"기존 자료에서 접수번호 발견",2))
    # Keep unmatched draft observations independently searchable, including conflicting amounts.
    draft=rows(db,"SELECT * FROM input WHERE state='대조 필요' AND section IN ('nodes','edges') ORDER BY section DESC")
    actors={}; existing={r[0] for r in db.execute("SELECT id FROM entity")}
    for r in draft:
        key="input/"+r["file"]+"/"+r["section"]+"/"+r["ref"]
        raw=json.loads(r["detail"])["original"]
        if r["section"]=="nodes":
            raw={**raw,"id":"draft/"+raw["id"],"summary":"작업본 관측 · 원장 신원 대조 필요. "+raw.get("summary","")}
            actors[raw["id"][6:]]=raw["id"];entity(db,raw)
        else:
            e={**raw,"id":"draft/"+key}
            for side in ("source","target"):
                if e[side] not in existing:
                    actor=actors.get(e[side],"draft/"+e[side])
                    entity(db,dict(id=actor,name=e[side].split(":",1)[-1],type="unknown",aliases=[],summary="기존 작업본 신원 대조 필요"))
                    e[side]=actor
            add_relation(db,e,"2026-11-10",key,"작업본 · 원장 대조 필요")
    setval(db,"register_version","3")
    contribution_history(db)


def contribution_history(db):
    for did,day,pct in [("KIND-CB6-0428","2026-04-28",35.85),("checked/H13","2026-05-07",33.85)]:
        sid=did+"@maximum-contribution"
        label=f"원성준 최대출자자 출자비율 {pct}% · 해당 공시 표 기재"
        span(db,sid,did,"발행 대상자·매도자 단체 기본정보 · 최대출자자 지분율",label)
        add_relation(db,dict(id=sid,source="P:원성준",target="F:버덴트아우룸2호",kind="출자",
                     date=day,label=label,pct=pct,detail=label),day,sid,"공시 원문 대조 · 당시 관측")

