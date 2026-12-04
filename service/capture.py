"""Import an identified public KIND original, then queue the regular research workers."""
import argparse
from . import collector, jobs
from .research import catalogue
from .store import database, initialize, now

STOCK={"비트맥스":("377030","K"),"금양":("001570","Y")}


def capture(case):
    c=next(x for x in catalogue("cases") if x["id"]==case)
    if c["group"] not in STOCK or not c["url"].startswith("https://kind.krx.co.kr/external/"):
        raise ValueError("직접 내려받을 수 있는 KIND 사례를 선택하세요")
    receipt="KIND-"+case
    doc_id=collector.kind_document("case-"+case,lambda:None)
    stock,market=STOCK[c["group"]]
    with database() as db:
        db.execute("INSERT OR IGNORE INTO filing VALUES(?,?,?,?,?,?,?,?)",
                   (receipt,"",stock,c["group"],c["title"],c["available"],"KIND 원문 확보",2))
        db.execute("INSERT OR IGNORE INTO discovery VALUES(?,?,?,?)",(receipt,market,now(),now()))
        for kind in ("agents","assess"):
            jobs.enqueue(db,kind,{"document":doc_id,"receipt":receipt},kind+"/"+doc_id)
    return receipt,doc_id


def main():
    choices=[c["id"] for c in catalogue("cases") if c["group"] in STOCK and c["url"].startswith("https://kind.krx.co.kr/external/")]
    parser=argparse.ArgumentParser(description="공개 KIND 원문을 로컬 원장과 분석 대기열에 추가")
    parser.add_argument("case",choices=choices)
    args=parser.parse_args()
    initialize()
    try:
        receipt,doc=capture(args.case)
    except (collector.SourceError,collector.AccessNeeded) as exc:
        parser.exit(2,str(exc)+"\n")
    print(receipt,doc)
    print("python -m service 실행 후 공시 수집 화면에서 결과를 확인하세요.")


if __name__=="__main__":
    main()
