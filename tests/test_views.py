import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from service import agents
from service.app import app
from service.store import SCHEMA, database


class WarningViews(unittest.TestCase):
    receipt = "KIND-KY"
    document = "kind/case-KY/example"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"KOSDAQ_DATA": temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        with database() as db:
            db.executescript(SCHEMA)
            agents.install(db)
            db.execute("INSERT INTO filing VALUES(?,?,?,?,?,?,?,?)",
                       (self.receipt, "", "900000", "검증용회사", "검증용 계약", "2020-01-02", "본문 판독", 1))
            db.execute("INSERT INTO document VALUES(?,?,?,?,?,?,?,?)",
                       (self.document,"검증용 계약","https://kind.krx.co.kr/","2020-01-02","공시 원문","","본문 판독",""))
            ref={"evidence_id":"s","quote":"계약권 공개","url":"https://kind.krx.co.kr/"}
            graph={"nodes":[{"id":"n1","label":"검증용회사","type":"회사"},
                            {"id":"n2","label":"계약권","type":"권리"}],
                   "edges":[{"source":"n1","target":"n2","predicate":"보유",**ref}]}
            db.execute("INSERT INTO agent_run VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       ("run",self.document,self.receipt,"2020-01-02","C:900000","검증용회사","완료","sig",
                        json.dumps(graph),"2020-01-02","2020-01-02"))
            details={"title":"검증용 경고","scenario":"계약권 비교 가설","beneficiary":"검증용회사","impact":"희석 검토",
                     "alternative":"통상적 차환","conditions":[{"label":"가격 조건","state":"불명","quote":""}],
                     "basis":ref,"source_receipt":self.receipt,"document":self.document}
            db.execute("INSERT INTO warning_event VALUES(?,?,?,?,?)",
                       ("a"*32,"run","검토 경고",json.dumps(details),"2020-01-02"))

    def test_graph_and_recheck_with_feedback(self):
        url="/v1/warnings/"+("a"*32)
        self.assertEqual(self.client.get("/v1/warnings").json()[0]["subject"],"검증용회사")
        self.assertEqual(self.client.get("/v1/filings/KIND-KY/graph").json()["edges"][0]["quote"],"계약권 공개")
        self.assertEqual(self.client.get("/v1/filings/KIND-KY/detail").json()["documents"][0]["id"],self.document)
        self.assertEqual(self.client.post(url+"/feedback",json={"verdict":"partial","note":"  "}).status_code,422)
        self.assertEqual(self.client.post(url+"/feedback",json={"verdict":"partial","note":"거래일 추가 확인"}).status_code,200)
        one=self.client.post(url+"/recheck",headers={"Idempotency-Key":"example"}).json()
        two=self.client.post(url+"/recheck",headers={"Idempotency-Key":"example"}).json()
        self.assertEqual(one["run_id"],two["run_id"])
        args=json.loads(self.client.get("/v1/investigations/"+one["run_id"]).json()["args"])
        self.assertEqual(args,{"document":self.document,"receipt":self.receipt,"revision":"example"})
        self.assertIn("계약권 비교 가설",self.client.get("/v1/filings/KIND-KY/report").text)
        self.assertEqual(self.client.get("/v1/filings/unknown/graph").status_code,404)
        self.assertGreater(len(self.client.get("/v1/research/patterns").json()),100)
        self.assertIn("P001",self.client.get("/v1/research/patterns/P001/skill").text.upper())

    def test_fresh_filing_recheck_without_warning(self):
        dart="20200102000001"
        with database() as db:
            db.execute("DELETE FROM warning_event")
            db.execute("INSERT INTO filing VALUES(?,?,?,?,?,?,?,?)",(dart,"","900001","테스트","정정","2020-01-02","목록",1))
        self.assertEqual(self.client.post("/v1/filings/"+dart+"/recheck").status_code,409)
        with database() as db:
            did="dart/"+dart+"/version2"
            db.execute("INSERT INTO document VALUES(?,?,?,?,?,?,?,?)",(did,"정정","https://dart.fss.or.kr/","2020-01-02","공시 원문","","부분 판독",""))
        for receipt,expected_doc in [(self.receipt,self.document),(dart,did)]:
            url="/v1/filings/"+receipt+"/recheck"
            first=self.client.post(url,headers={"Idempotency-Key":"verify-input"})
            self.assertEqual(first.status_code,202)
            rid=first.json()["run_id"]
            self.assertEqual(self.client.post(url,headers={"Idempotency-Key":"verify-input"}).json()["run_id"],rid)
            self.assertNotEqual(self.client.post(url).json()["run_id"],rid)
            job=self.client.get("/v1/investigations/"+rid).json()
            self.assertEqual(job["kind"],"agents")
            self.assertEqual(json.loads(job["args"]),{"document":expected_doc,"receipt":receipt,"revision":"verify-input"})

    def add_signal(self):
        ident="b"*32
        with database() as db:
            details=json.loads(db.execute("SELECT detail FROM warning_event LIMIT 1").fetchone()[0])
            details.update(title="비교용 거래 경로",match={"case_id":"X-SAEROM","case_title":"새롬기술","pattern_id":"P112",
                           "matched_edges":[],"missing_edges":[]})
            db.execute("INSERT INTO pattern_signal VALUES(?,?,?,?)",(ident,"run",json.dumps(details),"2020-01-02"))
            graph=json.loads(db.execute("SELECT graph FROM agent_run LIMIT 1").fetchone()[0])
            graph["spc"]={"stage":"검토 완료","paths":[{"status":"경제적 지분 산출","formula":"60% × 40% = 24%",
                          "economic_pct":"24","nodes":["가","나","다"],"edges":[]}],"limitations":[],"documents":[]}
            db.execute("UPDATE agent_run SET graph=? WHERE id='run'",(json.dumps(graph),))
        return ident

    def test_signal_stream_and_dated_comparison(self):
        before=self.client.get("/v1/warnings/revision").json()
        ident=self.add_signal()
        self.assertNotEqual(before,self.client.get("/v1/warnings/revision").json())
        warnings=self.client.get("/v1/warnings?as_of=2020-01-02").json()
        self.assertEqual({w["status"] for w in warnings},{"검토 경고","패턴 유사"})
        self.assertEqual(self.client.get("/v1/warnings?as_of=2020-01-01").json(),[])
        path="/v1/warnings/"+ident+"/comparison"
        self.assertEqual(self.client.get(path+"?as_of=2020-01-01").status_code,404)
        pair=self.client.get(path).json()
        self.assertEqual(pair["case"]["id"],"X-SAEROM")
        self.assertEqual(pair["filing"]["receipt"],self.receipt)
        self.assertTrue(all(s["available"]<=pair["as_of"] for s in pair["case"]["sources"]))
        other=self.client.get(path+"?case_id=X-BLOCK").json()
        self.assertIsNone(other["case"])
        self.assertFalse(other["match"])

    def test_casebook_search_cutoff_and_offline_export(self):
        base="/v1/casebook"
        self.assertEqual(self.client.get(base+"/X-BLOCK?as_of=2023-12-20").status_code,404)
        record=self.client.get(base+"/X-BLOCK?as_of=2023-12-21").json()
        self.assertTrue(record["edges"])
        ids={n["id"] for n in record["nodes"]}
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in record["edges"]))
        found=self.client.get(base,params={"q":"블록딜","as_of":"2023-12-21"}).json()
        self.assertIn(record["id"],[r["id"] for r in found])
        self.assertEqual(self.client.get(base+"/view?as_of=invalid").status_code,422)
        page=self.client.get(base+"/export?as_of=2000-01-01")
        self.assertIn("attachment",page.headers["Content-Disposition"])
        self.assertIn('id="case-archive"',page.text)
        self.assertNotIn('<script src=',page.text)

    @unittest.skipUnless(os.getenv("DART_BROWSER_TEST")=="1","선택적 로컬 브라우저 실험")
    def test_browser(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            try:
                page=browser.new_page()
                errors=[]
                page.on("pageerror",lambda exc: errors.append(str(exc)))
                def route(route):
                    req=route.request
                    path=req.url.split("http://localhost",1)[1]
                    resp=self.client.request(req.method,path,content=req.post_data,headers={"content-type":"application/json"})
                    route.fulfill(status=resp.status_code,content_type=resp.headers.get("content-type","text/plain"),body=resp.content)
                page.route("http://localhost/**",route)
                page.goto("http://localhost/")
                page.get_by_role("button",name="검증용 경고").click()
                page.get_by_role("button",name="검증 공시와 이익 관계도 열기").click()
                page.get_by_role("img",name="공시 주체와 권리의 방향성 관계도",exact=False).wait_for()
                self.assertEqual(page.get_by_role("link",name="KIND 공시",exact=False).get_attribute("href"),"https://kind.krx.co.kr/")
                self.assertFalse(page.get_by_role("button",name="원문 수집·분석").count())
                page.get_by_role("button",name="이 원문으로 다시 검증").click()
                page.get_by_text("조사 작업",exact=True).wait_for()
                page.get_by_role("button",name="창 닫기").click()
                page.get_by_role("button",name="사례·스킬",exact=False).click()
                page.get_by_text("P001 ·",exact=False).first.wait_for()
                self.assertFalse(errors,errors)
            finally:
                browser.close()

    @unittest.skipUnless(os.getenv("DART_BROWSER_TEST")=="1","선택적 로컬 브라우저 실험")
    def test_browser_compare_and_standalone(self):
        from playwright.sync_api import sync_playwright
        self.add_signal()
        with sync_playwright() as pw, tempfile.TemporaryDirectory() as temp:
            browser=pw.chromium.launch()
            try:
                page=browser.new_page(viewport={"width":1100,"height":820})
                errors=[]
                page.on("pageerror",lambda err: errors.append(str(err)))
                def route(req):
                    path=req.request.url.split("http://localhost",1)[1]
                    response=self.client.get(path)
                    req.fulfill(status=response.status_code,content_type=response.headers.get("content-type","text/plain"),body=response.content)
                page.route("http://localhost/**",route)
                page.goto("http://localhost/")
                page.get_by_role("button",name="비교용 거래 경로").click()
                page.get_by_role("button",name="두 관계도 비교").click()
                page.locator(".cb-pair svg").first.wait_for()
                self.assertEqual(page.locator(".cb-pair svg").count(),2)
                page.get_by_role("button",name="판단 이력으로 돌아가기").click()
                page.get_by_role("button",name="검증 공시와 이익 관계도 열기").click()
                page.get_by_text("SPC 출자·통제 경로",exact=True).wait_for()
                page.get_by_text("가 → 나 → 다",exact=True).click()
                page.get_by_text("경제적 지분 · 60% × 40% = 24%",exact=True).wait_for()
                path=Path(temp)/"사건관계도.html"
                path.write_bytes(self.client.get("/v1/casebook/export").content)
                page.context.set_offline(True)
                page.goto(path.as_uri()+"#case=X-SAEROM")
                page.locator("#cb-detail .cb-figure svg").first.wait_for()
                page.locator("#cb-search").fill("X-BLOCK")
                page.locator('#cb-list [data-case="X-BLOCK"]').wait_for()
                page.locator("#cb-day").fill("2023-12-20")
                page.locator("#cb-day").dispatch_event("change")
                self.assertFalse(page.locator('#cb-list [data-case="X-BLOCK"]').count())
                page.get_by_role("button",name="전체 기간").click()
                page.locator("#cb-other").select_option("X-SAEROM")
                self.assertEqual(page.locator("#cb-detail .cb-pair svg").count(),2)
                page.set_viewport_size({"width":390,"height":820})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertFalse(errors,errors)
            finally:
                browser.close()
