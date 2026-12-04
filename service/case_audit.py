"""Read case-level investigations and export the coverage of the two supplied reports."""
import argparse
import csv
import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .store import ROOT

FOLDER = ROOT / "research" / "atlas" / "investigations"
SNAPSHOT = "2026-12-04"
INPUTS = {"DOC-175":"Korea_Market_Abuse_Cases_2026-12-04.md",
          "DOC-5Y":"국내증시_시세조종_5년_조사.md"}
STATUSES = ("핵심 거래 대조","일부만 대조","원문 미확보")
FIELDS = {"transaction","stage","counter","benefit","ownership","cash","orders"}


def files():
    return sorted(FOLDER.glob("*.json"))


def investigations():
    return _load(tuple((f,f.stat().st_mtime_ns) for f in files()))


@lru_cache(maxsize=1)
def _load(stamp):
    cases = {}
    for path,_ in stamp:
        data=json.loads(path.read_text(encoding="utf-8-sig"))
        for case in data["cases"]:
            cid=case["id"]
            if cid in cases:
                raise ValueError("중복 조사 ID "+cid)
            if case["status"] not in STATUSES or not case["gaps"] or not case["searches"]:
                raise ValueError("조사 상태 또는 조사 기록 누락 "+cid)
            if any(not x["query"].strip() or not x["result"].strip() for x in case["searches"]):
                raise ValueError("검색 기록 누락 "+cid)
            byid={s["id"]:s for s in case["sources"]}
            if len(byid)!=len(case["sources"]):
                raise ValueError("중복 출처 ID "+cid)
            for src in byid.values():
                link=urlsplit(src["url"])
                if (link.scheme not in ("http","https") or not link.hostname
                        or date.fromisoformat(src["day"]).isoformat()!=src["day"]
                        or src["day"]>SNAPSHOT or not all(src[k].strip() for k in ("title","publisher","kind"))):
                    raise ValueError("출처 날짜 또는 서지 확인 "+cid)
            for c in case["claims"]:
                if (c["source"] not in byid or c["field"] not in FIELDS or
                        not all(c[k].strip() for k in ("locator","subject","stage","text")) or
                        (c.get("edge") and (len(c["edge"])!=5 or any(not x.strip() for x in c["edge"])))):
                    raise ValueError("조사 문장 근거 또는 관계 확인 "+cid)
            related=[c for c in case["claims"] if c.get("edge") and c["field"] in {"transaction","orders","cash","ownership","benefit"}]
            if case["status"]==STATUSES[0] and (len(related)<2 or not any(c["field"] in {"transaction","orders","cash"} for c in related)):
                raise ValueError("핵심 거래와 방향 있는 근거 2개 이상 확인 "+cid)
            if bool(case["claims"])==(case["status"]==STATUSES[2]):
                raise ValueError("대조 상태와 근거가 불일치 "+cid)
            for pattern in case.get("patterns",[]):
                connected=set()
                if len(pattern["steps"])<2 or case["status"]!=STATUSES[0]:
                    raise ValueError("대조한 거래와 비교 경로 확인 "+cid)
                for n,relation in pattern["steps"]:
                    edge=case["claims"][n-1].get("edge") if 1<=n<=len(case["claims"]) else None
                    if not edge or not relation or (connected and not connected.intersection((edge[0],edge[3]))):
                        raise ValueError("비교 경로 연결 확인 "+cid)
                    connected.update((edge[0],edge[3]))
            cases[cid]=case
    return cases


def export(path, *, check=False):
    from . import atlas
    cards=atlas._index()[0]
    reviewed=investigations()
    cohort=[c for c in cards.values() if c["origin"] in INPUTS]
    required={c["canonical_id"] for c in cohort}
    if not reviewed.keys()<=required:
        raise ValueError("입력 범위 외 조사 "+", ".join(sorted(reviewed.keys()-required)))
    pending=required-reviewed.keys()
    if check and pending:
        raise ValueError("전수 조사 기록 누락 "+", ".join(sorted(pending)))
    if path:
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("w",encoding="utf-8-sig",newline="") as output:
            writer=csv.writer(output)
            writer.writerow(["입력 파일","카드 ID","대표 사건 ID","사건","대조 상태","원문 대조 연결",
                             "조사에서 대조한 출처","검색 기록","공개 근거 공백"])
            for c in cohort:
                ident=c["canonical_id"]
                case=atlas.detail(ident,SNAPSHOT)
                audit=reviewed.get(ident,{})
                used={a["source"] for a in audit.get("claims",[])}
                writer.writerow([INPUTS[c["origin"]],c["id"],ident,c["title"],
                    audit.get("status","조사 대기"),case["coverage"]["reviewed_edges"],
                    "\n".join(s["url"] for s in audit.get("sources",[]) if s["id"] in used),
                    "\n".join(s["query"]+" / "+s["result"] for s in audit.get("searches",[])),
                    "\n".join(audit.get("gaps",case["gaps"]))])
    return {"cards":len(cohort),"cases":len(required),"investigated":len(reviewed),"pending":len(pending),
            **{name:sum(c["status"]==name for c in reviewed.values()) for name in STATUSES}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    print(json.dumps(export(args.output,check=args.check),ensure_ascii=False))
