import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date,timedelta
from decimal import Decimal
from unittest.mock import patch

import fastjsonschema
from fastapi.testclient import TestClient

from service import collector, jobs, model, query
from service.app import app
from service.checks import local_ids
from service.store import BITMAX, ROOT, database, home, now, resource
HAS_ARCHIVE=(ROOT/"관계도/graph_data.json").is_file()


class ResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.env=patch.dict(os.environ,{"KOSDAQ_DATA":cls.tmp.name,"OPENDART_API_KEY":"","DART_API_KEY":"","OPEN_DART_API_KEY":""})
        cls.env.start()
        cls.worker=patch.object(jobs,"start")
        cls.worker.start()
        cls.client=TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        cls.worker.stop()
        cls.env.stop()
        cls.tmp.cleanup()

    @unittest.skipUnless(HAS_ARCHIVE,"optional historical archive")
    def test_baseline_and_identity(self):
        status=self.client.get("/v1/status").json()
        self.assertEqual((status["legacy_entities"],status["legacy_edges"]),(415,1453))
        self.assertEqual(self.client.get("/v1/coverage").json()["dangling"],0)
        oceans=self.client.get("/v1/entities",params={"q":"오션인더블유"}).json()
        self.assertTrue({"C:052300","C:오션인더블유(비상장)"}.issubset({o["id"] for o in oceans}))
        self.assertTrue(any(x["id"]==BITMAX for x in self.client.get("/v1/entities",params={"q":"맥스트"}).json()))
        with database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM input WHERE state='동일 사본'").fetchone()[0],52)
            self.assertEqual(db.execute("SELECT count(*) FROM seed").fetchone()[0],20)
        self.assertGreater(self.client.get("/v1/entities/C:016670/history").json()["total"],0)

    def test_cb_and_cutoffs(self):
        data=self.client.get("/v1/scenario").json()
        self.assertEqual(sum(Decimal(x["value"]) for x in data["legs"]),Decimal("61650000000"))
        self.assertEqual(Decimal(data["redemption"]["value"]),800000000)
        self.assertEqual(Decimal(data["net"]),0)
        self.assertAlmostEqual(float(data["multiple"]),2.7927820867)
        self.assertEqual(self.client.get("/v1/scenario?price=0").status_code,422)
        for l in data["legs"]+[data["redemption"]]:
            self.assertTrue(self.client.get("/v1/findings/"+l["span"]+"/evidence").json()["location"].startswith("https://kind.krx.co.kr/"))
        path="/v1/entities/C:377030/network"
        before=self.client.get(path,params={"public_cutoff":"2026-04-27","snapshot_mode":"public"}).json()
        self.assertFalse(any("6회" in e["label"] for e in before["edges"]))
        self.assertNotIn("summary",before["nodes"][0])
        after=self.client.get(path,params={"public_cutoff":"2026-04-28","snapshot_mode":"public"}).json()
        self.assertEqual(len(after["edges"])-len(before["edges"]),2)
        self.assertEqual(len(self.client.get("/v1/instruments/C:377030:CB6/ledger?public_cutoff=2026-04-28&snapshot_mode=public").json()["events"]),1)

    def test_scope_and_grounded_search(self):
        response=self.client.post("/v1/questions",json={"question":"비트맥스 6회 CB 대용납입","subject":BITMAX,"use_model":False,"public_cutoff":"2026-05-01"}).json()
        self.assertTrue(response["sources"])
        self.assertIn("KIND-CB6-0428@CB2",[r["id"] for r in response["sources"]])
        self.assertTrue(all(r["published"]<="2026-05-01" for r in response["sources"]))
        r=self.client.get("/v1/findings/bitmax-cash/evidence").json()
        self.assertTrue(r["support"] and r["counterevidence"])
        self.assertEqual(self.client.post("/v1/investigations",json={"stock_code":"016670"},headers={"Origin":"https://external.invalid"}).status_code,403)

    def test_queue_repeat_cancel_resume(self):
        body={"stock_code":"016670","public_cutoff":"2026-12-03"}
        req=lambda x:self.client.post("/v1/investigations",json=x,headers={"Idempotency-Key":"test/issuer"})
        first=req(body)
        self.assertEqual(first.status_code,202)
        rid=first.json()["run_id"]
        self.assertEqual(req(body).json()["run_id"],rid)
        self.assertEqual(req({**body,"stock_code":"377030"}).status_code,409)
        self.client.post("/v1/investigations/"+rid+"/cancel")
        self.assertEqual(self.client.get("/v1/investigations/"+rid).json()["state"],"cancelled")
        self.assertIn("cancelled",self.client.get("/v1/investigations/"+rid+"/events").text)
        self.client.post("/v1/investigations/"+rid+"/retry")
        self.assertEqual(self.client.get("/v1/investigations/"+rid).json()["state"],"queued")

    @unittest.skipUnless(HAS_ARCHIVE,"optional historical archive")
    def test_source_comparison_and_draft_visibility(self):
        ds=self.client.get("/v1/comparable").json()
        self.assertTrue(any(r["id"]=="KIND-CB6-0428" for r in ds))
        diff=self.client.get("/v1/comparison",params={"before":"KIND-CB6-0428","after":"checked/H13"}).json()
        self.assertGreater(diff["total"],0)
        for row in diff["rows"]:
            self.assertTrue(row["before"] or row["after"])
        with database() as db:
            core=query.network(db,BITMAX,"2026-12-03","reconstructed")
            draft=query.network(db,BITMAX,"2026-12-03","reconstructed",include_drafts=True)
        self.assertGreater(len(draft["edges"]),len(core["edges"]))
        self.assertFalse(any(e["id"].startswith("draft/") for e in core["edges"]))

    def test_answer_support_and_number_check(self):
        records=[{"id":"one","body":"구 CB 현금 상환은 8억 원 계획"}]
        value={"statements":[{"answer":"현금 상환 계획은 8억 원입니다.","quote":records[0]["body"],"evidence_id":"one"}]}
        with patch.object(model,"call",return_value=value):
            self.assertEqual(model.answer("얼마?",records,lambda:None),value)
            value["statements"][0]["answer"]="현금 상환은 80억 원입니다."
            with self.assertRaises(ValueError):
                model.answer("얼마?",records,lambda:None)

    def test_generic_filing_and_attachments(self):
        r="20261102000123"
        listing=dict(rcept_no=r,rcept_dt="20261102",corp_code="00999999",stock_code="999999",corp_name="검증사례법인",report_nm="제3회 전환사채 발행결정")
        with patch.object(collector,"request",return_value={"total_page":1,"total_count":1,"list":[listing]}):
            for _ in range(2):
                self.assertEqual(collector.enumerate_dates(date(2026,11,2),date(2026,11,2),None,lambda:None),1)
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,"w") as z:
            z.writestr("document.xml","<DOCUMENT><TITLE>제3회 전환사채</TITLE><P>발행계획</P><TABLE><TR><TD>권면총액</TD><TD>300,000,000원</TD></TR></TABLE><FOOTNOTE>별도 각주</FOOTNOTE></DOCUMENT>")
            z.writestr("scan.bin",b"unsupported attachment")
        key=collector.ingest(r,raw.getvalue(),lambda:None)
        collector.ingest(r,raw.getvalue(),lambda:None)
        with database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM filing WHERE receipt=?",(r,)).fetchone()[0],1)
            self.assertEqual(db.execute("SELECT state FROM document WHERE id=?",(key,)).fetchone()[0],"부분 판독")
            self.assertTrue(db.execute("SELECT 1 FROM span WHERE doc=? AND body LIKE '%별도 각주%'",(key,)).fetchone())
            self.assertTrue(db.execute("SELECT 1 FROM input WHERE file=? AND section='source_span' AND detail LIKE '%300,000,000원%'",(key,)).fetchone())
        ledger=self.client.get("/v1/instruments/C:999999:CB3/ledger").json()
        self.assertEqual(len(ledger["events"]),1)
        self.assertEqual(len(list((home()/"originals").glob("*.zip"))),1)

    def test_market_resume_and_pagination(self):
        observed=[]
        def pages(endpoint,**params):
            observed.append((params["bgn_de"],params["corp_cls"]))
            self.assertIn(params["corp_cls"],("K","Y"))
            self.assertEqual(params["last_reprt_at"],"N")
            return {"status":"013","list":[]}
        with patch.object(collector,"request",side_effect=pages):
            collector.market(lambda:None,lambda msg:None)
            today=date.fromisoformat(now()[:10])
            self.assertEqual({(date.fromisoformat(d),m) for d,m in observed},{(today,"Y"),(today,"K")})
            with database() as db:
                self.assertTrue(db.execute("SELECT 1 FROM run WHERE kind='recover'").fetchone())
            observed.clear()
            collector.market(lambda:None,lambda msg:None)
            self.assertEqual(len(observed),2)
        with patch.object(collector,"request",return_value={"total_page":1,"total_count":2,"list":[]}):
            with self.assertRaises(collector.SourceError):
                collector.enumerate_dates(today,today,None,lambda:None)

    def test_schema_and_evidence_validation(self):
        schema=json.loads(resource("Extraction_Output.schema.json"))
        sample=json.loads(resource("Extraction_Example_Fictional.json"))
        validate=fastjsonschema.compile(schema)
        validate(sample);local_ids(sample)
        with self.assertRaises(fastjsonschema.JsonSchemaException):
            validate({**sample,"verified":True})
        with self.assertRaises(ValueError):
            model.validate_refs({"evidence_span_ids":["elsewhere"]},{"one"})
        with self.assertRaises(ValueError):
            model.validate_refs({"unit_multiplier":"100","missingness":"present","value_in_original_unit":"2","amount_in_currency_units":"999"},set())
        with self.assertRaises(collector.AccessNeeded):
            collector.request("list.json")


if __name__=="__main__":
    unittest.main()

