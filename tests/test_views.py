import json
import os
import tempfile
import unittest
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
