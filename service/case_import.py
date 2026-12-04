"""Rebuild the dated case atlas from the two Korean research reports and public register."""
import argparse
import calendar
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ATLAS = ROOT / "research" / "atlas"
REPORT = "Korea_Market_Abuse_Cases_2026-12-04.md"
FIVE = "국내증시_시세조종_5년_조사.md"
COMPILED = "2026-12-04"
CATEGORIES = {"C":"핵심 불공정거래 사건","B":"연관 회계·공시·장외거래","S":"거래구조·의혹 보도",
              "N":"무죄·무혐의·혼합판결 비교","A":"당국 익명 사례"}
FIELDS = {"확인된 법적 상태":"stage","관련 회사":"companies","공개자료에 등장하는 인물":"people",
          "행위·거래 구조":"mechanism","자금·지배 경로":"flow","금액":"amount","금액의 의미":"amount_meaning",
          "탐지·후속 확인 가설":"hypothesis","해석·검증 한계":"limitations","식별 기준":"identification"}
LINK = re.compile(r"\[(.*?)\]\((https?://[^\s)]+)\)")
CARD = re.compile(r"^### ([CBSNA]\d{3})\s*$",re.MULTILINE)
# Confirmed event equivalence, never entity-name or link equality.
ALIASES = {
    "CAT-BM6":"S005","CAT-KY":"B022","CAT-KYN":"B022","CAT-KYH":"B022",
    "CAT-IL2":"CAT-IL1","CAT-SM":"N013","G5-13":"N013","CAT-PLEDGE":"A009",
    "G5-07":"C083","G5-08":"C080","CAT-JW":"G5-04","CAT-PROMO":"G5-12",
    "G5-R01":"A005","G5-R07":"A009","G5-R08":"G5-14","G5-M04":"C011",
    "G5-06":"C082","G5-09":"C078","G5-10":"C081","G5-M02":"C023","CAT-FAKE":"A017",
}


def conservative_day(value):
    found=re.search(r"(?<!\d)(\d{4})(?:[-.](\d{1,2})(?:[-.](\d{1,2}))?)?(?!\d)",value)
    if not found:
        return COMPILED
    year=int(found[1]); month=int(found[2] or 12)
    day=int(found[3]) if found[3] else calendar.monthrange(year,month)[1]
    return date(year,month,day).isoformat()


def source_id(url):
    return "SRC-"+hashlib.sha256(url.encode()).hexdigest()[:20]


def source_kind(url):
    host=(urlsplit(url).hostname or "").lower()
    if host.endswith(("law.go.kr","scourt.go.kr")):
        return "판결·법원 자료"
    if host.endswith(("krx.co.kr","dart.fss.or.kr")):
        return "거래소·공시"
    if host.endswith((".go.kr","fss.or.kr")):
        return "공공기관 자료"
    return "언론·기타 공개자료"


def add_source(sources,url,title,publisher="",published="",access="",key="",locator="",verified=False):
    key=key or source_id(url)
    kind=source_kind(url) if url.startswith("http") else "편집 원자료"
    entry=dict(id=key,title=title,url=url,publisher=publisher or (urlsplit(url).hostname or "편집 원장"),
               published=published,available=conservative_day(published),kind=kind,access=access,
               locator=locator,verified=verified,attribution="원문 대조" if verified else "편집 자료가 인용")
    old=sources.get(key)
    if old is None or verified and not old["verified"] or not old["published"] and published and not old["verified"]:
        sources[key]=entry
    return key


def empty_case(key,title,category,group="",as_of="",period="",origin=""):
    return dict(id=key,canonical_id=ALIASES.get(key,key),title=title,category=category,group=group or category,
                as_of=as_of,period=period,available=COMPILED,stage="",companies=[],people=[],mechanism="",flow="",
                amount="",amount_meaning="",hypothesis="",limitations="",identification="",source_ids=[],clauses=[],
                related_ids=[],origin=origin)


def add_clause(case,field,text,day,sources,basis,subject="",stage="",locator="",occurred_at=""):
    index=1+sum(c["field"]==field for c in case["clauses"])
    clause=dict(id=f"{case['id']}/{field}/{index}",field=field,text=text,available=day,source_ids=sources,
                basis=basis,assertion_subject=subject,stage=stage,locator=locator,occurred_at=occurred_at)
    case["clauses"].append(clause)
    case["available"]=min(case["available"],day)
    for sid in sources:
        if sid not in case["source_ids"]:
            case["source_ids"].append(sid)
    return clause


def mentions(text):
    return [s.strip() for s in text.split(";") if s.strip()]


def clauses_of(text):
    return [s.strip() for s in re.split(r"(?<=[가-힣)])\.\s+",text.strip()) if s.strip()]


def import_cards(text,sources):
    parts=CARD.split(text)
    for key,block in zip(parts[1::2],parts[2::2]):
        block=re.split(r"(?m)^## ",block)[0]
        title=re.search(r"(?m)^\*\*(.+?)\*\*$",block)[1]
        meta=re.search(r"연구 ID:\s*`([^`]+)`\s*·\s*사건 시기:\s*(.*?)\s*·\s*상태 근거일:\s*([^\n]+)",block)
        case=empty_case(key,title,CATEGORIES[key[0]],as_of=meta[3].strip(),period=meta[2],origin="DOC-175")
        case["research_id"]=meta[1]
        fields={FIELDS[m[1]]:m[2].strip() for m in re.finditer(r"(?m)^\*\*([^*]+?):\*\*\s*([^\n]*)$",block) if m[1] in FIELDS}
        if set(fields)!=set(FIELDS.values()):
            raise ValueError(f"{key}: 원문 필드 누락")
        for line in block.splitlines():
            if not line.startswith("- ["):
                continue
            left,separator,right=line.rpartition(" — ")
            match=LINK.search(left)
            if not separator or not match:
                raise ValueError(f"{key}: 출처 형식 변경")
            label,_,scope=right.partition(". 확인 범위:")
            publisher,_,published=label.rpartition(", ")
            sid=add_source(sources,match[2],match[1],publisher,published.strip().strip("."),
                           "기존 카드의 열람 기재 · "+(scope.strip() or "세부 열람 범위 미기재"))
            if sid not in case["source_ids"]:
                case["source_ids"].append(sid)
        for field,value in fields.items():
            case[field]=mentions(value) if field in ("companies","people") else value
            values=case[field] if isinstance(case[field],list) else clauses_of(value)
            for part in values:
                add_clause(case,field,part,COMPILED,["DOC-175"],"편집 카드",subject=key+" 편집자",
                           locator=f"{key} / {field}")
        yield case


def import_five(text,sources):
    section=0
    counts=Counter()
    for line_no,line in enumerate(text.splitlines(),1):
        heading=re.match(r"## (\d+)\.",line)
        if heading:
            section=int(heading[1])
        # Keep source inventory even for aggregate denominators and the reporting limitations.
        refs=[add_source(sources,u,t,access="5년 조사 출처 목록") for t,u in LINK.findall(line)]
        if section not in (2,3,4,5) or not line.startswith("|") or not refs:
            continue
        cells=[s.strip() for s in line.strip("|").split("|")]
        counts[section]+=1
        if section in (2,3):
            key=f"G5-{int(cells[0]):02d}"
            title,period,stage=cells[1:4]
        elif section==4:
            key=f"G5-R{counts[section]:02d}"
            period,title,stage=cells[:3]
        else:
            key=f"G5-M{counts[section]:02d}"
            title,stage=cells[:2]
            period=""
        case=empty_case(key,title,"5년 조사",period=period,origin="DOC-5Y")
        case["stage"]=stage
        case["source_ids"]=list(dict.fromkeys(refs))
        case["as_of"]="2026-12-03"
        for field, parts in (("title",[title]),("stage",clauses_of(stage))):
            for part in parts:
                add_clause(case,field,part,COMPILED,["DOC-5Y"],"편집 카드",subject="5년 조사 작성자",
                           locator=f"제{section}절 {line_no}행")
        yield case


def import_catalog(path,sources):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        for row in csv.DictReader(stream,delimiter="\t"):
            if row["id"].startswith("AT-"):
                continue
            case=empty_case("CAT-"+row["id"],row["title"],"기존 출처 원장",row["group"],row["available"],origin="DOC-CATALOG")
            sid=add_source(sources,row["url"],row["title"],published=row["available"],
                           access="기존 출처 원장의 검색 허용일과 출처 유형 · "+row["kind"])
            case["source_ids"]=[sid]
            case["mechanism"]=row["observation"]
            case["stage"]=row["kind"]
            case["mentions"]=mentions(row["actors"])
            for part in case["mentions"]:
                add_clause(case,"mentions",part,COMPILED,["DOC-CATALOG"],"편집 원장",locator=row["id"]+" / actors")
            for part in clauses_of(row["observation"]):
                add_clause(case,"mechanism",part,COMPILED,["DOC-CATALOG"],"편집 원장",locator=row["id"]+" / observation")
            yield case


def make_edge(case,clause,source,target,predicate,source_type,target_type,suffix=""):
    return dict(id=clause["id"]+"/edge"+suffix,case_id=case["id"],source=source,target=target,predicate=predicate,
                source_type=source_type,target_type=target_type,available=clause["available"],clause_id=clause["id"],
                source_ids=clause["source_ids"],basis=clause["basis"],occurred_at=clause["occurred_at"],
                assertion_subject=clause["assertion_subject"],stage=clause["stage"])


def editorial_flow(case,clause):
    # The editor separates independent paths with semicolons. Never join their endpoints.
    for branch,part in enumerate(clause["text"].split(";"),1):
        steps=[s.strip() for s in part.split("→") if s.strip()]
        if steps:
            label="카드에 별도 기재" if len(steps)==1 else "카드의 경로 시작"
            yield make_edge(case,clause,case["id"],steps[0],label,"사례","카드 경로 단계",f"/{branch}.0")
        for pos,(a,b) in enumerate(zip(steps,steps[1:]),1):
            yield make_edge(case,clause,a,b,"카드에 기재된 다음 단계","카드 경로 단계","카드 경로 단계",f"/{branch}.{pos}")


def build(root=ROOT,atlas=ATLAS):
    sources={}
    for key,path in (("DOC-175",REPORT),("DOC-5Y",FIVE),("DOC-CATALOG","research/cases.tsv")):
        add_source(sources,path,path,"편집 원장",COMPILED,"입력 파일 본문",key=key,verified=True)
    cases=list(import_cards((root/REPORT).read_text(encoding="utf-8-sig"),sources))
    cases+=list(import_five((root/FIVE).read_text(encoding="utf-8-sig"),sources))
    cases+=list(import_catalog(root/"research"/"cases.tsv",sources))
    edges=[]
    for case in cases:
        for clause in case["clauses"]:
            if clause["field"]=="flow":
                edges.extend(editorial_flow(case,clause))
            elif clause["field"] in ("companies","people","mentions"):
                name=clause["text"]
                if not name or any(q in name for q in ("비공개","미확인","익명 처리","특정하지","미상","미기재")):
                    continue
                kind={"companies":"회사·단체 표기","people":"인물 표기","mentions":"원장 당사자 표기"}[clause["field"]]
                edges.append(make_edge(case,clause,case["id"],name,"자료에서 언급","사례",kind))
    by_id={c["id"]:c for c in cases}
    with (atlas/"five_edges.tsv").open(encoding="utf-8",newline="") as f:
        for row in csv.DictReader(f,delimiter="\t"):
            case=by_id[row["case_id"]]
            clause=next(q for q in case["clauses"] if row["anchor"] in q["text"])
            edges.append(make_edge(case,clause,row["source"],row["target"],row["predicate"],
                                   row["source_type"],row["target_type"],"/"+row["step"]))
    curated=json.loads((atlas/"verified.json").read_text(encoding="utf-8"))
    verified_sources={}
    for s in curated["sources"]:
        verified_sources[s["key"]]=add_source(sources,s["url"],s["title"],s["publisher"],s["day"],
                                               s["access"],locator=s["locator"],verified=True)
    for row in [*curated["cases"],*curated.get("updates",[])]:
        case=by_id.get(row["id"])
        if case is None:
            case=empty_case(row["id"],row["title"],row["category"],period=row["period"],as_of=row["as_of"],origin="직접 대조")
            for field in ("companies","people","mechanism","stage","limitations","hypothesis","flow","amount","amount_meaning"):
                if field in row:
                    case[field]=row[field]
            cases.append(case)
        for claim in row["claims"]:
            source_ids=[verified_sources[s] for s in claim["sources"]]
            day=max(sources[s]["available"] for s in source_ids)
            clause=add_clause(case,claim["field"],claim["text"],day,source_ids,claim["basis"],claim["subject"],
                              claim["stage"],claim["locator"],claim.get("occurred_at",""))
            if claim.get("edge"):
                edges.append(make_edge(case,clause,*claim["edge"]))
    for e in edges:
        if e["basis"].startswith("편집"):
            e["background_ids"]=[s for s in by_id[e["case_id"]]["source_ids"] if s.startswith("SRC-")]
    grouped=defaultdict(list)
    for case in cases:
        grouped[case["canonical_id"]].append(case["id"])
    for case in cases:
        case["related_ids"]=[k for k in grouped[case["canonical_id"]] if k!=case["id"]]
    return {"cases":cases,"sources":list(sources.values()),"edges":edges}


def validate(data):
    cards={c["id"]:c for c in data["cases"]}
    sources={s["id"]:s for s in data["sources"]}
    if len(cards)!=len(data["cases"]) or len(sources)!=len(data["sources"]):
        raise ValueError("중복 자료 ID")
    originals=Counter(c["id"][0] for c in cards.values() if c["origin"]=="DOC-175")
    if originals!={"C":101,"B":25,"S":8,"N":13,"A":28}:
        raise ValueError(f"175개 카드 대조 실패 {originals}")
    clauses={}
    for c in cards.values():
        if c["canonical_id"] not in cards or not c["clauses"] or not set(c["source_ids"])<=sources.keys():
            raise ValueError(c["id"])
        for q in c["clauses"]:
            if q["id"] in clauses or not q["source_ids"] or not set(q["source_ids"])<=sources.keys():
                raise ValueError(q["id"])
            if any(q["available"]<sources[s]["available"] for s in q["source_ids"]):
                raise ValueError("출처 공개 전 문장: "+q["id"])
            clauses[q["id"]]=q
    edge_ids=set()
    covered=set()
    for e in data["edges"]:
        q=clauses[e["clause_id"]]
        if (e["id"] in edge_ids or not e["source"] or not e["target"] or
                not e["clause_id"].startswith(e["case_id"]+"/") or e["available"]!=q["available"] or
                e["source_ids"]!=q["source_ids"] or e["basis"]!=q["basis"] or
                not set(e.get("background_ids",[]))<=set(cards[e["case_id"]]["source_ids"])):
            raise ValueError(e["id"])
        edge_ids.add(e["id"])
        covered.add(e["case_id"])
    if covered!=cards.keys():
        raise ValueError("관계 누락: "+", ".join(sorted(cards.keys()-covered)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild",action="store_true",help="원본 두 MD와 출처 TSV로 배포 JSON 재생성")
    parser.add_argument("--check",action="store_true",help="배포 JSON만으로 키·날짜·출처·관계 검증")
    parser.add_argument("--root",type=Path,default=ROOT)
    parser.add_argument("--atlas",type=Path,default=ATLAS)
    args=parser.parse_args()
    data=build(args.root,args.atlas) if args.rebuild else {
        k:json.loads((args.atlas/(k+".json")).read_text(encoding="utf-8")) for k in ("cases","sources","edges")}
    validate(data)
    if args.rebuild:
        for key,value in data.items():
            (args.atlas/(key+".json")).write_bytes((json.dumps(value,ensure_ascii=False,indent=1)+"\n").encode())
    print(json.dumps({k:len(v) for k,v in data.items()},ensure_ascii=False))


if __name__=="__main__":
    main()
