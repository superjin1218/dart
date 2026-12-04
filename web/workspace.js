const states={queued:"접수",running:"진행 중",waiting:"인증·한도 대기",retry:"재시도 대기",completed:"완료",completed_with_gaps:"공백 있음",cancelled:"취소",failed:"오류"};
function filters(placeholder){return `<form id="filterform" class="toolbar"><label class="grow">검색<input name="term" value="${esc(state.filter)}" placeholder="${esc(placeholder)}"></label><button>찾기</button></form>`}
function chips(values,active,act){return `<div class="chips tabline">${values.map(v=>btn(act,v,v,v===active?"on":"")).join("")}</div>`}
async function marketPage(){
 const [s,auth]=await Promise.all([api("status"),api("auth")]);state.status=s;
 let out=metrics([["수집한 공시",number(s.filings)],["시장 대조일",s.market_through||"집계 대기"],["OpenDART",auth.dart?"키 설정됨":"키 필요"],[auth.provider==="api"?"OpenAI API":"Codex OAuth",auth.provider==="api"?(auth.api_key?"키 설정됨":"키 필요"):(auth.codex?"로그인됨":"로그인 필요")]]);
 out+=`<form id="runform" class="toolbar"><label class="grow">종목 또는 공시 조사<input name="term" pattern="[0-9]{6}|[0-9]{14}" placeholder="종목코드 6자리 또는 접수번호 14자리" required></label><button class="primary">조사 접수</button>${btn("setup","","분석 방식·연결","light")}</form>`+chips(["목록","작업"],state.market,"marketview");
 if(state.market==="목록"){
 const res=await api("filings?q="+u(state.filter)+"&offset="+state.offset);
 return out+filters("기업명, 공시명, 접수번호")+panel("공시 목록",table(["접수일","기업","공시","처리 상태"],res.items.map(r=>[esc(r.day),esc(r.name),btn("filing",r.receipt,r.title),esc(r.state)]))+pager(state.offset/100,state.offset+100<res.total,"back","forward"),`<small>${number(res.total)}건</small>`);
 }
 const res=await api("investigations?offset="+state.offset);
 return out+panel("조사 작업",table(["작업","대상","상태","진행 내역"],res.map(r=>[btn("run",r.id,({agents:"이익 관계도·검증",assess:"공시 분석",recover:"누락 복구",market:"시장 목록",history:"전체 이력",filing:"공시 판독",kind:"KIND 원문",extract:"근거 추출",answer:"근거 질의"})[r.kind]),esc(Object.values(JSON.parse(r.args))[0]||"코스피·코스닥"),esc(states[r.state]||r.state),esc(r.progress)]))+pager(state.offset/100,res.length===100,"back","forward"),btn("refresh","","새로고침"));
}
async function evidencePage(){
 const s=await api("status");
 let out=metrics([["기존 주체",number(s.legacy_entities)],["기존 연결",number(s.legacy_edges)],["검색 근거 구간",number(s.spans)],["이력 조사 대상",number(s.history_targets)]])+chips(["공백","원문·기록","입력 대조","추출 후보"],state.audit,"auditview");
 if(state.audit==="원문·기록"){
 const docs=await api("documents?q="+u(state.filter)+"&offset="+state.offset);
 return out+filters("제목 검색")+btn("pickdocs","","두 문서의 원문 비교","light")+panel("문서 목록",table(["문서","유형","기준일","상태"],docs.map(r=>[btn("doc",r.id,r.title),esc(r.type),esc(r.published),esc(r.state)]))+pager(state.offset/100,docs.length===100,"back","forward"));
 }
 if(state.audit==="추출 후보"){
 const list=await api("candidates?offset="+state.offset);
 return out+panel("원문 대조 대기",table(["종류","후보","근거"],list.map(r=>[esc(r.kind),btn("review",r.id,r.status),esc(r.doc)]))+pager(state.offset/100,list.length===100,"back","forward"));
 }
 const res=await api("coverage?q="+u(state.filter)+"&offset="+state.offset);
 if(state.audit==="입력 대조"){
 return out+panel("입력별 처리 내역",table(["입력 종류","처리 상태","기록 수"],res.imports.map(r=>[btn("inputs",r.section,r.section),esc(r.state),number(r.n)])),`<small>처리 내역 없는 입력 ${number(res.unchecked)} · 근거 단절 ${number(res.dangling)}</small>`);
 }
 return out+filters("주체, 미확인 항목, 확인 상태")+panel("조사 범위와 공백",table(["대상","종류","상태","남은 확인"],res.items.map(r=>[esc(r.subject),esc(r.kind),esc(r.state),(r.kind==="원장 ID 대조"?btn("span","input/"+r.id,"원본 항목 열기 ↗")+" ":"")+esc(r.detail)]))+pager(state.offset/100,state.offset+100<res.total,"back","forward"),`<small>${number(res.total)}건</small>`);
}
async function askPage(){
 const a=state.answer;
 let result="";
 if(a){
 result=panel("질문에 연결된 근거",(a.paths||[]).map(p=>`<div class="record"><small>근거 경로</small><p>${p.nodes.map(esc).join(" → ")}</p>${p.evidence.map((id,i)=>btn("span",id,kinds[p.types[i]]||p.types[i])).join(" · ")}</div>`).join("")+a.sources.map(r=>record(r)).join("")||'<p class="empty">해당 기준일까지 찾은 근거가 없습니다.</p>',a.run_id?btn("run",a.run_id,"답변·진행 보기 ↗"):"");
 }
 return `<section class="panel pad"><form id="askform"><label class="field">조사 질문<textarea name="question" required maxlength="1000" placeholder="예: 비트맥스 6회 CB의 대용납입과 현금은 어떻게 구성됐나요?">${esc(state.question)}</textarea></label><div class="bar section"><label><input type="checkbox" name="llm" checked> 모델 근거 답변 요청</label><button class="primary">근거 찾기</button></div></form></section>`+result;
}
async function showEvidence(id){
 const r=await api("findings/"+id.split("/").map(u).join("/")+"/evidence");
 const ext=safeLink(r.location,"공식·외부 원문 열기");
 const sources=(r.sources||[]).map(s=>safeLink(typeof s==="string"?s:s.url,(typeof s==="string"?s:s.title)||"출처")).join("");
 dialog("근거 확인",`<span class="tag">${esc(r.type)}</span><h2 class="section">${esc(r.title)}</h2><p>${esc(r.anchor)} · ${esc(r.published||"날짜 미상")}</p><div class="callout section" style="white-space:pre-wrap">${esc(r.body)}</div><div class="section sources">${ext}${sources}</div>${btn("context",r.id,"앞뒤 근거 함께 보기 ↗","light")}`);
}
async function showDoc(id,offset=0,at=""){
 const d=await api("document?id="+u(id)+"&offset="+offset+(at?"&at="+u(at):""));
 const body=d.spans.map(r=>`<div class="record ${r.id===at?"highlight":""}"><small>${esc(r.anchor)}</small><p>${esc(r.body)}</p></div>`).join("");
 dialog("문서 열람",`<h2>${esc(d.title)}</h2><p>${esc(d.type)} · ${esc(d.state)} · ${number(d.total)}개 근거 구간</p><div class="sources">${safeLink(d.location,"외부 원문")}</div>${body||'<p class="empty">원문 확보 대기</p>'}<div class="paging">${d.offset>0?btn("docpage",JSON.stringify([id,Math.max(0,d.offset-80)]),"이전"):""}${d.offset+80<d.total?btn("docpage",JSON.stringify([id,d.offset+80]),"다음"):""}</div>`);
}
async function showRun(id){
 const r=await api("investigations/"+u(id));
 const actions=["waiting","failed","retry","cancelled"].includes(r.state)?btn("retry",id,"작업 재개","light"):"";
 const answer=(r.result?.statements||[]).map(s=>`<div class="record"><strong>${esc(s.answer||"")}</strong><p>${esc(s.quote)}</p>${btn("span",s.evidence_id,"인용 근거")}</div>`).join("");
 dialog("조사 작업",`<span class="tag">${esc(states[r.state]||r.state)}</span><h2 class="section">${esc(r.progress)}</h2><p>${esc(r.updated)}</p><div class="wrap section">${btn("run",id,"새로고침","light")}${actions}${["queued","running","waiting","retry"].includes(r.state)?btn("cancel",id,"작업 취소","light"):""}</div>${answer}`);
}
async function showFiling(receipt){await liveFiling(receipt)}
async function compare(id,a,b){
 const d=await api("instruments/"+u(id)+"/ledger?public_cutoff="+state.day+"&snapshot_mode="+state.mode);
 const es=d.events;if(es.length<2)return;
 a=a||es[0].id;b=b||es[es.length-1].id;
 const side=(value,label,key)=>{const e=es.find(r=>r.id===value);return `<div><label class="field">${label}<select id="${key}">${es.map(r=>opt(r.id,r.day+" "+r.label,value)).join("")}</select></label><p class="section">${esc(e.detail)}</p><p>${amount(e.amount)} · ${esc(e.status)}</p>${btn("span",e.span,"근거 보기")}</div>`};
 dialog("회차별 기록 비교",`<div class="cols" data-instrument="${esc(id)}">${side(a,"앞 기록","cmpA")}${side(b,"뒤 기록","cmpB")}</div>`);
}
async function handleAct(act,id=""){
 if(act==="close"){modal.close();return}
 if(act==="reset"){state.tab="network";await focus("C:377030");return}
 if(act==="focus"){await focus(id);return}
 if(act==="span"){await showEvidence(id);return}
 if(act==="context"){const r=await api("findings/"+id.split("/").map(u).join("/")+"/evidence");await showDoc(r.doc,0,id);return}
 if(act==="doc"){await showDoc(id);return}
 if(act==="docpage"){await showDoc(...JSON.parse(id));return}
 if(act==="profile"){await fullProfile(id);return}
 if(act==="profilepage"){await fullProfile(...JSON.parse(id));return}
 if(act==="filing"){await showFiling(id);return}
 if(act==="run"){await showRun(id);return}
 if(act==="pickdocs"){const ds=await api("comparable");const select=(key,v)=>`<label class="field">${key==="before"?"앞 문서":"뒤 문서"}<select name="${key}">${ds.map(d=>opt(d.id,(d.published||"")+" · "+d.title,d.id===v?d.id:"")).join("")}</select></label>`;dialog("원문 비교",`<form id="diff" class="field">${select("before",ds[1]?.id)}${select("after",ds[0]?.id)}<button class="primary">변경 구간 보기</button></form>`);return}
 if(act==="diffpage"){await showDiff(...JSON.parse(id));return}
 if(act==="compare"){await compare(id);return}
 if(act==="screen"||act==="investigate"){const r=act==="screen"?await api("filings/"+u(id)+"/screen",{}):await api("investigations",{subject:id,public_cutoff:state.day});await showRun(r.run_id);return}
 if(act==="cancel"||act==="retry"){await api("investigations/"+u(id)+"/"+act,{});await showRun(id);return}
 if(act==="setup"){await providerDialog();return}
 if(act==="warning"){await warningDetail(id);return}
 if(act==="case-compare"){
  const pair=await api("warnings/"+u(id)+"/comparison"+(state.warningDay?"?as_of="+u(state.warningDay):""));
  dialog("과거 사건과 공시 비교",'<p>공개 자료 기준일 '+esc(pair.as_of)+'</p>'+matchDetails(pair.match?.case_id?pair.match:null,pair.as_of)+(pair.case?Casebook.comparison(pair.filing,pair.case):'<p>이 날짜까지 확인된 과거 사건 자료가 없습니다.</p>')+btn("warning",id,"판단 이력으로 돌아가기","light"));return
 }
 if(act==="recheck-filing"){const r=await api("filings/"+u(id)+"/recheck",{});await showRun(r.run_id);return}
 if(act==="recheck-warning"){
  const r=await api("warnings/"+u(id)+"/recheck",{});await showRun(r.run_id);return
 }
 if(act==="catalogue"){state.catalogue=id;state.filter="";state.offset=0;await render();return}
 if(act==="inputs"||act==="inputpage"){const [section,offset]=act==="inputs"?[id,0]:JSON.parse(id);const items=await api("inputs?section="+u(section)+"&offset="+offset);dialog("입력 처리 내역",table(["파일","원본 항목","처리 상태","내용"],items.map(x=>[esc(x.file),(["nodes","edges","patches","nodeMerges","edgeDeletes"].includes(x.section)&&x.detail)?btn("span","input/"+x.file+"/"+x.section+"/"+x.ref,x.ref):esc(x.ref),esc(x.state),esc(x.detail.slice(0,240))]))+`<div class="paging">${offset?btn("inputpage",JSON.stringify([section,Math.max(0,offset-100)]),"이전"):""}${items.length===100?btn("inputpage",JSON.stringify([section,offset+100]),"다음"):""}</div>`);return}
 if(act==="review"){const list=await api("candidates?offset="+state.offset);const r=list.find(x=>x.id===id);if(!r)return;const obj=JSON.parse(r.body);
 dialog("추출 후보 검토",`<pre>${esc(JSON.stringify(obj,null,2))}</pre>${(obj.evidence_span_ids||[]).map(k=>btn("span",k,"근거 "+k)).join(" ")}<form id="reviewform" data-id="${esc(id)}"><div class="toolbar"><label class="field">원장 주체 ID<input name="source" placeholder="P:… / C:…"></label><label class="field">관계 상대 ID<input name="target"></label><label class="field">근거상 사건일<input name="date" type="date"></label></div><label><input name="new_identity" type="checkbox"> 새 주체로 식별 확인</label><label class="field">검토 사유<input name="note" required minlength="2"></label><label class="field">검토 결과<select name="decision"><option>보류</option><option>기각</option><option>원문 대조</option></select></label><button class="primary">검토 기록</button></form>`);return}
 if(act==="flag"){const cards=await api("findings?subject="+u(state.subject)+"&public_cutoff="+state.day);const c=cards.find(x=>x.id===id);if(c){dialog(c.title,flagDetail(c))}return}
 if(act==="pair"){state.pair=id;state.page=0}
 if(act==="hops"){state.hops=Number(id);state.page=0;state.pair=""}
 if(act==="expand"){state.limit+=10}
 if(act==="prev"||act==="next"){state.page+=act==="prev"?-1:1}
 if(act==="back"||act==="forward"){state.offset+=act==="back"?-100:100}
 if(act==="marketview"||act==="auditview"){state[act==="marketview"?"market":"audit"]=id;state.offset=0;state.filter=""}
 await render();
}
async function submit(form){
 const d=new FormData(form),term=(d.get("term")||"").trim();
 if(form.id==="providerform"){await api("provider",{provider:d.get("provider")});modal.close();await render();message("다음 분석에 적용할 연결 방식을 저장했습니다.");return}
 if(form.id==="feedbackform"){
  await api("warnings/"+u(form.dataset.id)+"/feedback",{verdict:d.get("verdict"),note:d.get("note")});await warningDetail(form.dataset.id);return
 }
 if(form.id==="diff"){await showDiff(d.get("before"),d.get("after"),0);return}
 if(form.id==="entityform"){
 const res=await api("entities?q="+u(term));if(res.length===1){await focus(res[0].id);return}
 dialog("주체 검색 · "+res.length+"건",res.length?res.map(r=>`<div class="record"><span class="tag">${esc(types[r.type]||r.type)}</span> ${btn("focus",r.id,r.name)} <small>${esc(r.id)}</small><p>${esc(JSON.parse(r.aliases).join(", "))}</p></div>`).join(""):`<p class="empty">현재 원장에 일치하는 주체가 없습니다.</p>${/^\d{6}$/.test(term)?btn("investigate","C:"+term,"이 종목 공시 조사","primary"):""}`);return
 }
 if(form.id==="runform"){const r=term.length===14?await api("filings/"+u(term)+"/screen",{}):await api("investigations",{stock_code:term});await showRun(r.run_id);return}
 if(form.id==="askform"){state.question=d.get("question");state.answer=await api("questions",{question:state.question,subject:state.subject,public_cutoff:state.day,use_model:d.get("llm")==="on"})}
 if(form.id==="filterform"){state.filter=term;state.offset=0}
 if(form.id==="scenarioform"){state.price=d.get("price");state.percent=d.get("percent")}
 if(form.id==="reviewform"){await api("review",{id:form.dataset.id,note:d.get("note"),decision:d.get("decision"),source:d.get("source")||null,target:d.get("target")||null,date:d.get("date")||null,new_identity:d.get("new_identity")==="on"});modal.close()}
 await render()
}
function reportError(e){if(modal.open){const p=document.createElement("p");p.textContent=e.message;el("dialogbody").prepend(p)}else message(e.message)}
document.addEventListener("click",e=>{const target=e.target.closest("[data-act],[data-tab]");if(!target)return;if(target.dataset.tab){state.tab=target.dataset.tab;state.offset=0;state.filter="";render();return}handleAct(target.dataset.act,target.dataset.id).catch(reportError)});
document.addEventListener("keydown",e=>{if(["Enter"," "].includes(e.key)&&e.target.matches("g[data-act]")){e.preventDefault();handleAct(e.target.dataset.act,e.target.dataset.id).catch(reportError)}});
document.addEventListener("submit",e=>{e.preventDefault();submit(e.target).catch(reportError)});
document.addEventListener("change",e=>{const k=e.target.id;if(k==="warning-day"){state.warningDay=e.target.value;state.offset=0;render();return}if(k==="drafts"){state.drafts=e.target.checked;state.page=0;render();return}if(["cmpA","cmpB"].includes(k)){compare(e.target.closest("[data-instrument]").dataset.instrument,el("cmpA").value,el("cmpB").value).catch(reportError);return}if(["day","mode","kind","instrument"].includes(k)&&e.target.value!==undefined){if(k==="day"&&!e.target.value)return;state[k]=e.target.value;state.page=0;render()}});
(async()=>{try{state.status=await api("status");state.day=state.status.clock.slice(0,10);el("clock").textContent=state.day+"  /  KST";await render()}catch(e){reportError(e)}})();
