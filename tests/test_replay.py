import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

import yaml

from service import replay, research


class ReplayTests(unittest.TestCase):
    def test_skill_export_links_only_registered_sources(self):
        patterns=research.catalogue("patterns")
        self.assertGreaterEqual(len(patterns),101)
        self.assertEqual(len(patterns),len({p["question"] for p in patterns}))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            replay.export_skills(root)
            for p in patterns:
                body=(root/p["id"].lower()/"SKILL.md").read_text(encoding="utf-8")
                meta=yaml.safe_load(body.split("---",2)[1])
                self.assertEqual(meta["name"],p["id"].lower())
                for item in ("interest","evidence","counter"):
                    self.assertIn(p[item],body)
                self.assertIn(replay.sources()[p["source"]]["url"],body)

    def test_masked_disclosures_and_calculations(self):
        observations={k:replay.run_case(k) for k in replay.FIXTURES}
        self.assertEqual(observations["BM6"]["fact_checks"]["old_principal"],"608.5")
        self.assertEqual(observations["KY"]["fact_checks"]["difference"],"-395860")
        self.assertEqual(observations["ELS"]["fact_checks"]["difference"],"-100")
        self.assertTrue(all(row["alerts"] is None for row in observations.values()))
        self.assertNotIn("무혐의",replay.FIXTURES["IL1"][2])
        with self.assertRaises(ValueError):
            replay.fact_checks("IL1",replay.FIXTURES["IL1"][2]+" 무혐의")

    def test_unresolved_outcome_and_mismatched_scenario(self):
        unrelated=[{"status":"검토 경고","details":{"scenario":"신주 발행 조건"}}]
        self.assertEqual(replay.score("ELS",unrelated)[0],"시나리오 불일치")
        self.assertEqual(replay.score("KY",unrelated)[0],"외부 정답 미부여")
        self.assertEqual(replay.score("IL1",unrelated)[0],"경고 발생·오탐 후보")
        supported=[{"status":"검토 경고","details":{"scenario":"종가 하락과 조기상환 무산"}}]
        self.assertEqual(replay.score("ELS",supported)[0],"후속 판단과 시나리오 부합")

    def test_separate_holdout_has_only_prepublication_evidence(self):
        from service.store import database
        with replay.isolated():
            source,filing,_,body=replay.setup_case("OPT")
            self.assertEqual(source["available"],"2018-05-16")
            with database() as db:
                prior,patterns=research.context(db,filing,body,source["available"],exclude_group=source["group"])
                self.assertIsNone(db.execute("SELECT 1 FROM document WHERE id='case/OPT'").fetchone())
            self.assertTrue(all(x["published"]<source["available"] for x in prior))
            self.assertTrue(all(x["source"]!="OPT" for x in patterns))
            self.assertNotIn("2017나",body)
            with self.assertRaisesRegex(ValueError,"식별자"):
                replay.fact_checks("OPT",body+" 시세조종")
        sample=lambda text:[{"status":"검토 경고","details":{"scenario":text}}]
        self.assertEqual(replay.score("OPT",sample("현물 매도와 지수 하락, 파생 수익"))[0],"후속 판단과 시나리오 부합")
        self.assertEqual(replay.score("OPT",sample("현물 매도로 주주 손실"))[0],"시나리오 불일치")
        self.assertEqual(replay.score("OPT",[])[0],"비탐지")
        self.assertNotIn("SDIV",[r["id"] for r in replay.cohort_sources(["KY"])])

    def test_different_inputs_cannot_be_compared(self):
        base={"mode":"live","model":"m","backend":"codex","selection":["KY"],"fixtures":"abc",
              "results":[{"case":"KY","evaluation":"외부 정답 미부여","alerts":1}]}
        self.assertEqual(replay.compare(base,base)[0]["before_alerts"],1)
        with self.assertRaises(ValueError):
            replay.compare(base,{**base,"fixtures":"other"})
        with self.assertRaises(ValueError):
            replay.compare(base,{**base,"mode":"audit"})

    def test_real_court_inputs_pass_through_warning_storage(self):
        from service import agents
        def recorded(prompt,schema,check,*,backend,effort):
            role=prompt.splitlines()[0].split("=")[1]
            self.assertEqual(effort,"low" if role in ("graph","ownership","contract","cash","spc") else "medium")
            payload=json.loads(prompt.splitlines()[-1])
            if role=="graph":
                return {"edges":[]}
            if role in ("ownership","contract","cash"):
                return {"observations":[]}
            if role=="alternative":
                return {"scenarios":[]}
            sample=payload["current"][0]
            cite={"quote":sample["body"],"evidence_id":sample["id"]}
            if role=="downside":
                return {"scenarios":[dict(title="ELS 종가와 조기상환",beneficiary="발행회사 가",instrument="ELS",
                    scenario="종가 하락으로 조기상환 무산",impact="투자자 상환 지연",alternative="델타헤지",
                    pattern_id="신규",**cite)]}
            return dict(verdict="supported",reason="원문 대조 경로 실험",alternative="델타헤지 가능성 검토",
                        conditions=[dict(label=k,state="충족",finding=k,**cite) for k in agents.CONDITIONS],**cite)
        with patch.object(replay.model,"call",side_effect=recorded):
            result=replay.run_case("ELS",live=True)
        self.assertEqual(result["alerts"],1)
        self.assertEqual(result["evaluation"],"후속 판단과 시나리오 부합")

    def test_regression_gate_requires_both_directions(self):
        positive={"case":"ELS","before":"후속 판단과 시나리오 부합","after":"후속 판단과 시나리오 부합",
                  "before_alerts":1,"after_alerts":1}
        negative={"case":"IL1","before":"경고 없음·후속 처분 부합","after":"경고 없음·후속 처분 부합",
                  "before_alerts":0,"after_alerts":0}
        self.assertEqual(replay.comparison_gate([positive]),"판정 자료 부족")
        self.assertEqual(replay.comparison_gate([positive,negative]),"재생 표본 회귀 없음")
        self.assertEqual(replay.comparison_gate([positive,{**negative,"after":"경고 발생·오탐 후보"}]),"회귀 발견")

    def test_failed_model_run_is_not_scored_as_no_alert(self):
        with patch.object(replay.model,"call",side_effect=TimeoutError("model deadline")):
            result=replay.run_case("ELS",live=True)
        self.assertEqual(result["evaluation"],"실행 미완료")
        self.assertIsNone(result["alerts"])
        self.assertIn("last_stage",result)
        self.assertGreater(result["seconds"],0)
        self.assertEqual(result["timeout_retries"],0)

    def test_model_deadline_resumes_completed_steps_once(self):
        from collections import Counter
        calls=Counter()
        def answer(prompt,schema,check,**kwargs):
            role=prompt.splitlines()[0].split("=")[1]
            calls[role]+=1
            if role=="cash" and calls[role]==1:
                raise replay.model.ModelTimeout("응답 기한")
            if role=="graph":
                return {"edges":[]}
            if role in ("cash","ownership","contract"):
                return {"observations":[]}
            return {"scenarios":[]}
        with patch.object(replay.model,"call",side_effect=answer):
            result=replay.run_case("OPT",live=True)
        self.assertEqual(calls["cash"],2)
        self.assertEqual(calls["graph"],1)
        self.assertEqual(calls["ownership"],1)
        self.assertEqual(result["timeout_retries"],1)
        self.assertEqual(result["evaluation"],"비탐지")
        for error,count in ((replay.model.ModelTimeout("응답 기한"),2),
                            (replay.model.AccessNeeded("로그인 필요"),1)):
            with self.subTest(error=type(error).__name__),patch.object(replay.model,"call",side_effect=error) as call:
                result=replay.run_case("OPT",live=True)
                self.assertEqual(call.call_count,count)
                self.assertEqual(result["timeout_retries"],count-1)
                self.assertEqual(result["last_stage"],"공시 판독")
                self.assertIsNone(result["alerts"])
