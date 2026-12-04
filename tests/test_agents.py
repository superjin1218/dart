import json
import os
import tempfile
import threading
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from service import agents
from service.collector import SourceError
from service.store import SCHEMA, database, doc, span


class AgentResearchTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env=patch.dict(os.environ,{"KOSDAQ_DATA":folder.name})
        env.start()
        self.addCleanup(env.stop)
        self.receipt="20240102000001"
        self.original="예시법인에서 실험조합이 저가 전환권을 인수했다. 거래는 실험 입력이다."
        self.count=Counter()
        self.lock=threading.Lock()
        self.corrected=False
        self.invalid=False
        self.weak=False
        with database() as db:
            db.executescript(SCHEMA)
            agents.install(db)
        self.add(self.receipt,"2024-01-02","제2회 CB",self.original)

    def add(self,receipt,day,title,body):
        with database() as db:
            db.execute("INSERT INTO filing VALUES(?,?,?,?,?,?,?,?)",(receipt,"00000001","000001","예시법인",title,day,"본문 판독",1))
            doc(db,"doc/"+receipt,title,"https://example.org/"+receipt,day,"공시 원문","hash","본문 판독")
            span(db,"doc/"+receipt+"@0","doc/"+receipt,"공시 항목",body)

    def invoke(self,prompt,schema,check):
        role=prompt.splitlines()[0].split("=")[1]
        with self.lock:
            self.count[role]+=1
        packet=json.loads(prompt.splitlines()[-1])
        r=(packet.get("sources") or packet["current"])[0]
        cite={"quote":r["body"],"evidence_id":r["id"]}
        if role=="graph":
            return {"edges":[dict(source="예시법인",source_type="회사",target="실험조합",target_type="조합",predicate="공시 기재",**cite)]}
        if role in ("ownership","contract","cash"):
            return {"observations":[]}
        if role in ("downside","alternative"):
            if self.corrected or role=="alternative":
                return {"scenarios":[]}
            return {"scenarios":[dict(title="전환권 취득",beneficiary="실험조합",instrument="전환권",
                scenario="계약상 저가 전환이 가능한지 확인",impact="잠재 희석",
                alternative="정상 차환을 대조",pattern_id="신규",**cite)]}
        if self.invalid:
            return {"verdict":"supported","reason":"검증","alternative":"대안 확인",
                    "conditions":[],"evidence_id":r["id"],"quote":"자료에 없는 글"}
        conds=[dict(label=label,state="충족",finding="실험 조건",**cite) for label in agents.CONDITIONS]
        if self.corrected:
            conds[0]["state"]="반박"
        if self.weak:
            conds[-1].update(state="불명",evidence_id="",quote="")
        return dict(verdict="refuted" if self.corrected else "supported",reason="실험용 판정",alternative="대안 확인",
                    conditions=conds,**cite)

    def run_one(self,receipt=None,call=None,revision=""):
        receipt=receipt or self.receipt
        return agents.run("doc/"+receipt,receipt,lambda:None,lambda line:None,backend="codex",
                          call=call or self.invoke,revision=revision)

    def test_stream_parallel_graph_and_warning_before_other_branch(self):
        roles=set()
        mutex=threading.Lock()
        all_seen=threading.Event()
        release=threading.Event()
        published=threading.Event()
        def controlled(prompt,schema,check):
            role=prompt.splitlines()[0][5:]
            if role in ("ownership","contract","cash"):
                with database() as db:
                    self.assertTrue(agents.graph(db,self.receipt)["edges"])
                with mutex:
                    roles.add(role)
                    if len(roles)==3:
                        all_seen.set()
                self.assertTrue(all_seen.wait(30))
            if role=="alternative":
                self.assertTrue(release.wait(30))
            if role=="verify":
                published.set()
            return self.invoke(prompt,schema,check)
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending=executor.submit(self.run_one,call=controlled)
            try:
                self.assertTrue(published.wait(25))
                for _ in range(100):
                    with database() as db:
                        if agents.warnings(db):
                            break
                    threading.Event().wait(.02)
                else:
                    self.fail("parallel branch blocked the first warning")
                self.assertFalse(pending.done())
            finally:
                release.set()
            result=pending.result(10)
        self.assertEqual(result["graph"]["stage"],"완료")
        self.assertEqual(len(result["warnings"]),1)
        counts=self.count.copy()
        self.run_one()
        self.assertEqual(self.count,counts)

    def test_correction_feedback_and_no_match(self):
        original=self.run_one()["warnings"][0]
        with database() as db:
            self.assertEqual(agents.feedback(db,original["id"],"partial","정정 전 점검")["verdict"],"partial")
        corrected="20240103000002"
        self.add(corrected,"2024-01-03","[정정] 제2회 CB",self.receipt+" 공시 정정. 예시법인은 실험조합의 전환권 취득이 취소됐다고 보고했다.")
        self.corrected=True
        result=self.run_one(corrected)
        self.assertEqual(len(result["warnings"]),1)
        self.assertEqual(result["warnings"][0]["id"],original["id"])
        self.assertEqual([e["status"] for e in result["warnings"][0]["history"]],["검토 경고","반증됨"])
        self.assertEqual(result["warnings"][0]["feedback"][0]["note"],"정정 전 점검")
        unrelated="20240104000003"
        self.add(unrelated,"2024-01-04","정기 실적보고","예시법인은 실험조합 거래를 보유한다.")
        self.assertFalse(self.run_one(unrelated)["warnings"])

    def test_mixed_graph_edges_publish_valid_subset_with_exclusions(self):
        def mixed(prompt,schema,check):
            answer=self.invoke(prompt,schema,check)
            if prompt.startswith("ROLE=graph"):
                edge=answer["edges"][0]
                answer["edges"].extend([{**edge,"target":"본문밖관계자"},{**edge,"quote":"원문 밖 인용"}])
            elif prompt.startswith("ROLE=ownership"):
                packet=json.loads(prompt.splitlines()[-1])
                self.assertEqual(packet["graph_rejected_edges"],2)
                self.assertEqual(len(packet["edges"]),1)
            return answer
        g=self.run_one(call=mixed)["graph"]
        self.assertEqual(self.count["graph"],1)
        self.assertEqual(g["rejected_edges_count"],2)
        self.assertEqual(g["rejected_edges_by_chunk"],[2])
        self.assertEqual(len(g["edges"]),1)
        self.assertNotIn("본문밖관계자",[n["label"] for n in g["nodes"]])
        with patch.object(agents.Path,"read_bytes",return_value=b"updated source on disk"):
            self.assertEqual(self.run_one(call=mixed)["graph"]["rejected_edges_count"],2)
        self.assertEqual(self.count["graph"],1)

    def test_all_graph_edges_invalid_requires_repair_and_fails_closed(self):
        def invalid_edges(prompt,schema,check):
            answer=self.invoke(prompt,schema,check)
            if prompt.startswith("ROLE=graph"):
                for edge in answer["edges"]:
                    edge["quote"]="본문에 없는 연결"
            return answer
        with self.assertRaisesRegex(SourceError,"graph.*2회 실패"):
            self.run_one(call=invalid_edges)
        self.assertEqual(self.count["graph"],2)
        self.assertEqual(self.count["verify"],0)
        with database() as db:
            g=agents.graph(db,self.receipt)
            self.assertEqual(g["edges"],[])
            self.assertEqual(g["graph_chunks_read"],0)
            self.assertEqual(g["rejected_edges_by_chunk"],[1])
            self.assertEqual(g["rejected_edges_count"],1)
            self.assertFalse(agents.warnings(db))

    def test_graph_ontology_types_and_exact_names_survive_evidence_joins(self):
        receipt="20240103000003"
        text="예시법인은 Monlaa LLC를 인수했다. MONLAA   LLC가 예시법인에 공시했다. 계약명 MONLAALLC."
        self.add(receipt,"2024-01-03","인수 공시",text)
        def distinct_roles(prompt,schema,check):
            role=prompt.splitlines()[0][5:]
            if role=="graph":
                p=json.loads(prompt.splitlines()[-1])["sources"][0]
                labels=[("예시법인","회사","Monlaa LLC","회사"),
                        ("MONLAA   LLC","회사","예시법인","회사"),
                        ("예시법인","회사","MONLAALLC","계약")]
                return {"edges":[dict(source=a,source_type=ak,target=b,target_type=bk,predicate="공시 기재",
                                     evidence_id=p["id"],quote=p["body"]) for a,ak,b,bk in labels]}
            if role in ("alternative","downside"):
                return {"scenarios":[]}
            return {"observations":[]}
        g=self.run_one(receipt,distinct_roles)["graph"]
        self.assertEqual(len(g["nodes"]),3)
        nodes={n["label"]:n for n in g["nodes"]}
        self.assertEqual(nodes["예시법인"]["type"],"회사")
        self.assertEqual(nodes["예시법인"]["entity_id"],"C:000001")
        company=nodes["Monlaa LLC"]
        self.assertEqual(company["aliases"],["Monlaa LLC","MONLAA   LLC"])
        self.assertNotEqual(company["id"],nodes["MONLAALLC"]["id"])
        self.assertEqual(nodes["MONLAALLC"]["type"],"계약")
        e=next(v for v in g["edges"] if v["source_label"]=="MONLAA   LLC")
        self.assertEqual((e["source"],e["source_type"],e["evidence_type"]),(company["id"],"회사","공시 원문"))
        self.assertIn(e["source_label"],e["quote"])
        self.assertEqual(e["target_label"],"예시법인")

    def test_early_graph_batches_preserve_all_long_rows_and_origin(self):
        body=("항목 | 값. "*800)+"마지막 조건"
        parts=[{"id":"long","body":body},{"id":"end","body":"후속 조건"}]
        batches=list(agents._graph_batches(parts))
        self.assertGreater(len(batches),1)
        self.assertTrue(all(sum(len(v["body"]) for v in batch)<=3600 for batch in batches))
        fragments=[p["body"] for batch in batches for p in batch if p["id"]=="long"]
        self.assertEqual(fragments[0]+"".join(p[80:] for p in fragments[1:]),body)
        self.assertEqual(batches[-1][-1]["id"],"end")

    def test_invalid_citation_gets_one_local_repair(self):
        attempts=[]
        def broken_once(prompt,schema,check):
            answer=self.invoke(prompt,schema,check)
            if prompt.startswith("ROLE=verify"):
                packet=json.loads(prompt.splitlines()[-1])
                attempts.append(packet.get("validation_feedback"))
                if len(attempts)==1:
                    answer["quote"]="source wording changed"
            return answer
        result=self.run_one(call=broken_once)
        self.assertEqual(len(attempts),2)
        self.assertIsNone(attempts[0])
        self.assertIn("불일치",attempts[1])
        self.assertEqual(len(result["warnings"]),1)
        self.assertEqual(self.count["graph"],1)

    def test_duplicate_scenarios_and_unanchored_recipient(self):
        def both(prompt,schema,check):
            if prompt.startswith("ROLE=alternative"):
                prompt=prompt.replace("ROLE=alternative","ROLE=downside",1)
            return self.invoke(prompt,schema,check)
        out=self.run_one(call=both)
        self.assertEqual(len(out["warnings"]),1)
        self.assertEqual(len(out["checks"]),2)
        def invented(prompt,schema,check):
            res=self.invoke(prompt,schema,check)
            for item in res.get("scenarios",[]):
                item["beneficiary"]="근거없는제삼자"
            return res
        out=self.run_one(call=invented,revision="identity")
        self.assertTrue(any(item["status"]=="근거 부족" and item["details"]["beneficiary"]=="근거없는제삼자"
                            for item in out["checks"]))
        self.assertFalse(any(w["details"]["beneficiary"]=="근거없는제삼자" for w in out["warnings"]))

    def test_missing_conditions_and_exact_quote(self):
        self.weak=True
        out=self.run_one()
        self.assertFalse(out["warnings"])
        self.assertEqual(out["checks"][0]["status"],"근거 부족")
        self.weak=False
        self.invalid=True
        before=self.count["verify"]
        with self.assertRaisesRegex(SourceError,"verify.*2회 실패"):
            self.run_one(revision="retry")
        self.assertEqual(self.count["verify"]-before,2)
        graph_calls=self.count["graph"]
        self.invalid=False
        self.assertEqual(len(self.run_one(revision="retry")["warnings"]),1)
        self.assertEqual(self.count["graph"],graph_calls,"successful source extraction should be reused")
