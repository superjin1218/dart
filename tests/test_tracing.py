import unittest

from service import agents, atlas, tracing


class TracingTests(unittest.TestCase):
    def test_packaged_templates_recover_a_renamed_full_path(self):
        for t in atlas.motifs():
            edges=[]
            actors={}
            for step in t["steps"]:
                for side,key in (("source","role_from"),("target","role_to")):
                    actors.setdefault(step[key],f"참여자 {len(actors)+1}")
                a,b=actors[step["role_from"]],actors[step["role_to"]]
                edges.append(dict(source=a,source_label=a,target=b,target_label=b,source_type=step["source_types"][0],
                                  target_type=step["target_types"][0],quote=f"{a} {b}",relation=step["relation"],
                                  event_day=f"2026-01-{len(edges)+1:02d}"))
            with self.subTest(pattern=t["id"]):
                found,=tracing.match_motifs([t],edges)
                self.assertFalse(found["missing_edges"])
                self.assertFalse(tracing.match_motifs([t],edges[:1]))

    def test_ordered_motif_preserves_each_current_and_historical_citation(self):
        template=dict(id="P912",case_id="case",case_title="과거 사례",temporal="strict",steps=[
            dict(role_from="owner",role_to="spc",relation="owns",source_types=["사람"],order=1,evidence_id="old@1"),
            dict(role_from="spc",role_to="security",relation="subscribes",target_types=["증권"],order=2,evidence_id="old@2")])
        first=dict(source="a",target="b",source_label="출자자",target_label="SPC",source_type="사람",target_type="특수목적법인",
                   relation="owns",quote="출자자 지분",evidence_id="new@1",event_day="2020-01-01")
        second=dict(source="b",target="c",source_label="SPC",target_label="전환사채",source_type="특수목적법인",target_type="증권",
                    relation="subscribes",quote="SPC 사채 인수",evidence_id="new@2",event_day="2020-01-02")
        found=tracing.match_motifs([template],[second,first])[0]
        self.assertEqual([e["evidence_id"] for e in found["matched_edges"]],["new@1","new@2"])
        self.assertEqual([e["case_evidence_id"] for e in found["matched_edges"]],["old@1","old@2"])
        for change in (dict(source="a"),dict(event_day="2019-12-31"),dict(event_day="2020-01-01"),dict(event_day=""),dict(target_type="권리")):
            with self.subTest(change=change):
                self.assertEqual(tracing.match_motifs([template],[first,{**second,**change}]),[])
        template["steps"][1]["source_types"]=["회사"]
        self.assertTrue(tracing.match_motifs([template],[first,second]))
        template["steps"][1]["source_types"]=["사람"]
        self.assertFalse(tracing.match_motifs([template],[first,second]))

    def test_spc_identity_and_rights(self):
        filing=dict(day="2024-02-01",name="상장사",corp="88888888",identified_codes={"예시spc":"11111111"})
        current=dict(id="current@1",doc="current",type="공시 원문",published="2024-02-01",location="url",anchor="표1",
                     current=True,body="예시SPC는 2024-01-01 현재 상장사 지분 40%를 보유했다.")
        prior=dict(id="prior@1",doc="prior",type="공시 원문",published="2024-01-09",location="url",anchor="표2",
                   subject_name="예시SPC",subject_id="DART:11111111",body="출자자는 2024-01-01 현재 예시SPC 지분 60%를 보유했다.")
        data=[dict(source="출자자",target="예시SPC",pct="60",evidence_id=prior["id"],quote=prior["body"]),
              dict(source="예시SPC",target="상장사",pct="40",evidence_id=current["id"],quote=current["body"])]
        data=[{**e,"as_of":"2024-01-01","relation":"owns","rate_kind":"경제적 지분","state":"이행"} for e in data]
        def extract(records,draft=data):
            return tracing.verified_spc_edges(draft,{r["id"]:r for r in records},filing,agents._cite)
        verified=extract([prior,current])
        direct,indirect=verified
        def perc(extra):
            found=tracing.paths(extra)["paths"]
            return [p["economic_pct"] for p in found if len(p["edges"])==2]
        self.assertEqual(perc(verified),["24"])
        self.assertEqual(perc(extract([{k:v for k,v in prior.items() if k!="subject_id"},current])),[])
        for change in (dict(rate_kind="의결권"),dict(state="예정"),dict(as_of="2024-01-02"),dict(relation="manages")):
            self.assertEqual(perc([direct,{**indirect,**change}]),[None])
        self.assertCountEqual(perc([direct,indirect,{**indirect,"rate_kind":"의결권","pct":"50"}]),["24",None])
        self.assertEqual(perc([direct,indirect,{**indirect,"pct":"50"}]),[None])
        for bad in (dict(pct="39"),dict(as_of="2024-01-03"),dict(target="동명회사")):
            with self.assertRaises(ValueError):
                extract([prior,current],[data[0],{**data[1],**bad}])
