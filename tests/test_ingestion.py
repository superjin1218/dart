import io
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from service import capture, collector, model, prices, research
from service.store import database, initialize, rows, setval


class IngestionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,{"KOSDAQ_DATA":temp.name})
        env.start()
        self.addCleanup(env.stop)
        initialize()

    def test_new_case_reaches_preexisting_index_once(self):
        case={**research.catalogue("cases")[0],"id":"EXTRA","observation":"새 원문 확인"}
        with patch.object(research,"catalogue",return_value=[case]),database() as db:
            research.seed_public(db)
            research.seed_public(db)
            self.assertEqual(db.execute("SELECT count(*) FROM span WHERE doc='case/EXTRA'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT body FROM span WHERE id='case/EXTRA@note'").fetchone()[0],"새 원문 확인")

    def test_api_provider_selects_explicit_backend(self):
        schema={"type":"object","required":["items"],"properties":{"items":{"type":"array"}}}
        response=Mock(status_code=200)
        response.json.return_value={"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":'{"items":[]}'}]}]}
        with patch.dict(os.environ,{"OPENAI_API_KEY":"fixture"}),patch.object(model.requests,"post",return_value=response) as post:
            with database() as db:
                setval(db,"model_provider","api")
            self.assertEqual(model.call("공시",schema,lambda:None),{"items":[]})
            payload=post.call_args.kwargs["json"]
            self.assertFalse(payload["store"])
            self.assertNotIn("fixture",json.dumps(payload))
            response.status_code=429
            with self.assertRaises(collector.AccessNeeded):
                model.call("공시",schema,lambda:None)
            self.assertEqual(model.provider(),"api")

    def test_price_as_of_and_rollback(self):
        header="stock,name,day,available,close,volume,benchmark,benchmark_close,basis,source\n"
        row="001570,금양,2024-09-24,2024-09-25,5000,10,KOSPI,2000,비수정,https://data.krx.co.kr/test\n"
        with self.assertRaises(ValueError),database() as db:
            prices.import_prices(db,io.StringIO(header+row+row.replace("5000","-3")))
        with database() as db:
            self.assertFalse(db.execute("SELECT 1 FROM document WHERE id LIKE 'price/%'").fetchone())
            prices.import_prices(db,io.StringIO(header+row))
            filing={"name":"금양","stock":"001570","title":"증자"}
            for day,expected in [("2024-09-25",False),("2024-09-26",True)]:
                refs,_=research.context(db,filing,"금양",day)
                self.assertEqual(any(r["id"].startswith("price/") for r in refs),expected)

    def test_kind_capture_and_repeated_listings(self):
        blob="<html><title>한국거래소 공시</title><p>금양 광산사업 정정</p></html>".encode()
        response=Mock(status_code=200)
        response.iter_content.return_value=[blob]
        from contextlib import nullcontext
        with patch.object(collector.requests,"get",side_effect=lambda *a,**k:nullcontext(response)):
            first=capture.capture("KY")
            self.assertEqual(first,capture.capture("KY"))
        receipt,document=first
        with database() as db:
            kinds=rows(db,"SELECT kind FROM run WHERE json_extract(args,'$.document')=?",(document,))
            self.assertEqual(sorted(r["kind"] for r in kinds),["agents","assess"])
            self.assertEqual(receipt,"KIND-KY")
            self.assertTrue(db.execute("SELECT 1 FROM span WHERE doc=?",(document,)).fetchone())
