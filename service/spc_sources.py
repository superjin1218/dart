"""Bounded OpenDART lookback for a vehicle identified in the focal filing."""
import re
from datetime import date, timedelta

from . import collector, stake_tables
from .store import database, digest, doc, rows, span

REPORT = re.compile("사업보고서|반기보고서|분기보고서|감사보고서|대량보유|최대주주|주식등의대량|주식등의 대량")
OWNERS = re.compile("출자자|출자지분|지분율|지분률|의결권|업무집행|최대주주|특수관계|선임권|수익권|유한책임")


def collect(filing, nodes, check):
    if not collector.dart_key():
        return []
    day = date.fromisoformat(filing["day"])
    identified = {(n["subject_id"][5:], n["subject_name"]) for n in nodes
                  if n.get("subject_basis") == "id_in_filing" and n.get("subject_name")
                  and re.fullmatch(r"DART:\d{8}", n.get("subject_id",""))}
    results = []
    for code,name in sorted(identified)[:2]:
        check()
        listing = collector.request("list.json", corp_code=code, bgn_de=(day-timedelta(days=366)).strftime("%Y%m%d"),
                                   end_de=(day-timedelta(days=1)).strftime("%Y%m%d"), page_no=1, page_count=100,
                                   sort="date",sort_mth="desc",last_reprt_at="N")
        candidates=[]
        for f in listing.get("list",[]):
            if f.get("corp_code") != code or not re.fullmatch(r"\d{14}",f.get("rcept_no","")):
                continue
            published = date.fromisoformat(f["rcept_dt"])
            if day-timedelta(days=366) <= published < day and REPORT.search(f["report_nm"]):
                candidates.append((published.isoformat(), f["rcept_no"], f["report_nm"]))
        for published, receipt, title in sorted(set(candidates), reverse=True)[:2]:
            check()
            key = "spc-dart/" + receipt
            url = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt
            with database() as db:
                cached = rows(db,"SELECT * FROM span WHERE doc=? ORDER BY rowid",(key,))
            if not cached:
                raw = collector.request("document.xml",rcept_no=receipt)
                if not isinstance(raw,bytes):
                    continue
                chosen=[]
                tables=[]
                for filename, body in collector.members(raw):
                    check()
                    if not filename.lower().endswith((".htm",".html",".xml",".txt")):
                        continue
                    for anchor, paragraph in collector.blocks(body,filename):
                        if anchor.startswith(stake_tables.PREFIX):
                            tables.append((filename+" · "+anchor,paragraph[:4000]))
                            if len(tables)>=12:
                                break
                        elif len(chosen)<12 and OWNERS.search(paragraph):
                            chosen.append((filename+" · "+anchor,paragraph[:4000]))
                    if len(tables)>=12:
                        break
                with database() as db:
                    doc(db,key,title,url,published,"공시 원문",digest(raw),"SPC 관련 문단 발췌")
                    for i,(anchor,body) in enumerate((tables+chosen)[:12]):
                        span(db,key+"@"+str(i+1),key,anchor,body)
                    cached = rows(db,"SELECT * FROM span WHERE doc=? ORDER BY rowid",(key,))
            results.extend({**r,"type":"공시 원문","location":url,"published":published,
                            "subject_id":"DART:"+code,"subject_name":name,"subject_basis":"id_in_filing"} for r in cached)
    return results
