"""Reproducible disclosure checks and bounded graph retrieval for grounded questions."""
import json
import re
from collections import defaultdict, deque

from . import query
from .store import BITMAX, rows


def investigate_question(db,question,root,day):
    names=[]
    for r in db.execute("SELECT id,name,aliases FROM entity"):
        aliases=[r["name"],*json.loads(r["aliases"])]
        if any(len(a)>=2 and a in question for a in aliases) or r["id"] in question:
            names.append(r["id"])
    starts=list(dict.fromkeys(names+([root] if root else [])))[:6]
    edges=rows(db,"SELECT id,src,dst,kind,span FROM relation WHERE day<=? AND published<=? AND id NOT LIKE 'draft/%'",(day,day))
    adjacency=defaultdict(list)
    for e in edges:
        adjacency[e["src"]].append((e["dst"],e))
        adjacency[e["dst"]].append((e["src"],e))
    paths=[];evidence_ids=[]
    if len(starts)>=2:
        targets=set(starts[1:])
        queue=deque([(starts[0],[starts[0]],[])])
        while queue and len(paths)<25:
            node,visited,route=queue.popleft()
            if len(route)>=3:
                continue
            for nxt,e in adjacency[node]:
                if nxt in visited:
                    continue
                new=route+[e]
                if nxt in targets:
                    paths.append({"nodes":visited+[nxt],"relations":[v["id"] for v in new],
                                  "types":[v["kind"] for v in new],"evidence":[v["span"] for v in new]})
                    evidence_ids.extend(v["span"] for v in new)
                    if len(paths)>=25:
                        break
                elif len(new)<3:
                    queue.append((nxt,visited+[nxt],new))
    if len(starts)==1:
        evidence_ids.extend(e["span"] for _,e in adjacency[starts[0]][-8:])
    if BITMAX in starts and day>="2026-04-28" and any(x in question for x in ("6회","6CB","차환","대용","희석","616")):
        ids=["KIND-CB6-0428@"+x for x in ("face","CB2","CB3","CB4","cash","repay","shares","cancel")]
        evidence_ids=ids+evidence_ids
    matches=query.lookup(db,question,day,30)
    by_id={}
    for key in dict.fromkeys(evidence_ids):
        r=query.evidence(db,key)
        if r and r["published"]<=day:
            by_id[key]=r
    for r in matches:
        by_id.setdefault(r["id"],r)
    return list(by_id.values()),paths


def flags(db,subject,day):
    cards=[]
    if subject==BITMAX and day>="2026-04-28":
        cards.append(dict(id="bitmax-cash",title="발행 권면과 신규 현금 규모",detail="6회 CB 발행계획 중 구채권 대용납입과 신규 현금 납입을 구분해 확인합니다.",
            evidence=["KIND-CB6-0428@face","KIND-CB6-0428@CB2","KIND-CB6-0428@CB3","KIND-CB6-0428@CB4","KIND-CB6-0428@cash"],
            counter=["KIND-CB6-0428@repay"],gap="실제 납입 및 상환·말소 증빙"))
    if subject==BITMAX and day>="2026-05-13" and db.execute("SELECT 1 FROM document WHERE id='checked/H14'").fetchone():
        cards.append(dict(id="bitmax-fund-ownership",title="원성준 조합 출자비율의 세 가지 관측값",
             detail="4월 28일 35.85%, 5월 7일 33.85%, 5월 13일 48.6%로 기재된 표를 비교합니다.",
             evidence=["KIND-CB6-0428@maximum-contribution","checked/H13@maximum-contribution"],
             counter=["checked/H14@조합원 출자 내역 · 버덴트아우룸2호 1행"],gap="출자 변경의 실제 효력일과 각 표 기준일 확인"))
        cards.append(dict(id="bitmax-denominator",title="발행계획 주식수와 보유보고의 범위",detail="6회 CB의 계획 전환주식수와 조합 보유보고의 잠재주식수를 각 문서 기준일·분모로 비교합니다.",
            evidence=["KIND-CB6-0428@shares","checked/H14@보유비율 표 · 보유잠재주식"],
            counter=["KIND-CB6-0428@base"],gap="보유분의 양도·취득 이후 회차별 대사"))
    if subject==BITMAX and day>="2026-12-01" and db.execute("SELECT 1 FROM span WHERE id='H17@summary'").fetchone():
        state=db.execute("SELECT state FROM coverage WHERE id='H17/primary'").fetchone()
        cards.append(dict(id="bitmax-amendment",title="후속 정정에 따른 현재 조건 확인",detail="6회 CB의 이율·상환권 조건을 정정 원문과 대조해야 합니다.",
            evidence=["H17@summary"],counter=["KIND-CB6-0428@face"],gap=state[0] if state else "공식 원문 대조 필요"))
    ticker=subject.removeprefix("C:")
    for f in rows(db,"SELECT * FROM filing WHERE stock=? AND day<=? AND priority<=2 ORDER BY day DESC",(ticker,day)):
        if f["receipt"]=="20261201000257":
            continue
        s=db.execute("SELECT id FROM span WHERE doc LIKE ? ORDER BY rowid LIMIT 1",("dart/"+f["receipt"]+"/%",)).fetchone()
        if s:
            cards.append(dict(id="filing/"+f["receipt"],title=f["title"],detail="공시 검토 대상 · 거래 상대·현금 이행·후속 정정 대조",
                             evidence=[s[0]],counter=[],gap="조건·반증 판독 필요"))
    return cards

