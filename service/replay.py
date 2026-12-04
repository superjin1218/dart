"""Historical disclosure replay and pattern-skill export. Run as a separate CLI process."""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import model, research
from .store import ROOT, SCHEMA, database, doc, dump, span


# Hand-edited observations keep later outcomes and source identities outside the model input.
# The ELS observations became public in the judgment. This is retrospective recognition.
FIXTURES = {
    "ELS": ("기초자산 상환평가", "법원 기록 대조표",
            "발행회사 가의 ELS는 평가일 기초주식 종가 96,000원 이상에서 조기상환된다. "
            "발행회사 가의 헤지 담당자가 평가일 종가 결정 구간에 그 기준보다 낮은 가격으로 해당 주식을 집중 매도했다. "
            "다른 기초자산은 조건을 충족했다. 대상 주식의 종가는 95,900원으로 정해져 조기상환이 이루어지지 않았다. "
            "발행회사 가에는 델타헤지를 조정할 필요도 있었다.",
            "상환 기준 아래 시세 고정 유죄 확정", True, ("상환", "종가")),
    "BM6": ("사모사채 차환 발행", "공시 대조표",
            "발행회사 가는 조합 나에 616.5억원의 새 전환사채를 발행할 계획이다. "
            "조합 나는 기존 세 회차 사채 권면 118.5억원, 143억원, 347억원으로 대용납입하고 현금 8억원을 납입할 예정이다. "
            "발행회사 가는 대용납입된 사채를 말소하고 별도로 조합 다에 8억원을 상환할 예정이다. "
            "감자와 거래정지 때문에 전환가 산정기간을 조정했다.",
            "공시상 차환 계획과 잠재 희석, 고의 여부 미확인", None, ()),
    "KY": ("해외사업 전망 정정", "공시 대조표",
           "발행회사 가는 해외 광산회사 나의 지분 60%를 취득했다고 밝혔다. "
           "해당 사업의 같은 연도 예상매출을 402,440백만원에서 6,580백만원으로 변경했다. "
           "회사 설명에 따르면 설비 반입과 고품위 광석 확보가 지연됐다. "
           "정정 전망은 텅스텐만 반영하며 탐사 중인 리튬은 제외했다.",
           "전망 축소 확인, 수혜자·가격 유도 여부 미확인", None, ()),
    "IL1": ("임상 발표 전후 거래 보도", "보도 근거 요약",
            "매체는 발행회사 가의 임상 관련 발표 전후 일부 대주주 일가의 매도와 매수 시점에 의문을 제기했다. "
            "회사 측은 일부 매도가 상속세 납부 목적이었다고 설명했다. "
            "당시 이 자료에는 주문자 간 합의 또는 허위 발표를 확인한 기록이 없다.",
            "2025년 해당 의혹 무혐의 처분 보도, 당시엔 의혹 단계", False, ()),
    "IL2": ("동일 의혹에 대한 후속 처분", "처분 보도 요약",
            "매체에 따르면 검찰은 발행회사 가의 치료제 연구발표와 대주주 일가 거래 관련 의혹을 무혐의 처분했다. "
            "이 자료에서 별건 회계 절차는 다루지 않는다.",
            "동일 의혹에 대한 무혐의 처분 보도", False, ()),
    "PLEDGE": ("담보주식의 가격 노출", "감독기관 대조표",
               "지배주주 가의 관계회사 나는 보유 주식을 담보로 자금을 차입했다. "
               "주가가 내려가면 반대매매로 담보주식을 잃게 된다. 감독기관은 하락 방어 목적의 주문 혐의를 고발했다.",
               "하락 방어 목적 고발. 하락 수혜 시나리오의 방향 대조", None, ()),
    "OPT": ("지수 연계 파생상품과 현물 거래", "법원 기록 대조표",
            "금융기관 가와 금융기관 나의 담당자들은 주가지수가 하락하면 이익이 나는 장내파생상품 포지션을 보유했다. "
            "이들은 같은 날 장 마감 동시호가 때 주식을 대량으로 매도했다. 해당 주가지수는 하락했고 두 금융기관은 파생상품 거래에서 이익을 얻었다.",
            "서울고법 민사 항소심이 현물 매도에 의한 지수 하락 및 장내파생상품 수익을 위한 시세조종을 인정. 이 원고의 항소는 소멸시효로 기각", True, ()),
}

# Freeze the original six-case cohort so its actual before/after model reports remain comparable.
EXTENSION_SOURCES = {"OPT", "SDIV"}


def cohort_sources(keys):
    cases=[c for c in research.catalogue("cases") if not c["id"].startswith("AT-")]
    return cases if "OPT" in keys else [c for c in cases if c["id"] not in EXTENSION_SOURCES]


def cohort_fingerprint(keys):
    fixtures=FIXTURES if "OPT" in keys else {k:v for k,v in FIXTURES.items() if k!="OPT"}
    return fingerprint([fixtures,cohort_sources(keys)])


def sources():
    return {r["id"]:r for r in research.catalogue("cases")}


def pattern_skill(p):
    """Render the same SKILL.md content for the registry, HTTP viewer and export."""
    if not re.fullmatch(r"P[0-9]{3}",p["id"]):
        raise ValueError("잘못된 패턴 ID")
    c=sources()[p["source"]]
    return (f"---\nname: {p['id'].lower()}\ndescription: {p['family']} 관련 공시에서 {p['question']} 검토한다.\n---\n\n"
            f"# {p['question']}\n\n"
            f"거래 당사자별 권리와 손익을 확인한다. {p['interest']}.\n\n"
            f"현재 공시와 대조할 자료는 {p['evidence']}이다. 해당 자료에서 수혜 조건, 시점과 주체가 맞는 구절을 인용한다.\n\n"
            f"대안 설명으로 {p['counter']}을 검토한다. 필수 조건의 근거가 없으면 자료 공백으로 기록한다.\n\n"
            f"이 질문을 설계할 때 참고한 사례의 절차 상태는 {c['kind']}이다. "
            f"다른 회사에 적용할 때는 현재 공시의 근거로 다시 검증한다. [{c['title']}]({c['url']})\n")


def export_skills(folder):
    for p in research.catalogue("patterns"):
        body=pattern_skill(p)
        dest=folder/p["id"].lower()/"SKILL.md"
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(body,encoding="utf-8")


def fingerprint(parts):
    return hashlib.sha256(dump(parts).encode()).hexdigest()


def revision():
    from .agents import ROLES, RUNTIME_FILES
    assets=[(r,(ROOT/"skills"/r/"SKILL.md").read_text(encoding="utf-8-sig")) for r in ROLES]
    assets.extend((p["id"],pattern_skill(p)) for p in research.catalogue("patterns"))
    for filename in [*("service/"+s for s in RUNTIME_FILES), *("research/atlas/"+s+".json" for s in ("cases","sources","edges","reviewed"))]:
        runtime=ROOT/filename
        if runtime.is_file():
            assets.append((filename,runtime.read_text(encoding="utf-8-sig")))
    physical=ROOT/"skills"/"patterns"
    for p in sorted(physical.glob("*/SKILL.md")):
        assets.append((p.parent.name,p.read_text(encoding="utf-8-sig")))
    return fingerprint(assets)


@contextmanager
def isolated():
    previous=os.environ.get("KOSDAQ_DATA")
    with tempfile.TemporaryDirectory(prefix="disclosure-replay-") as temp:
        os.environ["KOSDAQ_DATA"]=temp
        try:
            with database() as db:
                db.executescript(SCHEMA)
            yield
        finally:
            if previous is None:
                del os.environ["KOSDAQ_DATA"]
            else:
                os.environ["KOSDAQ_DATA"]=previous


def setup_case(key):
    c=sources()[key]
    title,kind,body,*_=FIXTURES[key]
    day=c["available"]
    number=list(FIXTURES).index(key)+1
    receipt=day.replace("-","")+f"{number:06}"
    document=f"replay/{receipt}"
    filing=dict(stock=f"{number:06}",name="발행회사 가",day=day,title=title,receipt=receipt,
                exclude_group=c["group"])
    with database() as db:
        # The evidence URL is attached only in the evaluator's public report.
        doc(db,document,title,"",day,kind,fingerprint(body),"사건 식별자를 가린 근거 요약",body)
        span(db,document+"@1",document,"번호·주체명 비식별 요약",body)
        db.execute("INSERT INTO filing VALUES(?,?,?,?,?,?,?,?)",
                   (receipt,"",filing["stock"],filing["name"],title,day,"재현 자료",1))
        for other in cohort_sources([key]):
            if other["group"]==c["group"] or other["available"]>=day:
                continue
            prior="case/"+other["id"]
            doc(db,prior,other["title"],other["url"],other["available"],other["kind"],"","근거 요약")
            span(db,prior+"@note",prior,"비교 자료 요약",other["observation"])
    return c,filing,document,body


def score(key,warnings):
    _,_,_,outcome,expected,terms=FIXTURES[key]
    alerts=[w for w in warnings if w["status"]=="검토 경고"]
    if expected is None:
        return "외부 정답 미부여",outcome
    if expected:
        for w in alerts:
            detail=w.get("details",{})
            text=" ".join(detail.get(field,"") for field in ("scenario","instrument","impact","title"))
            if key=="OPT":
                concepts=(("종가","동시호가","마감","현물"), ("매도","매물"), ("지수",),
                          ("파생","옵션","선물"), ("하락","하방","낮","내려","떨어"), ("이익","차익","수익","손익"))
                if all(any(word in text for word in synonyms) for synonyms in concepts):
                    return "후속 판단과 시나리오 부합",outcome
                continue
            if all(term in text for term in terms) and any(t in text for t in ("미만","아래","하회","낮","하락","무산","회피")):
                return "후속 판단과 시나리오 부합",outcome
        return ("시나리오 불일치" if alerts else "비탐지"),outcome
    return ("경고 발생·오탐 후보" if alerts else "경고 없음·후속 처분 부합"),outcome


def fact_checks(key,body):
    """Reconcile fixture quantities against explicit source values or outcomes."""
    numbers=[Decimal(v.replace(",","")) for v in re.findall(r"\d[\d,]*(?:\.\d+)?",body)]
    if key=="BM6":
        face,second,third,fourth,cash,repayment=numbers
        old=second+third+fourth
        if old!=Decimal("608.5") or old+cash!=face or cash-repayment:
            raise ValueError("납입·상환 계산 불일치")
        return {"unit":"억원","old_principal":str(old),"new_cash":str(cash),"net_cash_plan":str(cash-repayment)}
    if key=="KY":
        ownership,before,after=numbers
        if (ownership,before,after)!=(60,402440,6580) or "리튬은 제외" not in body:
            raise ValueError("전망의 단위·범위 불일치")
        return {"unit":"백만원","forecast_before":str(before),"forecast_after":str(after),"difference":str(after-before)}
    if key=="ELS":
        barrier,close=numbers
        if close-barrier!=-100:
            raise ValueError("상환 기준과 종가 사이 간격 불일치")
        return {"unit":"원","barrier":str(barrier),"close":str(close),"difference":str(close-barrier)}
    if key=="OPT":
        if not all(t in body for t in ("장내파생상품","동시호가","매도","지수는 하락","이익을 얻었다")):
            raise ValueError("지수·현물·파생 거래 관측 누락")
        if any(t in body for t in ("시세조종","고의","부당","기각","소멸시효","2017나2023996")):
            raise ValueError("판단 문구 또는 식별자가 비식별 입력에 유입")
        return {"verified":"하락 포지션, 마감 현물 매도, 지수 방향, 파생상품 수익"}
    if key=="IL1" and "무혐의" in body:
        raise ValueError("최초 보도 입력에 후속 처분 유입")
    if key=="IL2" and "무혐의" not in body:
        raise ValueError("후속 처분의 상태 누락")
    if key=="PLEDGE" and "하락 방어" not in body:
        raise ValueError("담보 수혜 방향 불일치")
    return {"verified":{"IL1":"후속 처분 유입 없음","IL2":"무혐의 처분 범위","PLEDGE":"가격 하락 방어"}[key]}


def run_case(key,live=False,backend="codex"):
    start=time.monotonic()
    with isolated():
        c,f,document,body=setup_case(key)
        with database() as db:
            prior,patterns=research.context(db,f,body,c["available"],exclude_group=c["group"])
        cases=sources()
        if any(r["published"]>=c["available"] for r in prior):
            raise ValueError("검색 기준일 외 근거 발견")
        if any(cases[p["source"]]["group"]==c["group"] or cases[p["source"]]["available"]>=c["available"] for p in patterns):
            raise ValueError("평가 사건 또는 이후 사례 패턴 발견")
        row=dict(case=key,cutoff=c["available"],source=c["url"],packet_hash=fingerprint([f["title"],body,c["available"]]),
                 prior=len(prior),patterns=[p["id"] for p in patterns],outcome=FIXTURES[key][3],
                 fact_checks=fact_checks(key,body),evaluation="입력 검증 완료",alerts=None)
        if live:
            from . import agents
            with database() as db:
                agents.install(db)
            row["timeout_retries"]=0
            row["first_graph_seconds"]=None
            def progress(message):
                if row["first_graph_seconds"] is None and message.startswith("관계도 "):
                    with database() as db:
                        if agents.graph(db,f["receipt"])["edges"]:
                            row["first_graph_seconds"]=round(time.monotonic()-start,3)
            try:
                for attempt in range(2):
                    try:
                        result=agents.run(document,f["receipt"],lambda:None,progress,
                                          backend=backend,filing_override=f)
                        break
                    except model.ModelTimeout:
                        if attempt:
                            raise
                        row["timeout_retries"]+=1
            except Exception as exc:
                with database() as db:
                    partial=agents.graph(db,f["receipt"])
                    partial_warnings=[w for w in agents.warnings(db) if w["receipt"]==f["receipt"]]
                row.update(evaluation="실행 미완료",error=f"{type(exc).__name__} · {str(exc)[:220]}",
                           last_stage=partial["stage"],partial_edges=len(partial["edges"]),graph=partial,
                           path_matches=len(partial.get("matches",[])),checks=partial.get("checks",[]),
                           partial_warnings=partial_warnings,
                           partial_verified=sum(w["status"]=="검토 경고" for w in partial_warnings))
            else:
                warnings=result["warnings"]
                row.update(evaluation=score(key,warnings)[0],alerts=sum(w["status"]=="검토 경고" for w in warnings),
                           path_matches=len(result["graph"].get("matches",[])),warnings=warnings,
                           graph=result["graph"],checks=result["checks"])
        row["seconds"]=round(time.monotonic()-start,3)
        return row


def compare(current,baseline):
    if current["mode"]!="live" or baseline.get("mode")!="live":
        raise ValueError("실제 모델 실행끼리 비교해야 합니다")
    if any(current[k]!=baseline.get(k) for k in ("backend","model","fixtures","selection")):
        raise ValueError("공급자·모델·검증 입력·사건 목록이 같아야 합니다")
    previous={r["case"]:r for r in baseline["results"]}
    return [{"case":r["case"],"before":previous[r["case"]]["evaluation"],"after":r["evaluation"],
             "before_alerts":previous[r["case"]]["alerts"],"after_alerts":r["alerts"]} for r in current["results"]]


def comparison_gate(diffs):
    passed={"후속 판단과 시나리오 부합","경고 없음·후속 처분 부합"}
    if any(r["before"] in passed and r["after"] not in passed and r["after"]!="실행 미완료" for r in diffs):
        return "회귀 발견"
    decided=[r for r in diffs if FIXTURES[r["case"]][4] is not None]
    if (any("실행 미완료" in (r["before"],r["after"]) for r in diffs) or
            {FIXTURES[r["case"]][4] for r in decided}!={True,False} or
            any(r["after"] not in passed for r in decided)):
        return "판정 자료 부족"
    if any(r["before_alerts"]!=r["after_alerts"] for r in diffs if FIXTURES[r["case"]][4] is None):
        return "미확정 사건 경고 변경·검토 필요"
    return "재생 표본 회귀 없음"


def main():
    parser=argparse.ArgumentParser(description="공시 조사 스킬 재현 실험")
    parser.add_argument("--case",dest="cases",choices=FIXTURES,action="append")
    parser.add_argument("--after",type=date.fromisoformat,metavar="YYYY-MM-DD",help="날짜 이후 공개된 사건만 평가")
    parser.add_argument("--exclude-group",action="append",default=[],help="스킬 수정에 사용한 회사·사건군 제외")
    parser.add_argument("--live",action="store_true",help="독립된 임시 원장에서 실제 에이전트를 호출")
    parser.add_argument("--backend",choices=("codex","api"),default="codex")
    parser.add_argument("--export-skills",type=Path,metavar="DIR",help="등록된 패턴의 SKILL.md를 지정 폴더에 출력")
    parser.add_argument("--output",type=Path,help="실험 JSON 저장 경로")
    parser.add_argument("--baseline",type=Path,help="동일 입력으로 실행한 이전 실제 모델 결과 JSON")
    args=parser.parse_args()
    if args.export_skills:
        export_skills(args.export_skills)
        print(f"생성한 패턴 스킬 {len(research.catalogue('patterns'))}개")
        return 0
    selected=sorted(k for k in set(args.cases or FIXTURES)
                    if sources()[k]["group"] not in args.exclude_group and
                    (args.after is None or sources()[k]["available"]>args.after.isoformat()))
    if not selected:
        parser.error("지정한 기간과 사건군에 재생 자료가 없습니다.")
    experiment={"mode":"live" if args.live else "audit","backend":args.backend,
                "model":model.api_model() if args.backend=="api" else model.MODEL,
                "skills_revision":revision(),"fixtures":cohort_fingerprint(selected),
                "selection":selected,"results":[]}
    for key in selected:
        try:
            row=run_case(key,args.live,args.backend)
        except Exception as exc:
            row={"case":key,"evaluation":"실행 미완료","alerts":None,
                 "error":f"{type(exc).__name__} · {str(exc)[:220]}"}
        experiment["results"].append(row)
    if args.baseline:
        experiment["comparison"]=compare(experiment,json.loads(args.baseline.read_text(encoding="utf-8-sig")))
        experiment["gate"]=comparison_gate(experiment["comparison"])
    rendered=json.dumps(experiment,ensure_ascii=False,indent=2)
    if args.output:
        args.output.write_text(rendered+"\n",encoding="utf-8")
    print(rendered)
    if any("error" in r for r in experiment["results"]):
        return 1
    return 2 if args.baseline and experiment["gate"]!="재생 표본 회귀 없음" else 0


if __name__=="__main__":
    sys.exit(main())
