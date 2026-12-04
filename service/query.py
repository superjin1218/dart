"""Queries shared by the web views, API and the evidence-grounded assistant."""
import json
import re
import sqlite3
from collections import defaultdict
from decimal import Decimal, localcontext

from .store import BITMAX, rows, setting


def evidence(db, key):
    r = db.execute("""SELECT s.*,d.title,d.location,d.published,d.type,d.state
                      FROM span s JOIN document d ON d.id=s.doc WHERE s.id=?""",(key,)).fetchone()
    if not r:
        return None
    out = dict(r)
    out["sources"] = []
    if key.startswith("edge/"):
        relation=db.execute("SELECT data FROM relation WHERE span=?",(key,)).fetchone()
        if relation:
            out["sources"]=json.loads(relation[0]).get("sources",[])
    return out


def entities(db,q):
    pattern="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    return rows(db,"""SELECT id,name,type,aliases FROM entity WHERE
        name LIKE ? ESCAPE '\\' OR aliases LIKE ? ESCAPE '\\' OR id LIKE ? ESCAPE '\\'
        ORDER BY CASE WHEN id=? OR name=? THEN 0 ELSE 1 END,name""",(pattern,pattern,pattern,"C:"+q,q))


def network(db, root, cutoff, mode, hops=1, include_drafts=False):
    nrows=rows(db,"SELECT * FROM entity")
    nodes={r["id"]:r for r in nrows}
    if root not in nodes:
        return None
    cond="day<=? AND published<=?" if mode=="public" else "day<=?"
    if not include_drafts and not root.startswith("draft/"):
        cond+=" AND id NOT LIKE 'draft/%'"
    edges=rows(db,"SELECT * FROM relation WHERE "+cond+" ORDER BY day DESC,id",(cutoff,cutoff) if mode=="public" else (cutoff,))
    adjacency=defaultdict(list)
    for edge in edges:
        adjacency[edge["src"]].append(edge)
        adjacency[edge["dst"]].append(edge)
    seen={root}; frontier={root}; links={}
    for _ in range(hops):
        nxt=set()
        for node in frontier:
            for e in adjacency[node]:
                links[e["id"]]=e
                nxt.update((e["src"],e["dst"]))
        frontier=nxt-seen
        seen.update(nxt)
    out=[]
    for e in links.values():
        original=json.loads(e.pop("data"))
        e.update({k:original.get(k) for k in ("shares","pct","price","funding","era")})
        out.append(e)
    node_list=[json.loads(nodes[k]["data"]) for k in sorted(seen)]
    if mode=="public":
        baseline=db.execute("SELECT published FROM document WHERE id='legacy'").fetchone()
        if not baseline or cutoff<baseline[0]:
            for node in node_list:
                for key in ("notes","summary","lastYear","firstYear"):
                    node.pop(key,None)
    coverage=rows(db,"SELECT * FROM coverage WHERE subject IN (?,?)",(root,nodes[root]["name"]))
    return dict(root=root,nodes=node_list,edges=sorted(out,key=lambda e:(e["day"] or "",e["id"]),reverse=True),
                total_edges=len(links),total_nodes=len(seen),public_cutoff=cutoff,snapshot_mode=mode,
                projection_revision=revision(db),hops=hops,has_more=any(any(e["id"] not in links for e in adjacency[n]) for n in frontier),coverage=coverage)


def revision(db):
    return str(db.execute("SELECT count(*) FROM relation").fetchone()[0])+"-"+str(db.execute("SELECT count(*) FROM span").fetchone()[0])


def lookup(db, q, cutoff, limit=30):
    tokens=list(dict.fromkeys(re.findall(r"[가-힣A-Za-z0-9·]{2,}",q)))[:18]
    longer=[x for x in tokens if len(x)>=3]
    matches=[]
    if longer:
        expression=" OR ".join('"'+w+'"' for w in longer)
        matches=rows(db,"""SELECT s.id,s.anchor,s.body,d.title,d.location,d.published,d.type
            FROM search f JOIN span s ON s.id=f.id JOIN document d ON d.id=s.doc
            WHERE search MATCH ? AND d.published<=? ORDER BY rank LIMIT ?""",(expression,cutoff,limit))
    if len(matches)<limit and tokens:
        seen={m["id"] for m in matches}
        for word in sorted(tokens,key=len,reverse=True)[:4]:
            for r in rows(db,"""SELECT s.id,s.anchor,s.body,d.title,d.location,d.published,d.type
                FROM span s JOIN document d ON d.id=s.doc WHERE instr(s.body,?)>0 AND d.published<=?
                ORDER BY CASE WHEN d.type='공식 공시 대조표' THEN 0 WHEN d.type='공시 원문' THEN 1 ELSE 2 END LIMIT ?""",(word,cutoff,limit)):
                if r["id"] not in seen:
                    matches.append(r);seen.add(r["id"])
                    if len(matches)>=limit:
                        return matches
    return matches


def scenario(db, price="2612", percent="100"):
    with localcontext() as ctx:
        ctx.prec=40
        p,ratio=Decimal(str(price)), Decimal(str(percent))
        if not (p.is_finite() and ratio.is_finite() and 0<p<=10**15 and 0<=ratio<=100):
            raise ValueError("전환가는 양수, 행사비율은 0~100% 범위입니다.")
        calc=json.loads(setting(db,"plan"))
        inp=calc["inputs"]
        old=calc["old_principal_legs"]
        principal=sum(Decimal(x["principal_krw"]) for x in old)
        old_shares=sum(Decimal(x["principal_krw"])/Decimal(x["old_conversion_price_krw"]) for x in old)
        face=Decimal(inp["planned_new_face_principal_krw"])
        base=Decimal(inp["existing_shares_at_source_date"])
        shares=face/p*ratio/100
        def pair(id,label,value):
            return {"label":label,"value":str(value),"span":"KIND-CB6-0428@"+id}
        legs=[pair(x["old_series"],x["old_series"].replace("CB","구 CB ")+" 대용납입",x["principal_krw"]) for x in old]
        legs.append(pair("cash","현금 납입 계획",inp["planned_gross_new_cash_krw"]))
        return dict(date=calc["document_date"],price=str(p),percent=str(ratio),legs=legs,
                    face=pair("face","발행계획 총액",face),redemption=pair("repay","구 CB 현금상환 계획",inp["planned_old_CB4_cash_redemption_krw"]),
                    base=pair("base","기발행 주식",base),reported=pair("shares","공시 전환가능 주식",inp["reported_new_conversion_shares"]),
                    cancel=pair("cancel","구 CB 말소 계획",principal),net=str(Decimal(inp["planned_gross_new_cash_krw"])-Decimal(inp["planned_old_CB4_cash_redemption_krw"])),
                    shares=str(shares),post_pct=str(100*shares/(base+shares)),multiple=str(principal/p/old_shares),
                    latest_receipt=calc["later_amendment_candidate"]["receipt_id"])


def ledger(db, instrument, cutoff, mode):
    sql="""SELECT r.id,r.day,r.label,r.amount,r.status,r.span,r.src,r.dst,r.detail
           FROM instrument_event i JOIN relation r ON r.id=i.relation
           WHERE i.instrument=? AND r.day<=?"""
    args=[instrument,cutoff]
    if mode=="public":
        sql+=" AND r.published<=?";args.append(cutoff)
    events=rows(db,sql+" ORDER BY r.day,r.id",args)
    for r in rows(db,"SELECT * FROM ledger_row WHERE instrument=? AND day<=?"+(" AND published<=?" if mode=="public" else ""),args):
        value=json.loads(r["body"])
        events.append(dict(id=r["id"],day=r["day"],label=value.get("event_type") or value.get("term_name"),
            amount=None,status="공시 원문 대조",span=r["span"],src=None,dst=None,detail=r["body"]))
    events.sort(key=lambda e:(e["day"],e["id"]))
    return {"instrument":instrument,"events":events,"public_cutoff":cutoff,"snapshot_mode":mode,
            "balance":None,"balance_status":"실제 납입·상환·말소 대조 필요",
            "plan":scenario(db) if instrument==BITMAX+":CB6" and cutoff>="2026-04-28" else None}


def overview(db):
    totals={}
    for k,t in {"entities":"entity","relations":"relation","spans":"span","sources":"document","filings":"filing","gaps":"coverage"}.items():
        totals[k]=db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0]
    totals["legacy_entities"]=db.execute("SELECT count(*) FROM input WHERE file='관계도/graph_data.json' AND section='nodes'").fetchone()[0]
    totals["legacy_edges"]=db.execute("SELECT count(*) FROM input WHERE file='관계도/graph_data.json' AND section='edges'").fetchone()[0]
    return totals

