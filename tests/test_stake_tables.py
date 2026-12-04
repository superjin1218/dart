import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from service import agents, collector, stake_tables, tracing
from service.store import SCHEMA, database, digest, doc, span


# KIND 20260428001376, table 9. Only headers and cells needed to test their coordinates.
TABLE = """<table><thead><tr><th rowspan="2">명 칭</th><th rowspan="2">출자자수<br>(명)</th>
<th colspan="2">대표이사<br>(대표조합원)</th><th colspan="2">업무집행자<br>(업무집행조합원)</th>
<th colspan="2">최대주주<br>(최대출자자)</th></tr><tr><th>성명</th><th>지분(%)</th><th>성명</th>
<th>지분(%)</th><th>성명</th><th>지분(%)</th></tr></thead><tbody>
<tr><td rowspan="2">버덴트아우룸2호 투자조합</td><td rowspan="2">8</td><td>김경진</td><td>-</td>
<td>김경진</td><td>-</td><td>원성준</td><td>35.85</td></tr>
<tr><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td></tr></tbody></table>"""


def extract(html):
    return [dict(id=anchor,anchor=anchor,body=body,current=True,type="공시 원문",location="kind",
                 published="2026-04-28") for anchor,body in collector.blocks(html.encode(),"source.htm")
            if anchor.startswith(stake_tables.PREFIX)]


class StakeTableTests(unittest.TestCase):
    def test_kind_multirow_headers_bind_names_and_equity(self):
        refs=extract(TABLE)
        filing=dict(name="비트맥스",day="2026-04-28")
        lookup={r["id"]:r for r in refs}
        draft=[e for r in refs for e in tracing.disclosed_table_edges(r)]
        verified=tracing.verified_spc_edges(draft,lookup,filing,agents._cite)
        self.assertEqual([(e["source"],e["relation"],e["pct"]) for e in verified],
                         [("김경진","represents",""),("김경진","manages",""),("원성준","owns","35.85")])
        self.assertTrue(all(e["target"]=="버덴트아우룸2호 투자조합" and e["as_of"]=="" for e in verified))
        self.assertTrue(all(p["economic_pct"] is None for p in tracing.paths(verified)["paths"]))
        owner=next(e for e in draft if e["relation"]=="owns")
        for invalid in ({"source":"김경진"},{"target":"비트맥스"},{"pct":"8"},{"rate_kind":"의결권"},{"rate_kind":"경제적 지분"}):
            with self.assertRaises(ValueError):
                tracing.verified_spc_edges([{**owner,**invalid}],lookup,filing,agents._cite)
        self.assertFalse(extract(TABLE.replace("지분(%)","사채권 보유비율(%)")))
        self.assertFalse(extract(TABLE.replace('colspan="2"','colspan="500000"')))
        # Same rowspanned vehicle on the second data row; a separate person gets a separate percentage.
        amended=TABLE.replace("<td>-</td><td>-</td></tr></tbody>","<td>출자자 나</td><td>12.5</td></tr></tbody>")
        another=extract(amended)[-1]
        self.assertEqual(stake_tables.read_excerpt(another),("owns","출자자 나","버덴트아우룸2호 투자조합","12.5"))

    def test_legacy_spans_require_the_same_archived_bytes(self):
        raw=TABLE.encode()
        sha=digest(raw)
        document=dict(id="kind/H/"+sha[:12],hash=sha)
        old=[dict(id=document["id"]+"@99",anchor="표 행 99",body="대표조합원 | 최대출자자")]
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{"KOSDAQ_DATA":temp}),database() as db:
            db.executescript(SCHEMA)
            doc(db,document["id"],"공시","kind","2026-04-28","공시 원문",sha,"본문 판독")
            span(db,old[0]["id"],document["id"],old[0]["anchor"],old[0]["body"])
            restore=lambda parts: collector.restore_stake_spans(db,document,parts,lambda:None)
            self.assertEqual(restore(old),[])
            archive=Path(temp)/"originals"/(sha+".htm")
            archive.parent.mkdir(exist_ok=True)
            archive.write_bytes(raw+b" ")
            self.assertEqual(restore(old),[])
            archive.write_bytes(raw)
            added=restore(old)
            self.assertEqual(len(added),3)
            self.assertEqual(restore(old+added),[])
            self.assertEqual(db.execute("SELECT count(*) FROM span WHERE doc=?",(document["id"],)).fetchone()[0],4)
