"""OpenDART list reconciliation, immutable document versions and attachments."""
import io
import json
import os
import re
import zipfile
from datetime import date, timedelta
from pathlib import PurePosixPath
from urllib.parse import urlsplit,urljoin
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from .store import BITMAX, add_relation, database, digest, doc, dump, entity, gap, home, item, now, rows, setval, setting, span
from .checks import audit_block
from . import stake_tables

BASE="https://opendart.fss.or.kr/api/"
PRIORITY=re.compile("전환사채|신주인수권|교환사채|전환가액|유상증자|최대주주|대량보유|주식양수|자기전환사채|담보|경영권|불성실")
MAX_BYTES=60*1024*1024


class AccessNeeded(Exception):
    pass


class SourceError(Exception):
    pass


def dart_key():
    return next((os.environ[k].strip() for k in ("OPENDART_API_KEY","DART_API_KEY","OPEN_DART_API_KEY") if os.environ.get(k,"").strip()),"")


def request(endpoint, **params):
    key=dart_key()
    if not key:
        raise AccessNeeded("OpenDART 인증키 설정 대기")
    try:
        with requests.get(BASE+endpoint,params={"crtfc_key":key,**params},timeout=(5,35),stream=True) as response:
            if response.status_code!=200:
                raise SourceError(f"OpenDART HTTP {response.status_code}")
            buf=io.BytesIO()
            for chunk in response.iter_content(65536):
                buf.write(chunk)
                if buf.tell()>MAX_BYTES:
                    raise SourceError("공시 파일 크기 한도 초과 · 수동 검토")
            raw=buf.getvalue()
    except requests.RequestException as exc:
        raise SourceError("OpenDART 연결 실패 · "+type(exc).__name__) from None
    if raw.startswith(b"PK"):
        return raw
    try:
        if raw.lstrip().startswith(b"<"):
            root=ET.fromstring(raw)
            obj={c.tag:c.text for c in root}
        else:
            obj=json.loads(raw)
    except (ValueError,ET.ParseError):
        raise SourceError("OpenDART 응답 형식 확인 필요") from None
    code=obj.get("status")
    if code in ("000","013"):
        return obj
    if code in ("010","011","012","901"):
        raise AccessNeeded(f"OpenDART 인증 상태 확인 ({code})")
    raise SourceError("OpenDART 응답 "+str(code)+" · "+str(obj.get("message",""))[:120])


def members(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files=[f for f in archive.infolist() if not f.is_dir()]
        if len(files)>1500 or sum(f.file_size for f in files)>MAX_BYTES*3:
            raise SourceError("공시 압축파일 크기 한도 초과 · 수동 검토")
        for f in files:
            yield f.filename,archive.read(f)


def directory(db):
    if setting(db,"corp_directory")==now()[:10]:
        return
    raw=request("corpCode.xml")
    if not isinstance(raw,bytes):
        raise SourceError("기업 고유번호 파일 미확보")
    for _,body in members(raw):
        for c in ET.fromstring(body).iter("list"):
            db.execute("INSERT OR REPLACE INTO corp VALUES (?,?,?)",tuple((c.findtext(k) or "").strip() for k in ("corp_code","stock_code","corp_name")))
    setval(db,"corp_directory",now()[:10])


def save_listing(db,f):
    receipt=f["rcept_no"]
    if not re.fullmatch(r"\d{14}",receipt):
        raise SourceError("접수번호 형식 확인 필요")
    stock=f.get("stock_code","").strip()
    day=date.fromisoformat(f["rcept_dt"]).isoformat()
    priority=1 if stock=="377030" else (2 if PRIORITY.search(f["report_nm"]) or "정정" in f["report_nm"] else 5)
    db.execute("""INSERT INTO filing VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(receipt) DO UPDATE SET
        corp=excluded.corp,stock=excluded.stock,name=excluded.name,title=excluded.title,day=excluded.day,priority=min(filing.priority,excluded.priority)""",
        (receipt,f["corp_code"],stock,f["corp_name"],f["report_nm"],day,"목록 확보",priority))
    actor="C:"+stock if stock else "DART:"+f["corp_code"]
    entity(db,dict(id=actor,name=f["corp_name"],type="listed" if stock else "private",aliases=[],summary="DART 공시 제출 법인",corp_code=f["corp_code"]))
    db.execute("INSERT OR REPLACE INTO corp VALUES (?,?,?)",(f["corp_code"],stock,f["corp_name"]))
    return receipt


def enumerate_dates(start,end,corp,check,screen_all=False,market_code="K"):
    from .jobs import enqueue
    page=1
    observed=set()
    total=None
    while True:
        check()
        params=dict(bgn_de=start.strftime("%Y%m%d"),end_de=end.strftime("%Y%m%d"),last_reprt_at="N",page_count=100,page_no=page,sort="date",sort_mth="asc")
        if corp:
            params["corp_code"]=corp
        else:
            params["corp_cls"]=market_code
        obj=request("list.json",**params)
        n=int(obj.get("total_page",0))
        total=int(obj.get("total_count",0))
        with database() as db:
            for f in obj.get("list",[]):
                receipt=save_listing(db,f)
                observed.add(receipt)
                db.execute("INSERT OR IGNORE INTO discovery(receipt,market,found) VALUES(?,?,?)",
                           (receipt,f.get("corp_cls") or (market_code if not corp else ""),now()))
                if not corp or screen_all:
                    enqueue(db,"filing",{"receipt":receipt},"filing/"+receipt)
        if page>=n:
            break
        page+=1
    if len(observed)!=total:
        raise SourceError(f"공시 목록 재대조 필요 · 목록 {total}건 / 고유 접수번호 {len(observed)}건")
    with database() as db:
        subject=corp or {"K":"KOSDAQ","Y":"KOSPI"}[market_code]
        gap(db,f"list/{subject}/{start}/{end}",subject,"공시 목록","목록 대조",f"{start} ~ {end} · {total}건")
    return total


def market(check,progress):
    today=date.fromisoformat(now()[:10])
    with database() as db:
        last=setting(db,"market_through")
    for code in ("Y","K"):
        n=enumerate_dates(today,today,None,check,market_code=code)
        progress(f"{today} {code} 공시 {n}건")
    with database() as db:
        from .jobs import enqueue
        first=date.fromisoformat(last) if last else today-timedelta(days=1)
        for i in range(max(0,(today-first).days)):
            day=(first+timedelta(days=i)).isoformat()
            enqueue(db,"recover",{"day":day},"recover/"+day)
        setval(db,"market_through",today)


CASE_WINDOWS=(
    ("2025-07-14",("377030","053350")),  # issuer and the reported fund investor
    ("2026-04-28",("377030",)), ("2024-09-27",("001570",)),
    ("2025-02-18",("069460",)), ("2025-04-18",("007570",)),
)


def case_filings(args,check,progress):
    if not dart_key():
        raise AccessNeeded("사건 관련 공시 수집 · OpenDART 키 설정 대기")
    with database() as db:
        directory(db)
        row=db.execute("SELECT code FROM corp WHERE stock=?",(args["stock"],)).fetchone()
    if not row:
        raise SourceError("사건 관련 회사 고유번호 미확인")
    day=date.fromisoformat(args["day"])
    count=enumerate_dates(day-timedelta(days=30),min(day+timedelta(days=30),date.fromisoformat(now()[:10])),
                          row[0],check,screen_all=True)
    progress(f"{args['stock']} {day} 전후 공시 {count}건")


def history(args,check,progress):
    from .jobs import enqueue
    subject=args["subject"]
    cutoff=date.fromisoformat(args.get("cutoff") or now()[:10])
    stock=subject.removeprefix("C:")
    with database() as db:
        local=db.execute("SELECT name,type FROM entity WHERE id=?",(subject,)).fetchone()
        if local and local["type"] in ("person","fund","gov"):
            peers=rows(db,"""SELECT DISTINCT CASE WHEN src=? THEN dst ELSE src END AS actor
                FROM relation WHERE src=? OR dst=?""",(subject,subject,subject))
            for peer in peers:
                if re.fullmatch(r"C:\d{6}",peer["actor"]):
                    enqueue(db,"history",{"subject":peer["actor"]},"history/"+peer["actor"])
            gap(db,"history/"+subject,subject,"주체 전체 이력","당사자 대조 필요","개별 연대기·별칭 및 상대 법인의 전체 공시와 대조")
            return "개별 연대기 색인 · 상대 법인 공시와 당사자 대조 대기"
        if not dart_key():
            raise AccessNeeded("OpenDART 인증키 설정 대기 · 기존 이력은 조회 가능")
        directory(db)
        if re.fullmatch(r"\d{6}",stock):
            hit=db.execute("SELECT code,name FROM corp WHERE stock=?",(stock,)).fetchone()
        elif subject.startswith("DART:"):
            hit=db.execute("SELECT code,name FROM corp WHERE code=?",(subject[5:],)).fetchone()
        else:
            hit=None
        if not hit:
            gap(db,"history/"+subject,subject,"주체 전체 이력","신원 대조 필요","공식 식별자·당사자 업무 이력 및 타사 공시 대조 · "+(local["name"] if local else subject))
            return "식별자 대조 필요"
        corp,name=hit
        entity(db,dict(id=subject,name=name,type="listed",aliases=[],summary="공시 원문 수집 대상",corp_code=corp))
    start_year=args.get("start_year",1999)
    for y in range(cutoff.year,start_year-1,-1):
        start=date(y,1,1);end=min(date(y,12,31),cutoff)
        with database() as db:
            if db.execute("SELECT 1 FROM coverage WHERE id=?",(f"list/{corp}/{start}/{end}",)).fetchone() and y<cutoff.year:
                continue
        n=enumerate_dates(start,end,corp,check,screen_all=True)
        progress(f"{name} {y}년 공시 {n}건")
    with database() as db:
        gap(db,"history/"+subject,subject,"주체 전체 이력","목록 대조","문서별 본문·첨부 판독 상태를 별도로 집계")


def _soup(body):
    from bs4 import UnicodeDammit
    decoded=UnicodeDammit(body,["utf-8","cp949"]).unicode_markup
    if not decoded:
        return None
    soup=BeautifulSoup(decoded,"html.parser")
    for tag in soup(["script","style"]):
        tag.decompose()
    return soup


def _table_id(key,name,anchor):
    return key+"@spc-"+digest((name+"\n"+anchor).encode("utf-8"))[:20]


def restore_stake_spans(db, document, parts, check):
    """Rebuild missing table coordinates only from the archived bytes of this exact document."""
    if any(stake_tables.read_excerpt(p) for p in parts) or not any(
            "최대출자자" in p["body"] or "대표조합원" in p["body"] for p in parts):
        return []
    key,sha=document["id"],document["hash"]
    suffix=".htm" if key.startswith("kind/") else ".zip" if key.startswith("dart/") else ""
    if not suffix or not re.fullmatch(r"[0-9a-f]{64}",sha or ""):
        return []
    path=home()/"originals"/(sha+suffix)
    if not path.is_file() or path.stat().st_size>MAX_BYTES:
        return []
    raw=path.read_bytes()
    if digest(raw)!=sha:
        return []
    found=[]
    try:
        for name,body in ([("source.htm",raw)] if suffix==".htm" else members(raw)):
            check()
            if PurePosixPath(name.lower()).suffix not in (".htm",".html",".xml",".xhtml"):
                continue
            soup=_soup(body)
            if soup:
                for anchor,excerpt in stake_tables.excerpts(soup):
                    found.append(dict(id=_table_id(key,name,anchor),anchor=(name+" · " if suffix==".zip" else "")+anchor,body=excerpt))
    except (zipfile.BadZipFile,SourceError):
        return []
    for row in found:
        span(db,row["id"],key,row["anchor"],row["body"])
    return found


def blocks(body, filename):
    ext=PurePosixPath(filename.lower()).suffix
    if ext==".pdf":
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(body))
        for i,page in enumerate(reader.pages,1):
            yield f"PDF {i}쪽",(page.extract_text() or "").strip()
        return
    if ext not in (".xml",".htm",".html",".xhtml",".txt"):
        return
    soup=_soup(body)
    if not soup:
        return
    tags={"tr","p","title","subtitle","tu","te","th","td","section-title","h1","h2","h3"}
    # Walk every text leaf once, including text outside conventional DART paragraphs.
    chunks={}
    for leaf in soup.find_all(string=True):
        from bs4.element import Comment, Declaration, ProcessingInstruction, Doctype
        if isinstance(leaf,(Comment,Declaration,ProcessingInstruction,Doctype)) or not leaf.strip():
            continue
        parent=leaf.find_parent("tr") or leaf.find_parent(tags) or leaf.parent
        chunks.setdefault(id(parent),[parent.name,[]])[1].append(leaf.strip())
    for i,(tag,words) in enumerate(chunks.values(),1):
        yield f"{'표 행' if tag=='tr' else '문단'} {i}"," | ".join(words)
    yield from stake_tables.excerpts(soup)


def ingest(receipt, raw, check):
    if not isinstance(raw,bytes):
        raise SourceError("공시 원문 파일 미확보")
    fingerprint=digest(raw)
    location=home()/"originals"
    location.mkdir(exist_ok=True)
    path=location/(fingerprint+".zip")
    if not path.exists():
        temp=path.with_suffix(".part")
        temp.write_bytes(raw);temp.replace(path)
    with database() as db:
        f=db.execute("SELECT * FROM filing WHERE receipt=?",(receipt,)).fetchone()
        url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo="+receipt
        key=f"dart/{receipt}/{fingerprint[:12]}"
        title=f["title"] if f else receipt
        published=f["day"] if f else date.fromisoformat(receipt[:8]).isoformat()
        doc(db,key,title,url,published,"공시 원문",fingerprint,"원문 확보")
        missing=0;count=0
        for idx,(name,body) in enumerate(members(raw)):
            check()
            part=0;failed=False
            try:
                for anchor,text in blocks(body,name):
                    if not text:
                        failed=True
                        continue
                    for start in range(0,len(text),4500):
                        sid=_table_id(key,name,anchor) if anchor.startswith(stake_tables.PREFIX) else f"{key}@{idx}.{part}"
                        excerpt=text[start:start+4500]
                        span(db,sid,key,name+" · "+anchor+(f" · {start+1}자" if start else ""),excerpt)
                        audit_block(db,key,sid,excerpt)
                        part+=1
            except (ValueError,RuntimeError,OSError) as error:
                failed=True
            if failed or not part:
                gap(db,key+"/"+name,receipt,"첨부 판독","검토 필요",name)
                missing+=1
            item(db,key,"member",idx,"판독 일부" if failed or not part else "판독",name)
            count+=part
        state="부분 판독" if missing or not count else "본문 판독"
        db.execute("UPDATE discovery SET fetched=coalesce(fetched,?) WHERE receipt=?",(now(),receipt))
        db.execute("UPDATE document SET state=? WHERE id=?",(state,key))
        db.execute("UPDATE filing SET state=? WHERE receipt=?",(state,receipt))
        if f and (f["stock"] or f["corp"]) and count:
            actor="C:"+f["stock"] if f["stock"] else "DART:"+f["corp"]
            if db.execute("SELECT 1 FROM entity WHERE id=?",(actor,)).fetchone():
                sid=key+"@filing"
                span(db,sid,key,"공시 목록 · 접수번호 "+receipt,title)
                add_relation(db,dict(id=key+"/filed",source=actor,target=actor,kind="공시",
                    label=title,date=published,detail="공시 제출 · 거래 이행 여부는 본문 대조 필요",issuer=actor),
                    published,sid,"공시 제출 · 원문 확보")
        if f and "정정" in title:
            gap(db,key+"/amend",receipt,"정정 전후 대조","필드 대조 필요","원공시와 변경된 필드의 원문 대조")
            base=re.sub(r"\[[^]]*정정[^]]*\]\s*","",title)
            for old in db.execute("SELECT receipt FROM filing WHERE corp=? AND title=? AND day<=? AND receipt<>?",(f["corp"],base,published,receipt)):
                db.execute("INSERT OR IGNORE INTO amendment VALUES (?,?,?,?)",(receipt,old[0],"원문 대조 필요","후보"))
        if receipt=="20261201000257" and count:
            gap(db,"H17/primary",BITMAX,"정정 원문","원문 확보 · 조건 대조 대기",key)
    return key


def kind_document(seed_id,check):
    with database() as db:
        r=db.execute("SELECT data FROM seed WHERE id=?",(seed_id,)).fetchone()
        if r:
            seed=json.loads(r[0])
        else:
            from .research import catalogue
            c=next((x for x in catalogue("cases") if seed_id=="case-"+x["id"]),None)
            if not c:
                raise SourceError("공시 시드 없음")
            seed=dict(source_url=c["url"],title=c["title"],document_published_at=c["available"])
    url=seed["source_url"]
    if not re.fullmatch(r"https://kind\.krx\.co\.kr/external/[\d/]+/\d+\.htm",url):
        raise SourceError("지원하는 KIND 원문 주소를 확인하세요.")
    check()
    try:
        with requests.get(url,timeout=(4,20),allow_redirects=False,stream=True) as response:
            if response.status_code!=200:
                raise SourceError(f"KIND 원문 HTTP {response.status_code}")
            buffer=io.BytesIO()
            for chunk in response.iter_content(65536):
                buffer.write(chunk)
                if buffer.tell()>MAX_BYTES:
                    raise SourceError("KIND 원문 파일 크기 한도 초과")
            raw=buffer.getvalue()
    except requests.RequestException as exc:
        raise SourceError("KIND 원문 연결 실패 · "+type(exc).__name__) from None
    parsed=list(blocks(raw,"source.htm"))
    if not parsed or not any(word in text for _,text in parsed for word in ("보고서","금융위원회","한국거래소","투자설명서","공시")):
        raise SourceError("KIND 문서 표지·본문 확인 필요")
    fingerprint=digest(raw)
    key="kind/"+seed_id+"/"+fingerprint[:12]
    folder=home()/"originals";folder.mkdir(exist_ok=True)
    path=folder/(fingerprint+".htm")
    if not path.exists():
        temporary=path.with_suffix(".part");temporary.write_bytes(raw);temporary.replace(path)
    with database() as db:
        doc(db,key,seed["title"],url,seed["document_published_at"],"공시 원문",fingerprint,"본문 판독")
        for i,(anchor,body) in enumerate(parsed):
            for start in range(0,len(body),4500):
                sid=_table_id(key,"source.htm",anchor) if anchor.startswith(stake_tables.PREFIX) else f"{key}@{i}.{start}"
                span(db,sid,key,anchor,body[start:start+4500])
                audit_block(db,key,sid,body[start:start+4500])
        soup=BeautifulSoup(raw,"html.parser")
        for i,tag in enumerate(soup.select("img[src],iframe[src],a[href]")):
            link=urljoin(url,tag.get("src") or tag.get("href"))
            if urlsplit(link).scheme in {"https","http"} and link!=url:
                item(db,key,"attachment_link",i,"연결 자료 검토",link)
                gap(db,f"{key}/link/{i}",seed_id,"원문 연결 자료","검토 대기",link)
        gap(db,"kind/"+seed_id,seed_id,"공식 원문","본문 판독",key)
    return key

