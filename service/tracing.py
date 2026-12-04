"""Directed case matching and point-in-time SPC participation paths for cited disclosure edges."""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from . import stake_tables

RELATIONS = {
    "owns": "보유자→피투자회사·조합", "funds": "자금제공자→수령자", "lends": "대여자→차입자",
    "guarantees": "보증인→피보증채무자", "pledges": "담보제공자→담보자산", "issues": "발행사→증권",
    "subscribes": "인수인→증권", "transfers": "양도인→양수인", "controls": "지배자→피지배법인",
    "manages": "운용자→운용기구", "contracts": "당사자→계약", "holds_right": "권리자→권리",
    "reprices": "증권→가격조건", "acquires": "취득자→취득자산", "pays": "지급자→수령자",
    "discloses": "발행사→공시사건", "sells": "매도자→매도자산", "benefits": "수혜자→계약상 이익",
    "orders": "거래자→주문", "prices": "주문·사건→가격조건", "other": "기타 관계"
}
VEHICLE = re.compile(r"특수목적|유동화전문|투자목적|투자조합|투자회사|유한회사|합자회사|사모투자|자산유동화|출자자|업무집행조합원|SPC\b|SPV\b|LLC\b",re.I)
DATE = re.compile(r"(?<!\d)(20\d\d|19\d\d)(?:[.\-/]\s*|년\s*)(\d{1,2})(?:[.\-/]\s*|월\s*)(\d{1,2})(?:일)?(?!\d)")
PERCENT = re.compile(r"(?<![-\d.])([0-9]{1,3}(?:\.\d+)?)\s*(?:%|퍼센트)")
RATE_KINDS = ("경제적 지분", "공시 지분", "의결권", "출자약정", "전환가정", "미공개")
SPC_RELATIONS = ("owns","controls","manages","represents","subscribes","holds_right","funds","lends","guarantees","pledges")


def stated_days(text):
    result=set()
    for y,m,d in DATE.findall(text):
        try:
            result.add(date(int(y),int(m),int(d)).isoformat())
        except ValueError:
            pass
    return result


def canonical(s):
    return "".join(s.split()).casefold()


def compatible_kind(expected, actual):
    return not expected or actual in expected or (actual=="특수목적법인" and bool({"회사","조합"}.intersection(expected)))


def match_motifs(templates,edges):
    """Match role bindings in directed order; require at least two linked sourced observations."""
    by_relation=defaultdict(list)
    for edge in edges:
        if edge.get("relation") in RELATIONS and edge["relation"]!="other" and edge.get("quote"):
            by_relation[edge["relation"]].append(edge)
    matches=[]
    for t in templates:
        steps=sorted(t["steps"],key=lambda s:s["order"])
        if len(steps)<2:
            continue
        strict=t.get("temporal")=="strict"
        best=None
        # A bounded beam prevents a common relation generating a combinatorial fan-out.
        states=[({},[],set(),None)]
        for step in steps:
            expanded=list(states)
            for bindings,path,used,prev_day in states:
                a,b=step["role_from"],step["role_to"]
                for e in by_relation.get(step["relation"],[]):
                    source,target=e["source"],e["target"]
                    identity=(source,target,e["relation"])
                    if identity in used or source==target or a==b:
                        continue
                    mapping={a:source,b:target}
                    if bindings and not bindings.keys() & mapping.keys():
                        continue
                    if any(var in bindings and bindings[var]!=node for var,node in mapping.items()):
                        continue
                    new={**bindings,**mapping}
                    if len(set(new.values()))!=len(new):
                        continue
                    if not all(compatible_kind(step.get(k+"_types"),e.get(k+"_type")) for k in ("source","target")):
                        continue
                    event_day=e.get("event_day")
                    if strict and (not event_day or (prev_day and event_day<=prev_day)):
                        continue
                    if not strict and event_day and prev_day and event_day<prev_day:
                        continue
                    item={**e,"order":step["order"],"role_from":a,"role_to":b,
                          "case_evidence_id":step.get("evidence_id","")}
                    expanded.append((new,[*path,item],used|{identity},event_day or prev_day))
            states=sorted(expanded,key=lambda s:-len(s[1]))[:128]
        for binding,path,_,_ in states:
            # Three common events from a large loose case graph should not match an arbitrary long case.
            if len(path)<max(2,(len(steps)+1)//2):
                continue
            if any(s.get("required") and s["order"] not in {p["order"] for p in path} for s in steps):
                continue
            best=(binding,path)
            break
        if best:
            binding,path=best
            labels={e[side]:e[side+"_label"] for e in path for side in ("source","target")}
            matched_orders={e["order"] for e in path}
            matches.append({"pattern_id":t["id"],"case_id":t["case_id"],"case_title":t["case_title"],
                            "case_url":t.get("case_url",t.get("url","")),"title":t.get("title") or t["case_title"],
                            "counter":t.get("counter",""),"beneficiary_role":t.get("beneficiary_role",""),
                            "instrument_role":t.get("instrument_role",""),
                            "matched_edges":path,"missing_edges":[s for s in steps if s["order"] not in matched_orders],
                            "bindings":{var:labels[node] for var,node in binding.items()}})
    return matches


def should_trace(nodes,parts):
    return any(n["type"] in ("조합","특수목적법인") or VEHICLE.search(n["label"]) for n in nodes) or any(
        VEHICLE.search(p["body"]) for p in parts)


def identified_name(name,text):
    # A DART code must be expressly attached to this particular legal name.
    pat=r"(?<!\w)"+re.escape(name)+r"\s*[\[(（]\s*(?:DART(?:\s*고유번호)?|(?:법인)?고유번호)\s*[:：]?\s*(\d{8})(?!\d)"
    return {m.group(1) for m in re.finditer(pat,text,re.I)}


def source_identity(name,ref,filing):
    """Only issuer metadata or an expressly associated DART code joins names across disclosures."""
    identifiers=identified_name(name,ref["body"])
    if canonical(name)==canonical(ref.get("subject_name","")) and ref.get("subject_id","").startswith("DART:"):
        identifiers.add(ref["subject_id"][5:])
    if ref.get("current") and filing.get("corp") and canonical(name)==canonical(filing["name"]):
        identifiers.add(filing["corp"])
    if ref.get("current") and canonical(name) in filing.get("identified_codes",{}):
        identifiers.add(filing["identified_codes"][canonical(name)])
    if len(identifiers)==1:
        return "DART:"+identifiers.pop()
    scope=ref.get("doc") or ref["id"].partition("@")[0]
    return scope+"#"+canonical(name)


def local_sources(db,filing,nodes):
    """Read earlier stored filings by identified vehicle, including unlisted DART filers."""
    candidates=[(n["subject_id"][5:],n["subject_name"]) for n in nodes if n.get("subject_basis")=="id_in_filing"]
    records=[]
    for code,name in dict.fromkeys(candidates):
        for filing_row in db.execute("SELECT receipt FROM filing WHERE corp=? AND day<? ORDER BY day DESC LIMIT 3",
                                     (code,filing["day"])):
            result=db.execute("""SELECT s.*,d.type,d.location,d.published FROM document d JOIN span s ON s.doc=d.id
                   WHERE d.id LIKE ? AND d.type='공시 원문' AND d.published<? AND s.id NOT LIKE '%@filing'
                   ORDER BY s.rowid LIMIT 64""",("dart/"+filing_row[0]+"/%",filing["day"]))
            choices=sorted(result,key=lambda r:not bool(VEHICLE.search(r["body"]) or "%" in r["body"]))
            records.extend({**dict(r),"subject_id":"DART:"+code,"subject_name":name} for r in choices[:4])
    return records


def verified_spc_edges(draft,records,filing,cite):
    checked=[]
    for edge in draft:
        origin=records.get(edge["evidence_id"])
        basis=cite(edge,records)
        if not origin or origin["type"] not in ("공시 원문","공시 대조표","공식 공시 대조표") or not origin["published"] or origin["published"]>filing["day"]:
            raise ValueError("SPC 경로 근거의 문서 유형 또는 공시일 확인 필요")
        q=basis["quote"]
        table=stake_tables.read_excerpt(origin)
        if table:
            role,who,entity,rate=table
            if (edge["source"],edge["target"])!=(who,entity) or edge["relation"] not in (role,"owns"):
                raise ValueError("표의 성명·명칭 또는 역할 열 불일치")
            if edge["relation"]=="owns" and role!="owns" and not edge["pct"]:
                raise ValueError("대표·업무집행자의 지분 열에 확인된 값 없음")
            if edge["pct"] and (edge["rate_kind"]!="공시 지분" or edge["pct"]!=rate.rstrip("%％").strip()
                                 or rate not in q or edge["relation"]!="owns"):
                raise ValueError("표의 지분 열과 수치·권리 종류 불일치")
        if not all(edge[k].strip() and edge[k] in q for k in ("source","target")):
            raise ValueError("SPC 경로 양 끝의 이름을 같은 원문에서 확인할 수 없습니다")
        if canonical(edge["source"])==canonical(edge["target"]):
            raise ValueError("SPC 경로의 양 끝이 같습니다")
        day=edge["as_of"]
        if day and (day not in stated_days(q) or day>filing["day"]):
            raise ValueError("SPC 지분 기준일을 원문에서 확인할 수 없습니다")
        pct=edge["pct"]
        if pct:
            if not re.fullmatch(r"\d{1,3}(?:\.\d+)?",pct):
                raise ValueError("지분율 표기 확인 필요")
            rates={Decimal(pct)} if table else {Decimal(x) for x in PERCENT.findall(q)}
            if len(rates)!=1 or Decimal(pct) not in rates or Decimal(pct)>100:
                raise ValueError("SPC 지분율과 양 끝에 대응하는 단일 원문 비율 확인 필요")
        keys={k+"_key":source_identity(edge[k],origin,filing) for k in ("source","target")}
        checked.append({**edge,**keys,**basis,"current":bool(origin.get("current"))})
    return checked


def disclosed_table_edges(ref):
    table=stake_tables.read_excerpt(ref)
    if not table:
        return []
    role,who,entity,rate=table
    cite=dict(evidence_id=ref["id"],quote=ref["body"],source=who,target=entity,as_of="",state="이행")
    numeric=rate.rstrip("%％").strip()
    has_rate=bool(re.fullmatch(r"\d{1,3}(?:\.\d+)?",numeric)) and Decimal(numeric)<=100
    edges=[]
    if role!="owns" or not has_rate:
        edges.append(dict(cite,relation=role,rate_kind="미공개",pct=""))
    if has_rate:
        edges.append(dict(cite,relation="owns",rate_kind="공시 지분",pct=numeric))
    return edges


def paths(edges,documents=()):
    """Only multiply reported, simultaneous actual economic shares; never aggregate paths."""
    grouped=defaultdict(list)
    for e in edges:
        grouped[(e["source_key"],e["target_key"],e["relation"],e["as_of"],e["rate_kind"])].append(e)
    links=[]
    for group in grouped.values():
        first=group[0].copy()
        first["current"]=any(e["current"] for e in group)
        first["citations"]=[{k:e[k] for k in ("evidence_id","quote","url","published")} for e in group]
        if len({(e["pct"],e["rate_kind"],e["state"]) for e in group})>1:
            first.update(pct="",state="상충")
        links.append(first)
    outgoing=defaultdict(list)
    for e in links:
        outgoing[e["source_key"]].append(e)
    result=[];limits=set();prefixes=set()
    def visit(chain,visited):
        tail=chain[-1]
        options=outgoing[tail["target_key"]]
        successors=[e for e in options if e["target_key"] not in visited]
        if len(options)!=len(successors):
            limits.add("순환 출자 경로는 중복 계산에서 제외")
        if successors and len(chain)<6 and len(result)<100:
            for edge in successors:
                visit([*chain,edge],visited|{edge["target_key"]})
                if len(result)>=100:
                    break
        if not any(e["current"] for e in chain) or len(result)>=100:
            return
        if successors and len(chain)>=6:
            limits.add("경로당 최대 6개 관계까지 검토")
        key=tuple((e["source_key"],e["target_key"],e["relation"],e["as_of"],e["rate_kind"]) for e in chain)
        if key in prefixes:
            return
        prefixes.add(key)
        dates={e["as_of"] for e in chain}
        percentage=None;formula=""
        status="직접 관계" if len(chain)==1 else "간접 경로 확인"
        if any(e["state"]!="이행" for e in chain):
            status="계획·상충 또는 이행 미확인"
        elif len(chain)==1 and chain[0]["relation"]=="owns" and chain[0]["rate_kind"]=="공시 지분":
            status="공시 지분율 · 경제적 배분 약정 확인 필요"
        elif any(e["relation"]!="owns" or e["rate_kind"]!="경제적 지분" for e in chain):
            status="역할·권리 경로"
        elif any(not e["pct"] for e in chain):
            status="비율 미공개"
        elif len(dates)!=1 or "" in dates:
            status="기준일 대조 필요"
        else:
            with localcontext() as ctx:
                ctx.prec=100
                value=Decimal(100)
                for e in chain:
                    value=value*Decimal(e["pct"])/100
                percentage=format(value.normalize(),"f")
            formula=" × ".join(e["pct"]+"%" for e in chain)+" = "+percentage+"%"
            status="경제적 지분 산출"
        result.append(dict(nodes=[chain[0]["source"]]+[e["target"] for e in chain],edges=chain,
                           status=status,economic_pct=percentage,formula=formula))
    for edge in links:
        if len(result)>=100:
            limits.add("표시 경로 100개까지 검토")
            break
        visit([edge],{edge["source_key"],edge["target_key"]})
    if not result:
        limits.add("공시 원문에서 직접 확인된 경로 없음")
    if any(len(p["edges"])==1 for p in result):
        limits.add("추가 단계의 출자자·권리는 식별 근거가 있을 때 연결")
    if result:
        limits.add("복수 경로 합산 보류 · 의결권과 최종 실소유자는 별도 확인")
    return dict(paths=sorted(result,key=lambda p:-len(p["edges"])),limitations=sorted(limits),documents=list(documents))
