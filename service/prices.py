"""Attach dated official market observations to the issuer's evidence register."""
import argparse
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from urllib.parse import urlsplit

from .store import add_relation, database, digest, doc, dump, entity, initialize, span


def import_prices(db,source):
    count=0
    for i,row in enumerate(csv.DictReader(source),2):
        try:
            stock=row["stock"].strip()
            trade=date.fromisoformat(row["day"])
            public=date.fromisoformat(row["available"])
            host=urlsplit(row["source"])
            if (not re.fullmatch(r"\d{6}",stock) or public<trade or host.scheme!="https" or
                host.hostname not in {"data.krx.co.kr","openapi.krx.co.kr","kind.krx.co.kr"}):
                raise ValueError
            close=Decimal(row["close"].replace(",",""))
            index=Decimal(row["benchmark_close"].replace(",",""))
            volume=int(row["volume"].replace(",",""))
            if (not all(v.is_finite() and v>0 for v in (close,index)) or volume<0 or
                not row["benchmark"].strip() or row["basis"] not in {"수정","비수정"}):
                raise ValueError
        except (InvalidOperation,ValueError,KeyError,AttributeError):
            raise ValueError(f"{i}행의 종목·일자·가격·지수·거래량 또는 KRX 출처를 확인하세요") from None
        actor="C:"+stock
        entity(db,dict(id=actor,name=row["name"],type="listed",aliases=[]))
        key="price/"+stock+"/"+trade.isoformat()+"/"+digest(dump(row).encode())[:16]
        body=f"{trade} {row['name']} {row['basis']} 종가 {close}원, 거래량 {volume}주, {row['benchmark']} 지수 {index}."
        doc(db,key,row["name"]+" 가격 관측",row["source"],public.isoformat(),"시장자료 대조표","","사용자 제공 KRX 관측",body)
        sid=key+"@row"
        span(db,sid,key,"시세 입력 행 · 가격 기준 "+row["basis"],body)
        add_relation(db,dict(id=key,source=actor,target=actor,kind="시장 관측",label=body,date=trade.isoformat()),public.isoformat(),sid,"KRX 자료 입력 · 거래주체 미상")
        count+=1
    return count


def main():
    parser=argparse.ArgumentParser(description="KRX에서 확인한 가격·비교지수 관측 CSV를 근거 원장에 추가")
    parser.add_argument("csv",type=Path)
    args=parser.parse_args()
    initialize()
    with args.csv.open(encoding="utf-8-sig",newline="") as source,database() as db:
        print(f"{import_prices(db,source)}행 대조")


if __name__=="__main__":
    main()
