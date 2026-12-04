"use strict";

const monitoring = {receipt:"", dialogKey:"", warningKey:"", busy:false};
const judgementNames = {correct:"적중",incorrect:"불일치",partial:"일부 일치"};
const agentNames = {graph:"관계도 작성",ownership:"지배구조",contract:"계약",cash:"자금흐름",spc:"SPC 출자·통제",downside:"하방 시나리오",alternative:"대안 시나리오",verify:"근거 검증",feedback:"후속 검토"};

function caseLink(id,day,title) {
 return '<a href="/v1/casebook/view#case='+u(id)+'&amp;as_of='+u(day || "")+'" target="_blank" rel="noopener">'+esc(title || id)+' ↗</a>';
}

function spcView(spc) {
 if (!spc)return "";
 const paths=(spc.paths || []).map(p=>`<details class="record"><summary><strong>${esc(p.nodes.join(" → "))}</strong> · ${esc(p.status)}</summary>
 ${p.formula?`<p>경제적 지분 · ${esc(p.formula)}</p>`:""}<ol>${p.edges.map(edge=>`<li>${esc([edge.source,Casebook.relation(edge),edge.rate_kind,edge.pct?edge.pct+"%":"",edge.target,edge.as_of,edge.state].filter(Boolean).join(" · "))}${(edge.citations || [edge]).map(citation).join("")}</li>`).join("")}</ol></details>`).join("");
 const docs=(spc.documents || []).map(s=>`<p>${esc([s.subject,s.published].filter(Boolean).join(" · "))} ${safeLink(s.url,"공시 원문")}</p>`).join("");
 return panel("SPC 출자·통제 경로",paths+(spc.limitations || []).map(s=>'<p class="muted">'+esc(s)+'</p>').join("")+(docs?'<details><summary>대조 공시</summary>'+docs+'</details>':""),'<small>'+esc(spc.stage)+'</small>');
}

function matchDetails(m,day) {
 if(!m)return "";
 const edges=(m.matched_edges || []).map(x=>`<li>${esc(x.source_label)} → ${esc(Casebook.relation(x))} → ${esc(x.target_label)}${citation(x)}</li>`).join("");
 const missing=(m.missing_edges || []).map(x=>'<li>'+esc([x.role_from,Casebook.relation(x),x.role_to].join(" → "))+'</li>').join("");
 return `<div class="record"><strong>${esc(m.pattern_id)} · ${caseLink(m.case_id,day,m.case_title)}</strong>
 ${edges?'<h4>이번 공시와 겹친 관계</h4><ol>'+edges+'</ol>':""}${missing?'<h4>확인되지 않은 관계</h4><ul>'+missing+'</ul>':""}</div>`;
}

function signalLabel(w) {
 if(w.status==="반증됨")return "반증·해소";
 if(w.status==="검토 경고")return "근거 검증";
 if(w.details?.match || w.status==="패턴 유사")return "패턴 유사";
 return w.status;
}

function citation(ref) {
 if (!ref) return "";
 const controls = [ref.evidence_id ? btn("span",ref.evidence_id,"근거 위치") : "",safeLink(ref.url || ref.location,"출처")].filter(Boolean).join(" · ");
 return `<div class="citation">${ref.quote ? `<blockquote>${esc(ref.quote)}</blockquote>` : ""}${controls}</div>`;
}

function ontologyDrawing(g) {
 const nodes=new Map(g.nodes.map(n=>[n.id,n]));
 const links=new Map(g.nodes.map(n=>[n.id,new Set()]));
 for(const edge of g.edges){
  links.get(edge.source)?.add(edge.target);links.get(edge.target)?.add(edge.source);
 }
 const ranked=[...nodes.keys()].sort((a,b)=>links.get(b).size-links.get(a).size);
 const level=new Map();
 for(const root of ranked) {
  if(level.has(root))continue;
  const queue=[root];level.set(root,0);
  for(let i=0;i<queue.length;i++)for(const next of links.get(queue[i])){
   if(nodes.has(next)&&!level.has(next)){level.set(next,level.get(queue[i])+1);queue.push(next)}
  }
 }
 const cols=[];
 for(const id of ranked){const col=level.get(id);(cols[col] ||= []).push(id)}
 const W=Math.max(370,cols.length*205),H=Math.max(155,Math.max(...cols.map(c=>c.length))*74+35);
 const pos=new Map();
 cols.forEach((col,i)=>col.forEach((id,j)=>pos.set(id,[i*205+95,(j+1)*H/(col.length+1)])));
 const lines=g.edges.map((edge,i)=>{
  if(!pos.has(edge.source)||!pos.has(edge.target))return "";
  const [ax,ay]=pos.get(edge.source),[bx,by]=pos.get(edge.target),sign=bx<ax?-1:1;
  const same=ax===bx;
  const x=same?ax+70:ax+70*sign,xx=same?bx+70:bx-76*sign;
  const path=same?`M${x},${ay-7} C${x+40},${ay-40} ${xx+40},${by+40} ${xx},${by+7}`:
   `M${x},${ay} C${(x+xx)/2},${ay} ${(x+xx)/2},${by} ${xx},${by}`;
  return `<path d="${path}" fill="none" stroke="#71928e" stroke-width="1.6" marker-end="url(#relation-tip)"><title>${esc(Casebook.relation(edge))}</title></path>`;
 }).join("");
 const boxes=g.nodes.map(n=>{
  const [x,y]=pos.get(n.id),short=n.label.length>11?n.label.slice(0,10)+"…":n.label;
  return `<g><title>${esc(n.label)} · ${esc(n.type)}</title><rect x="${x-70}" y="${y-22}" width="140" height="44" rx="6" fill="white" stroke="#688d89"/><text x="${x}" y="${y-3}" text-anchor="middle" font-size="10" fill="#516866">${esc(n.type)}</text><text x="${x}" y="${y+13}" text-anchor="middle" font-size="13" fill="#163b45">${esc(short)}</text></g>`;
 }).join("");
 return `<div class="ontology-scroll" tabindex="0" aria-label="관계도 스크롤"><svg role="img" aria-label="공시 주체와 권리의 방향성 관계도. 각 관계 명칭과 근거는 아래 목록에 있습니다." width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><defs><marker id="relation-tip" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#427369"/></marker></defs>${lines}${boxes}</svg></div>`;
}

function interestGraph(g) {
 const coverage=g?.graph_chunks_total?` · 원문 ${number(g.graph_chunks_read)}/${number(g.graph_chunks_total)}구간`:"";
 const excluded=g?.rejected_edges_count?` · 인용 대조에서 제외한 관계 후보 ${number(g.rejected_edges_count)}건`:"";
 if (!g?.edges?.length) return `<p class="empty">${esc(g?.stage || "원문에서 주체와 권리를 추출하면 관계도가 표시됩니다.")}${coverage}${excluded}</p>`;
 const nodes = new Map(g.nodes.map(n=>[n.id,n]));
 const name = id=>nodes.get(id)?.label || id;
 return panel("이익 관계도",ontologyDrawing(g)+`<ol class="interest-paths">${g.edges.map((edge,i)=>{
  const node = id=>`<span class="interest-node"><small>${esc(nodes.get(id)?.type || "주체")}</small><strong>${esc(name(id))}</strong></span>`;
  return `<li><div class="interest-path">${node(edge.source)}<span class="interest-arrow"><b>${esc(Casebook.relation(edge))}</b><span aria-hidden="true">⟶</span></span>${node(edge.target)}</div><details data-keep="edge-${i}"><summary>관계 근거</summary>${citation(edge)}</details></li>`;
 }).join("")}</ol>`,`<small>${esc(g.stage)} · ${number(g.nodes.length)}개 주체 · ${number(g.edges.length)}개 연결${coverage}${excluded}</small>`);
}

function assessmentView(a) {
 const r = a.result;
 const entries = (r.items || []).map((item,i)=>{
  const source = r.sources?.[item.evidence_id] || {};
  return `<div class="record"><small>${esc(item.section)}</small><p>${esc(item.statement)}</p><details data-keep="analysis-${esc(a.document)}-${i}"><summary>인용 확인</summary>${citation({...source,...item})}</details></div>`;
 }).join("");
 return `<p class="muted">${esc(a.provider)} · ${esc(a.model)} · ${esc(r.read_state)} · 원문 ${number(r.source_parts)}구간</p>${entries}`;
}

function filingMarkup(r,g) {
 const market = {Y:"코스피",K:"코스닥"}[r.timing?.market] || "";
 const dart=/^\d{14}$/.test(r.receipt);
 const official=dart?safeLink("https://dart.fss.or.kr/dsaf001/main.do?rcpNo="+u(r.receipt),"DART 공시"):safeLink(r.documents[0]?.location,"KIND 공시");
 const notes = [["발견",r.timing?.found],["본문 확보",r.timing?.fetched],["관계도 갱신",g?.updated],["분석 완료",r.analyses[0]?.finished]]
  .filter(([,t])=>t).map(([s,t])=>`<span>${esc(s)} <time>${esc(t)}</time></span>`).join("");
 const revisions = r.amendments.map(a=>`<p>${btn("filing",a.old_doc,a.old_doc)} → ${btn("filing",a.new_doc,a.new_doc)} · ${esc(a.status)}</p>`).join("");
 const analysis = r.analyses.map((a,i)=>i===0?panel("공시 분석",assessmentView(a),`<small>${esc(a.finished)}</small>`):
  `<details class="record" data-keep="version-${esc(a.document)}"><summary>이전 분석 · ${esc(a.finished)}</summary>${assessmentView(a)}</details>`).join("");
 const references=(g.comparison_case_ids || []).map(id=>caseLink(id,r.day,id)).join(" · ");
 const pending=(g.incomplete_roles || []).map(x=>'<li>'+esc(agentNames[x.role] || x.role)+' · '+esc(x.reason)+'</li>').join("");
 return `<span class="tag">${esc([market,r.state].filter(Boolean).join(" · "))}</span><h2 class="section">${esc(r.title)}</h2><p>${esc(r.name)} · ${esc(r.day)} · ${esc(r.receipt)}</p>
 <div class="wrap">${official}
 ${r.analyses.length || (g.checks || []).some(c=>c.status==="검토 경고")?`<a href="/v1/filings/${u(r.receipt)}/report" target="_blank" rel="noopener">제보 초안 열기 ↗</a>`:""}  ${dart?btn("screen",r.receipt,"원문 수집·분석","light"):""} ${r.documents.some(d=>["본문 판독","부분 판독"].includes(d.state))?btn("recheck-filing",r.receipt,"이 원문으로 다시 검증","light"):""}</div>
 <div class="filing-timing">${notes}</div>${interestGraph(g)}${spcView(g.spc)}${g.matches?.length?panel("거래 경로가 유사한 과거 사건",g.matches.map(m=>matchDetails(m,r.day)).join("")):""}${(g.checks || []).length?panel("시나리오 검증",g.checks.map(c=>`<details class="record" data-keep="check-${esc(c.id)}"><summary>${esc(c.status)} · ${esc(c.details.title)}</summary>${decisionDetails(c.details)}</details>`).join("")):""}${analysis}
 ${pending?panel("검토가 끝나지 않은 역할","<ul>"+pending+"</ul>"):""}${references?panel("가설 검토에 참고한 사건",references):""}${revisions?panel("정정 연결 후보",revisions):""}${r.documents.map(d=>record(d,"doc")).join("")}`;
}

async function liveFiling(receipt,refresh=false) {
 if (!refresh) {dialog("공시 상세",'<p aria-live="polite">공시 정보를 불러오는 중…</p>');monitoring.receipt=receipt;monitoring.dialogKey=""}
 const [r,g]=await Promise.all([api("filings/"+u(receipt)+"/detail"),api("filings/"+u(receipt)+"/graph")]);
 if (!modal.open || monitoring.receipt!==receipt || el("dialogtitle").textContent!=="공시 상세") return;
 const key=JSON.stringify([r,g]);
 if(key===monitoring.dialogKey)return;
 monitoring.dialogKey=key;
 const opened=[...el("dialogbody").querySelectorAll("details[open]")].map(d=>d.dataset.keep);
 const scroll=modal.scrollTop;
 el("dialogbody").innerHTML=filingMarkup(r,g);
 for(const d of el("dialogbody").querySelectorAll("details")) if(opened.includes(d.dataset.keep))d.open=true;
 modal.scrollTop=scroll;
}

function decisionDetails(d) {
 if (!d) return "";
 const fields=[["시나리오",d.scenario],["수혜 후보",d.beneficiary],["기존 주주 영향",d.impact],["계약·증권",d.instrument],["대안 설명",d.alternative],["검증 근거",d.reason]];
 const conditions=(d.conditions || []).map(c=>`<li><b>${esc(c.label)}</b> · ${esc(c.state)}${citation(c)}</li>`).join("");
 return `<dl class="decision-fields">${fields.filter(([,v])=>v).map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
 ${conditions?`<h4>조건별 검증</h4><ol>${conditions}</ol>`:""}${d.basis?citation(d.basis):""}`;
}

async function warningDetail(id) {
 const warnings=await api(warningUrl());
 const w=warnings.find(x=>x.id===id);
 if(!w)throw Error("경고를 찾을 수 없습니다.");
 const h=w.history || [];
 const feedback=(w.feedback || []).map(f=>`<div class="record"><strong>${esc(judgementNames[f.verdict] || f.verdict)}</strong><p>${esc(f.note)}</p><small>${esc(f.updated || f.created || "")}</small></div>`).join("");
 dialog("경고 검토",`<span class="tag">${esc(signalLabel(w))}</span><h2>${esc(w.title)}</h2><p>${esc(w.subject)} · ${esc(w.status)} · 공시 ${esc(w.day)} · 갱신 ${esc(w.updated)}</p>${decisionDetails(w.details)}
 ${matchDetails(w.details?.match,w.day)}${w.details?.match?btn("case-compare",w.id,"두 관계도 비교","light"):""}
 ${btn("filing",w.details?.source_receipt || w.receipt,"검증 공시와 이익 관계도 열기","light")}
 ${panel("판단 이력",h.length?h.map((v,i)=>`<details class="record"><summary>판단 ${i+1} · ${esc(v.status)} · 공시 ${esc(v.day)} · 갱신 ${esc(v.updated)}</summary>${decisionDetails(v.details)}${btn("filing",v.receipt,"근거 공시 "+v.receipt)}</details>`).join(""):'<p class="empty">후속 검증을 기다립니다.</p>')}
 ${panel("실제 결과 대조",feedback+`<form id="feedbackform" data-id="${esc(id)}" class="field"><label>대조 결과 <select name="verdict">${Object.entries(judgementNames).map(([v,n])=>opt(v,n,"partial")).join("")}</select></label><label class="field">후속 공시·실제 결과와 근거<textarea name="note" maxlength="2000" required></textarea></label><div class="wrap"><button class="primary">결과 기록</button>${btn("recheck-warning",id,"시나리오 다시 검증","light")}</div></form>`)}`);
}

function warningList(data) {
 const counts=new Map();
 for(const w of data){const label=signalLabel(w);counts.set(label,(counts.get(label)||0)+1)}
 const visible=data.filter(w=>!state.filter || [w.title,w.subject,w.status,signalLabel(w),w.details?.beneficiary,w.details?.scenario,w.details?.match?.case_title].join(" ").includes(state.filter));
 const list=visible.slice(state.offset,state.offset+100);
 const body=list.map(w=>`<article class="warning-row"><div><span class="tag ${w.status==="검토 경고"?"alert":""}">${esc(signalLabel(w))}</span> <small>${esc(w.subject)} · ${esc(w.status)} · ${esc(w.day)}</small></div><h3>${btn("warning",w.id,w.title)}</h3><p>${esc(w.details?.scenario)}</p><small>수혜 후보 · ${esc(w.details?.beneficiary || "확인 필요")}</small>${w.details?.match?"<p>비교 사건 · "+caseLink(w.details.match.case_id,w.day,w.details.match.case_title)+"</p>":""}
 <div class="wrap">${btn("warning",w.id,"검증 근거·후속 판단","light")}${btn("filing",w.details?.source_receipt || w.receipt,"공시 관계도")}</div></article>`).join("");
 const filingCount=new Set(data.map(w=>w.details?.source_receipt || w.receipt)).size;
 return metrics([["공시 / 누적 신호",number(filingCount)+" / "+number(data.length)],["패턴 유사",number(counts.get("패턴 유사")||0)],["근거 검증",number(counts.get("근거 검증")||0)],["반증·해소",number(counts.get("반증·해소")||0)]])+
 `<label class="field">공시 기준일<input type="date" id="warning-day" value="${esc(state.warningDay || "")}"></label>`+filters("회사·사람·시나리오·판단 상태")+panel("누적 검증 결과",body || `<p class="empty">${state.filter?"검색 조건에 맞는 신호가 없습니다.":"이 기간에 기록된 경고 신호가 없습니다."}</p>`,
 btn("refresh","","새로고침"))+pager(state.offset/100,state.offset+100<visible.length,"back","forward");
}

function warningUrl() {return "warnings"+(state.warningDay?"?as_of="+u(state.warningDay):"")}

async function warningsPage() {
 const revision=await api("warnings/revision");
 const data=await api(warningUrl());
 monitoring.warningKey=JSON.stringify(revision);
 return warningList(data);
}

async function cataloguePage() {
 const [patterns,cases,roles]=await Promise.all([api("research/patterns"),api("research/cases"),api("research/skills")]);
 const lookup=new Map(cases.map(c=>[c.id,c]));
 const mode=state.catalogue || "패턴";
 let content="";
 if(mode==="에이전트"){
  const filtered=roles.filter(r=>[r.name,agentNames[r.name],r.description].join(" ").includes(state.filter));
  content=filtered.map(r=>`<details class="record"><summary><strong>${esc(agentNames[r.name] || r.name)}</strong> · ${esc(r.name)}</summary><pre class="skill-text">${esc(r.description)}</pre></details>`).join("");
 }else if(mode==="사건 자료"){
  const found=cases.filter(c=>[c.group,c.actors,c.kind,c.title,c.observation].join(" ").includes(state.filter));
  content=found.map(c=>`<div class="record"><small>${esc(c.kind)} · ${esc(c.available)}</small><h3>${safeLink(c.url,c.title)}</h3><p>${esc(c.observation)}</p></div>`).join("");
 }else{
  const found=patterns.filter(p=>Object.values(p).join(" ").includes(state.filter));
  content=found.map(p=>`<details class="record"><summary><small>${esc(p.id)} · ${esc(p.family)}</small> ${esc(p.question)}</summary><dl class="decision-fields"><dt>이해관계</dt><dd>${esc(p.interest)}</dd><dt>확인 자료</dt><dd>${esc(p.evidence)}</dd><dt>반증</dt><dd>${esc(p.counter)}</dd></dl>${safeLink(lookup.get(p.source)?.url,lookup.get(p.source)?.title || "출처")} · <a href="/v1/research/patterns/${u(p.id)}/skill" target="_blank" rel="noopener">스킬 원문 ↗</a></details>`).join("");
 }
 return '<div class="wrap"><a href="/v1/casebook/view" target="_blank" rel="noopener">사건 관계도 검색·비교 ↗</a><a href="/v1/casebook/export" download>오프라인 사건 관계도 저장</a></div>'+chips(["패턴","사건 자료","에이전트"],mode,"catalogue")+filters("사건·이해관계·에이전트 검색")+panel(mode,content || '<p class="empty">검색 결과가 없습니다.</p>');
}

async function providerDialog() {
 const a=await api("auth");
 dialog("모델·공시 연결",`<form id="providerform" class="field"><label>분석 방식 <select name="provider">${opt("codex","Codex OAuth",a.provider)+opt("api","OpenAI API",a.provider)}</select></label>
 <p>Codex 로그인 · ${a.codex?"연결됨":"로그인 필요"}<br>OpenAI API 키 · ${a.api_key?"설정됨":"설정 필요"}<br>OpenDART 키 · ${a.dart?"설정됨":"설정 필요"}</p><button class="primary">분석 방식 저장</button></form>
 <h3>우분투 연결</h3><p>서비스를 실행하는 계정에서 <code>codex login</code>으로 인증하세요. API 방식은 같은 프로세스 환경에 <code>OPENAI_API_KEY</code>를 설정합니다. 양 시장 실시간 수집에는 <code>OPENDART_API_KEY</code>가 필요합니다.</p>
 <h3>로컬 API</h3><p><a href="/docs" target="_blank" rel="noopener">요청 예시와 API 문서 ↗</a></p>`);
}

async function liveRefresh() {
 if(document.hidden || monitoring.busy)return;
 monitoring.busy=true;
 try{
  if(modal.open && el("dialogtitle").textContent==="공시 상세" && monitoring.receipt)await liveFiling(monitoring.receipt,true);
  else if(!modal.open && state.tab==="warnings" && !screen.querySelector("input:focus,textarea:focus,select:focus")){
   const key=JSON.stringify(await api("warnings/revision"));
   if(key!==monitoring.warningKey){
    const data=await api(warningUrl());
    if(modal.open || state.tab!=="warnings")return;
    const selected=screen.contains(document.activeElement)?document.activeElement.dataset:null;
    monitoring.warningKey=key;screen.innerHTML=warningList(data);
    if(selected?.act){const replacement=[...screen.querySelectorAll("button[data-act]")].find(b=>b.dataset.act===selected.act && b.dataset.id===selected.id);replacement?.focus({preventScroll:true})}
   }
  }
 }catch(e){message("갱신 대기 · "+e.message)}finally{monitoring.busy=false}
}
window.setInterval(liveRefresh,5000);
