import io
import unittest
import zipfile
from unittest.mock import patch

from service import agents, atlas, replay, spc_sources, tracing


class AtlasTests(unittest.TestCase):
    def test_cards_have_graphs_and_reviewed_paths_reconcile(self):
        records=atlas.summaries()
        originals={c for row in records for c in row["card_ids"] if len(c)==4 and c[1:].isdigit()}
        self.assertEqual(len(originals),175)
        self.assertTrue(all(row["coverage"]["edges"]>0 for row in records))
        self.assertEqual(len(records),len({r["id"] for r in records}))
        for m in atlas.motifs():
            known={e["id"]:e for e in atlas.detail(m["case_id"])["edges"]}
            self.assertIn(m["id"],{p["id"] for p in replay.research.catalogue("patterns")})
            roles=set()
            for step in m["steps"]:
                edge=known[step["evidence_id"]]
                pair={step["role_from"],step["role_to"]}
                self.assertTrue(not roles or roles & pair)
                self.assertEqual(step["relation"],edge["relation"])
                self.assertIn(edge["relation"],tracing.RELATIONS)
                roles|=pair

    def test_dated_provenance_and_groups(self):
        self.assertIsNone(atlas.detail("X-BLOCK","2023-12-20"))
        self.assertIsNone(atlas.detail("C055","2022-06-29"))
        old=atlas.detail("C055","2022-06-30")
        self.assertTrue(old["coverage"]["reviewed_edges"])
        self.assertNotIn("DOC-175",[s["id"] for s in old["sources"]])
        self.assertTrue(all(e["published"]<="2022-06-30" for e in old["edges"]))
        self.assertEqual(atlas.detail("C001")["available"],"2026-12-04")
        self.assertIsNone(atlas.detail("C001","2010-04-16"))
        spc=[e for e in atlas.detail("S005","2026-04-28")["edges"] if e.get("pct")]
        self.assertEqual([(e["source"],e["target"],e["pct"]) for e in spc],
                         [("사람/원성준","조합/버덴트아우룸2호 투자조합","35.85")])
        for group,own in [("코스피200 만기일","CAT-OPT"),("ELS 상환평가","CAT-ELS")]:
            exclude=atlas.case_ids_for_group(group)
            self.assertIn(own,exclude)
            self.assertNotIn(own,[r["case_id"] for r in atlas.motifs("2026-12-04",exclude)])
        self.assertFalse(atlas.comparables("CB 인수대금 광산 매출","1998-01-01"))
        self.assertFalse(agents._excluded_cases({"name":"비트맥스"}))
        self.assertIn("S005",agents._excluded_cases({"name":"익명","exclude_group":"비트맥스"}))

    def test_dart_hydration_only_uses_identified_prior_documents(self):
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,"w") as archive:
            archive.writestr("report.xml","<p>출자자 가의 보통주 지분율 60%</p>".encode())
        node=dict(subject_id="DART:12345678",subject_name="가 SPC",subject_basis="id_in_filing")
        filing={"day":"2024-04-02"}
        sample=dict(corp_code="12345678",report_nm="사업보고서",rcept_no="20240401000001",rcept_dt="20240401")
        listing={"list":[sample,dict(sample,rcept_dt="20240402"),dict(sample,corp_code="87654321")]}
        with replay.isolated(), patch.object(spc_sources.collector,"dart_key",return_value="enabled"), \
                patch.object(spc_sources.collector,"request",side_effect=[listing,raw.getvalue(),listing]) as get:
            self.assertFalse(spc_sources.collect(filing,[{"label":"가 SPC"}],lambda:None))
            records=spc_sources.collect(filing,[node],lambda:None)
            self.assertEqual(len(records),1)
            self.assertEqual(records[0]["subject_id"],node["subject_id"])
            self.assertEqual(records[0]["published"],"2024-04-01")
            self.assertIn("60%",records[0]["body"])
            self.assertEqual(records,spc_sources.collect(filing,[node],lambda:None))
            self.assertEqual(get.call_count,3)
