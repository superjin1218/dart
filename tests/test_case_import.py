import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from service import case_import as ci


class CaseImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data={k:json.loads((ci.ATLAS/(k+".json")).read_text(encoding="utf8"))
                  for k in ("cases","edges","sources")}
        cls.cards={c["id"]:c for c in cls.data["cases"]}

    def test_packaged_coverage_and_aliases(self):
        ci.validate(self.data)
        base=[c for c in self.cards.values() if c["origin"]=="DOC-175"]
        self.assertEqual(len(base),175)
        self.assertEqual(len({r for c in base for r in c["source_ids"] if r.startswith("SRC-")}),223)
        self.assertEqual(sum(sum(r.startswith("SRC-") for r in c["source_ids"])==1 for c in base),114)
        self.assertEqual(sum(c["origin"]=="DOC-CATALOG" for c in self.cards.values()),32)
        self.assertEqual(len(self.cards),239)
        self.assertEqual(self.cards["CAT-BM6"]["canonical_id"],"S005")
        self.assertEqual(self.cards["G5-06"]["canonical_id"],"C082")
        self.assertNotEqual(self.cards["G5-03"]["canonical_id"],self.cards["G5-06"]["canonical_id"])
        self.assertNotEqual(self.cards["A009"]["canonical_id"],self.cards["A010"]["canonical_id"])

    def test_each_explicit_arrow_has_one_dated_edge_without_crossing_independent_paths(self):
        edges=[e for e in self.data["edges"] if e["predicate"]=="카드에 기재된 다음 단계"]
        actual=Counter((e["case_id"],e["source"],e["target"]) for e in edges)
        expected=Counter()
        for c in self.cards.values():
            if c["origin"]=="DOC-175":
                for branch in c["flow"].split(";"):
                    steps=[s.strip() for s in branch.split("→") if s.strip()]
                    expected.update((c["id"],a,b) for a,b in zip(steps,steps[1:]))
        self.assertEqual(actual,expected)
        for e in edges:
            self.assertEqual(e["available"],ci.COMPILED)
            self.assertEqual(e["source_ids"],["DOC-175"])
            self.assertEqual(e["basis"],"편집 카드")
            self.assertTrue(e["background_ids"])
        self.assertTrue(all(e["target"]!="미기재" for e in self.data["edges"]))

    def test_stages_and_citations_remain_scoped(self):
        clauses=self.cards["X-CELLTRION"]["clauses"]
        self.assertEqual(sorted({q["available"] for q in clauses}),["2013-10-08","2014-05-15","2014-07-11"])
        local=[e for e in self.data["edges"] if e["case_id"]=="S002"]
        news=[e for e in local if e["basis"]=="취재 보도 대조"]
        self.assertTrue(any(e["source"]=="김동호" and e["target"]=="코리아컨소시엄" for e in news))
        self.assertTrue(all(e["available"]=="2017-07-31" and e["source_ids"][0].startswith("SRC-") for e in news))
        self.assertTrue(all(e["available"]==ci.COMPILED for e in local if e["basis"]=="편집 카드"))
        anon={e["source"] for e in self.data["edges"] if e["case_id"]=="X-BLOCK"}
        self.assertIn("글로벌 헤지펀드 A사",anon)

    def test_only_frozen_catalog_is_reimported(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"cases.tsv"
            path.write_text("id\tgroup\tavailable\tkind\tactors\ttitle\turl\tobservation\n"
                            "AT-001\t그룹\t2020-01-01\t공시\t가\t공시\thttps://example.org\t설명\n",
                            encoding="utf8")
            self.assertEqual(list(ci.import_catalog(path,{})),[])

    @unittest.skipUnless((ci.ROOT/ci.REPORT).is_file() and (ci.ROOT/ci.FIVE).is_file(),"원본 조사 MD가 있는 작업공간에서 대조")
    def test_rebuild_reproduces_packaged_data(self):
        self.assertEqual(ci.build(),self.data)
