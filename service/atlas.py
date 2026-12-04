"""As-of views of public case evidence and reviewed, directed transaction patterns."""
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache

from . import case_audit
from .store import ROOT

FOLDER = ROOT / "research" / "atlas"


def _index():
    return _load(tuple((FOLDER / (name+".json")).stat().st_mtime_ns for name in ("cases","sources","edges","reviewed")))


@lru_cache(maxsize=1)
def _load(stamp):
    def load(name):
        return json.loads((FOLDER / (name + ".json")).read_text(encoding="utf-8-sig"))

    cards = {c["id"]: c for c in load("cases")}
    sources = {s["id"]: s for s in load("sources")}
    families, edges, reviews = defaultdict(list), defaultdict(list), defaultdict(list)
    for c in cards.values():
        families[c.get("canonical_id") or c["id"]].append(c)
    for e in load("edges"):
        edges[e["case_id"]].append(e)
    for r in load("reviewed"):
        if r["case_id"] not in cards:
            raise ValueError("검토 근거의 사건 ID 확인 필요 " + r["case_id"])
        reviews[r["case_id"]].append(r)
    return cards, sources, families, edges, reviews


def _day(value):
    return date.fromisoformat(value).isoformat() if value else date.max.isoformat()


def _visible(value, day):
    return bool(value) and value[:10] <= day


def _complete(c, day):
    return bool(c["clauses"]) and all(_visible(k["available"], day) for k in c["clauses"])


def detail(case_id, as_of=None):
    cards, registry, families, records, reviews = _index()
    day = _day(as_of)
    canonical = cards.get(case_id, {}).get("canonical_id") or case_id
    audit = case_audit.investigations().get(canonical)
    nodes, edges, sources, clauses, visible, stages = {}, [], {}, [], [], []
    dated_titles, gaps, related, motifs_found, first_days = [], [], set(), [], []

    def node(label, kind):
        # Node identity is scoped to one incident and one entity kind.
        ident = (kind or "기타") + "/" + label
        nodes[ident] = dict(id=ident, label=label, type=kind or "기타")
        return ident

    def stage_at(reported, available, label):
        dated = re.fullmatch(r"\d{4}-\d{2}-\d{2}", reported or "")
        stages.append((reported if dated and reported<=available else "",available,label))

    if audit:
        byid={s["id"]:s for s in audit["sources"]}
        for i,claim in enumerate(audit["claims"],1):
            source=byid[claim["source"]]
            published=source["day"]
            if published>day:
                continue
            rid=f"AUDIT-{canonical}-{source['id']}"
            basis=source["kind"]+" · 근거 요지"
            sources[rid]=dict(id=rid,title=source["title"],url=source["url"],publisher=source["publisher"],
                              published=published,available=published,kind=source["kind"],verified=True,
                              access="공개 본문 대조")
            first_days.append(published)
            dated_titles.append((published,source["title"]))
            record_id=f"AUDIT-{canonical}/{i}"
            clause=dict(id=record_id,field=claim["field"],text=claim["text"],available=published,
                        source_ids=[rid],basis=basis,assertion_subject=claim["subject"],stage=claim["stage"],
                        occurred_at=claim.get("occurred_at",""),locator=claim["locator"])
            clauses.append(clause)
            if claim["field"]=="stage":
                stage_at(published,published,claim["text"])
            if claim.get("edge"):
                a,ak,relation,b,bk=claim["edge"]
                edges.append(dict(id=record_id,case_id=canonical,source=node(a,ak),target=node(b,bk),
                                  predicate=relation,quote=claim["text"],url=source["url"],published=published,
                                  available=published,provenance=basis,anchor=claim["locator"],stage=claim["stage"],
                                  occurred_at=clause["occurred_at"],assertion_subject=claim["subject"],source_ids=[rid]))
        if first_days and canonical in cards:
            visible.append(canonical)
            related.update(c["id"] for c in families[canonical])
        for pattern in audit.get("patterns",[]):
            if all(byid[audit["claims"][n-1]["source"]]["day"]<=day for n,_ in pattern["steps"]):
                motifs_found.append(pattern["id"])

    investigation=None
    if audit and day>=case_audit.SNAPSHOT:
        gaps.extend(audit["gaps"])
        investigation={**{k:audit[k] for k in ("status","searches")},"available":case_audit.SNAPSHOT}

    for c in families.get(canonical, []):
        cid = c["id"]
        verified = [r for r in reviews[cid] if _visible(r["published"], day)]
        if not _visible(c.get("available"), day) and not verified:
            continue
        if cid not in visible:
            visible.append(cid)
        first_days.extend(r["published"] for r in verified)
        if _visible(c.get("available"), day):
            first_days.append(c["available"])
        editorial = _complete(c, day)
        if editorial:
            compiled=max(k["available"] for k in c["clauses"])
            dated_titles.append((compiled, c["title"]))
            stage_at(c.get("as_of"), compiled, c["stage"])
            related.update(c.get("related_ids", []))
            if c.get("limitations"):
                gaps.append(c["limitations"])
        active = {k["id"]: k for k in c["clauses"] if _visible(k["available"], day)}
        clauses.extend(active.values())
        for k in active.values():
            if k["field"] == "stage":
                stage_at(c.get("as_of") if "편집" in k["basis"] else k["available"],k["available"],k["text"])
        ids = {sid for k in active.values() for sid in k["source_ids"]}
        if editorial:
            ids.update(c["source_ids"])
        for sid in sorted(ids):
            src = registry[sid]
            if _visible(src.get("available") or src.get("published"), day):
                sources[sid] = src
                if src.get("url") and _visible(src.get("published"), day):
                    dated_titles.append((src["published"], src["title"]))
        for e in records[cid]:
            if not _visible(e.get("available"), day) or e["clause_id"] not in active:
                continue
            evidence = active[e["clause_id"]]
            refs = [sources[s] for s in e["source_ids"] if s in sources]
            if not refs:
                continue
            primary = refs[0]
            edges.append({**e, "source":node(e["source"], e.get("source_type")), "target":node(e["target"], e.get("target_type")),
                          "quote":evidence["text"], "anchor":e["clause_id"], "url":primary.get("url",""),
                          "published":e["available"], "provenance":e["basis"]})
        for r in verified:
            rid = "REVIEW-" + cid + "-" + r["published"]
            src = dict(id=rid,title=r["title"],url=r["url"],publisher=r["publisher"],published=r["published"],
                       available=r["published"],kind=r["stage"],access="근거 문단 대조",locator=r["anchor"])
            sources[rid] = src
            dated_titles.append((r["published"], r["title"]))
            stage_at(r["published"],r["published"],r["stage"])
            for i,(a,ak,verb,b,bk,label) in enumerate(r["edges"],1):
                edges.append(dict(id=f"{rid}-{i}",case_id=cid,source=node(a,ak),target=node(b,bk),relation=verb,
                                  predicate=label,quote=label,url=r["url"],published=r["published"],available=r["published"],
                                  provenance="원문 대조 · 근거 요지",anchor=r["anchor"],source_ids=[rid],stage=r["stage"]))
                edges[-1].update(r.get("edge_details",{}).get(str(i),{}))
            if r.get("pattern"):
                motifs_found.append(r["pattern"])
    if not visible or (case_id != canonical and case_id not in visible):
        return None
    permitted = [cards[k] for k in visible if _complete(cards[k], day)]
    representative = next((c for c in permitted if c["id"] == canonical), next(iter(permitted), {}))
    stage = max(stages, default=("","", "절차 상태 확인 대기"))[2]
    title = representative.get("title") or max(dated_titles, default=("", "공개 근거"))[1]
    reviewed = sum(e["provenance"] not in {"편집 카드","편집 원장"} and "편집" not in e["provenance"]
                   and str(e.get("url","")).startswith(("https://","http://")) for e in edges)
    if not reviewed:
        gaps.append("원문에서 거래 당사자·계약·자금 경로를 추가 대조해야 합니다.")
    if not any(str(s.get("url","")).startswith(("http://","https://")) for s in sources.values()):
        gaps.append("이 기준일에 연결된 외부 원문이 없습니다.")
    if not nodes:
        node(title, "사건")
    return dict(id=canonical, title=title, category=representative.get("category","공개 근거"), stage=stage,
                card_ids=visible, available=min(first_days), sources=list(sources.values()), nodes=list(nodes.values()),
                edges=edges, clauses=clauses, gaps=list(dict.fromkeys(gaps)),
                related_ids=sorted(i for i in related-set(visible) if i in cards and _visible(cards[i]["available"],day)),
                pattern_ids=motifs_found,investigation=investigation,
                coverage={"nodes":len(nodes),"edges":len(edges),"reviewed_edges":reviewed,"sources":len(sources)},
                stages=[dict(as_of=d,available=a,stage=s) for d,a,s in sorted(set(stages))])


def summaries(as_of=None):
    out = []
    for ident in _index()[2]:
        record = detail(ident, as_of)
        if record:
            out.append({k:record[k] for k in ("id","title","category","stage","card_ids","available","coverage","gaps","pattern_ids","investigation")})
    return out


def case_ids_for_group(group):
    if not group:
        return set()
    cards, _, families, _, _ = _index()
    found = set()
    for c in cards.values():
        if c.get("group")==group or group in c.get("title","") or (group.startswith("ELS") and "ELS" in c.get("title","")):
            found.update(k["id"] for k in families[c.get("canonical_id") or c["id"]])
    return found


def comparables(text, as_of, exclude_ids=(), limit=4):
    """Retrieve dated case paths for hypothesis generation, including attributed editorial paths."""
    from .research import words
    terms = words(text[:20000])
    if not terms:
        return []
    cutoff=(date.fromisoformat(as_of)-timedelta(days=1)).isoformat()
    candidates=[]
    for group,cards in _index()[2].items():
        if group in exclude_ids or any(c["id"] in exclude_ids for c in cards):
            continue
        case=detail(group,cutoff)
        if not case:
            continue
        path=sorted((e for e in case["edges"] if e["predicate"]!="자료에서 언급"),
                    key=lambda e:"편집" in e["provenance"])
        snippets=[dict(id=e["id"],source=e["source"],predicate=e["predicate"],target=e["target"],
                       provenance=e["provenance"],published=e["published"],anchor=e["anchor"],url=e["url"]) for e in path]
        terms_here=words(case["title"]+" "+" ".join(" ".join((e["source"],e["predicate"],e["target"])) for e in path))
        score=len(terms & terms_here)
        if score>=2 and snippets:
            candidates.append((score,group,dict(case_id=group,title=case["title"],stage=case["stage"],edges=snippets[:7])))
    return [item for _,_,item in sorted(candidates,key=lambda x:(-x[0],x[1]))[:limit]]


def motifs(as_of=None, exclude_ids=()):
    cards, _, _, _, reviews = _index()
    excluded = set(exclude_ids)
    day = _day(as_of)
    out = []
    for cid, series in reviews.items():
        for r in series:
            canonical = cards[cid].get("canonical_id") or cid
            if not r.get("pattern") or r["published"] >= day or cid in excluded or canonical in excluded:
                continue
            steps=[]
            for order, idx in enumerate(r["path"],1):
                a,ak,relation,b,bk,_ = r["edges"][idx-1]
                steps.append(dict(role_from=a,relation=relation,role_to=b,order=order,source_types=[ak],target_types=[bk],
                                  evidence_id=f"REVIEW-{cid}-{r['published']}-{idx}"))
            out.append(dict(id=r["pattern"],case_id=canonical,case_title=r["title"],available=r["published"],
                            title=r["question"],counter=r["counter"],url=r["url"],source_ids=[f"REVIEW-{cid}-{r['published']}"],
                            steps=steps))
    for cid,audit in case_audit.investigations().items():
        if cid in excluded:
            continue
        registry={s["id"]:s for s in audit["sources"]}
        for pattern in audit.get("patterns",[]):
            steps,refs=[],{}
            for order,(i,relation) in enumerate(pattern["steps"],1):
                claim=audit["claims"][i-1]
                a,ak,_,b,bk=claim["edge"]
                src=registry[claim["source"]]
                refs[f"AUDIT-{cid}-{src['id']}"]=src
                steps.append(dict(role_from=a,relation=relation,role_to=b,order=order,source_types=[ak],target_types=[bk],
                                  evidence_id=f"AUDIT-{cid}/{i}",required=True))
            published=max(s["day"] for s in refs.values())
            if published<day:
                out.append(dict(id=pattern["id"],case_id=cid,case_title=cards[cid]["title"],available=published,
                                title=pattern["title"],counter=pattern["counter"],url=list(refs.values())[-1]["url"],
                                source_ids=list(refs),steps=steps))
    return out
