"use strict";

const Casebook = (() => {
 const text = x => {
  if (x === null || x === undefined) return "";
  if (Array.isArray(x)) return x.map(text).filter(Boolean).join(" · ");
  if (typeof x === "object") return Object.entries(x).map(([k,v])=>k+" "+text(v)).join(" · ");
  return String(x);
 };
 const e = x => text(x).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
 const tag = x => x ? '<span class="cb-chip">'+e(x)+'</span>' : "";
 const list = values => values?.length ? "<ul>"+values.map(v=>"<li>"+e(v)+"</li>").join("")+"</ul>" : "";
 const verbs={owns:"지분 보유",funds:"자금 제공",lends:"대여",guarantees:"보증",pledges:"담보 제공",issues:"발행",subscribes:"인수",transfers:"양도",controls:"지배",manages:"운용",contracts:"계약 체결",holds_right:"권리 보유",reprices:"가격 조정",acquires:"취득",pays:"지급",discloses:"공시",sells:"매도",benefits:"이익 귀속",orders:"주문",prices:"가격 결정",other:"기타 관계"};
 function relation(edge) {const raw=edge.predicate || edge.relation;return Object.hasOwn(verbs,raw)?verbs[raw]:text(raw)}
 function link(url, label) {
  try {
   const target = new URL(url);
   if (target.protocol === "https:" || target.protocol === "http:") {
    return '<a href="'+e(target.href)+'" target="_blank" rel="noopener noreferrer">'+e(label || "원문 열기")+' ↗</a>';
   }
  } catch {}
  return "";
 }
 function sourceLine(s) {
  if (typeof s === "string") return e(s);
  return [e(s.publisher), e(s.published || s.available), e(s.verified===false?"카드가 인용한 링크":s.kind || s.provenance), e(s.anchor || s.locator),
   link(s.url,s.title || "출처") || e(s.title)].filter(Boolean).join(" · ");
 }
 function labels(g) {return new Map((g?.nodes || []).map(n=>[n.id,n.label || n.name || n.id]))}
 function edges(g) {return Array.isArray(g?.edges) ? g.edges : []}
 let diagramId = 0;
 function diagram(g) {
  const nodes=(g?.nodes || []).filter(n=>n.id);
  if(!nodes.length) return '<p class="cb-meta">공개 자료로 표시할 주체가 없습니다.</p>';
  const ids=new Set(nodes.map(n=>n.id));
  const arcs=edges(g).filter(x=>ids.has(x.source) && ids.has(x.target));
  const adjacent=new Map(nodes.map(n=>[n.id,new Set()]));
  for(const arc of arcs){adjacent.get(arc.source).add(arc.target);adjacent.get(arc.target).add(arc.source)}
  const ordered=[...nodes].sort((a,b)=>adjacent.get(b.id).size-adjacent.get(a.id).size);
  const depth=new Map(),columns=[];
  for(const n of ordered){
   if(depth.has(n.id))continue;
   const queue=[n.id];depth.set(n.id,0);
   for(let i=0;i<queue.length;i++){
    const root=queue[i];
    for(const id of adjacent.get(root))if(!depth.has(id)){depth.set(id,depth.get(root)+1);queue.push(id)}
   }
  }
  for(const n of ordered){const i=depth.get(n.id);(columns[i] ||= []).push(n)}
  const width=Math.max(230,columns.length*210),height=Math.max(110,Math.max(...columns.map(c=>c.length))*86+30);
  const pos=new Map(),tip="cb-arrow-"+(++diagramId);
  columns.forEach((col,i)=>col.forEach((n,j)=>pos.set(n.id,[100+i*210,(j+1)*height/(col.length+1)])));
  const paths=arcs.map((arc,i)=>{
   const [x,y]=pos.get(arc.source),[bx,by]=pos.get(arc.target),sign=bx<x?-1:1;
   const ax=x+68*sign,tx=bx===x?bx+71:bx-72*sign,mid=(ax+tx)/2+(bx===x?38:0);
   const key=e(relation(arc));
   const editorial=text(arc.provenance || arc.basis).includes("편집");
   return '<g><title>'+key+' · '+e(arc.provenance || arc.basis || "")+'</title><path d="M '+ax+' '+y+' C '+mid+' '+(y-10)+' '+mid+' '+(by-10)+' '+tx+' '+by+'" fill="none" stroke="'+(editorial?'#977043':'#40745d')+'" '+(editorial?'stroke-dasharray="5 4" ':'')+'stroke-width="1.8" marker-end="url(#'+tip+')"/><text x="'+mid+'" y="'+((y+by)/2-9-(i%2)*3)+'" text-anchor="middle" fill="#365548" font-size="10" stroke="#f6f9f7" stroke-width="4" paint-order="stroke">'+e(relation(arc).slice(0,10))+'</text></g>';
  }).join("");
  const boxes=nodes.map(n=>{
   const [x,y]=pos.get(n.id),name=text(n.label || n.name || n.id);
   return '<g><title>'+e(name)+'</title><rect x="'+(x-68)+'" y="'+(y-23)+'" width="136" height="46" rx="7" fill="white" stroke="#719681"/><text x="'+x+'" y="'+(y-3)+'" text-anchor="middle" fill="#557164" font-size="10">'+e(n.type)+'</text><text x="'+x+'" y="'+(y+13)+'" text-anchor="middle" fill="#153d30" font-size="12">'+e(name.length>11?name.slice(0,10)+"…":name)+'</text></g>';
  }).join("");
  return '<div class="cb-figure" tabindex="0" aria-label="관계도 스크롤"><svg role="img" aria-label="주체와 관계 방향. 아래 관계별 근거를 펼쳐 확인할 수 있습니다." width="'+width+'" height="'+height+'" viewBox="0 0 '+width+' '+height+'"><defs><marker id="'+tip+'" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 Z" fill="#54816b"/></marker></defs>'+paths+boxes+'</svg></div>';
 }
 function graph(g) {
  const names=labels(g);
  const rows=edges(g).map(edge=>{
   const sources=(edge.sources || []).map(sourceLine).filter(Boolean);
   if (edge.url || edge.anchor || edge.published || edge.available) sources.unshift(sourceLine(edge));
   return '<li><b>'+e(names.get(edge.source)||edge.source)+' → '+e(relation(edge))+' → '+e(names.get(edge.target)||edge.target)+'</b>'+
    (edge.quote ? (edge.provenance?.includes("근거 요지") ? '<p>근거 요지 · '+e(edge.quote)+'</p>' : '<blockquote>'+e(edge.quote)+'</blockquote>') : "")+
    '<small class="cb-meta">'+[e(edge.occurred_at? "거래 "+edge.occurred_at : ""),e(edge.assertion_subject),e(edge.stage),e(edge.basis),...sources].filter(Boolean).join(" · ")+'</small></li>';
  }).join("");
  const editorial=edges(g).some(x=>text(x.provenance || x.basis).includes("편집"));
  return '<div class="cb-graph">'+diagram(g)+(editorial?'<p class="cb-meta">점선은 편집 카드에 기재된 언급이나 경로입니다. 원문 대조 여부는 관계별 근거에서 확인할 수 있습니다.</p>':'')+(rows?'<details><summary>관계별 근거 '+edges(g).length+'건</summary><ol>'+rows+'</ol></details>':'<p class="cb-meta">연결을 확인할 공개 근거가 없습니다.</p>')+'</div>';
 }
 function comparison(a,b) {
  const relations=g=>new Set(edges(g).map(x=>x.relation || x.predicate).filter(Boolean));
  const one=relations(a),two=relations(b),common=[...one].filter(x=>two.has(x));
  return '<p class="cb-meta">양쪽에 같은 이름으로 기록된 관계 유형 · '+(common.length?e(common.map(x=>relation({relation:x}))):"없음")+'</p>'+
   '<div class="cb-pair">'+[a,b].map(c=>'<section><h4>'+e(c.title || c.id || c.receipt)+'</h4>'+graph(c)+'</section>').join("")+'</div>';
 }
 function fields(entries) {
  return '<dl class="cb-fieldlist">'+entries.filter(([,v])=>text(v)).map(([k,v])=>'<dt>'+e(k)+'</dt><dd>'+e(v)+'</dd>').join("")+'</dl>';
 }
 function caseBody(c) {
  const gaps=c.gaps || [];
  const rows=c.clauses || [];
  const value=key=>c[key] || [...new Set(rows.filter(x=>x.field===key).map(x=>x.text))];
  const clauses=(c.clauses || []).map(v=>'<li>'+e(v.text)+' <small class="cb-meta">'+[v.available,v.basis].filter(Boolean).map(e).join(" · ")+'</small></li>').join("");
  const stages=(c.stages || []).map(v=>'<li>'+e(v.as_of || "절차일 미확인")+' · '+e(v.stage)+' <small class="cb-meta">근거 사용 가능일 '+e(v.available)+'</small></li>').join("");
  const searches=(c.investigation?.searches || []).map(s=>"<li>"+e(s.query)+"<br>"+e(s.result)+"</li>").join("");
  return '<section class="cb-card"><div>'+tag(c.category)+' '+tag(c.investigation?.status)+' '+tag(c.stage)+'</div><h2>'+e(c.title)+'</h2><p class="cb-meta">'+e([c.id,c.period,c.available].filter(Boolean))+'</p>'+
   fields([["카드 번호",c.card_ids],["회사",value("companies")],["인물",value("people")],["구조",value("mechanism")],["자료에 기재된 경로",value("flow")],["금액",value("amount")],["금액의 의미",value("amount_meaning")],["조사 가설",value("hypothesis")],["근거 범위",c.coverage ? `관계 ${c.coverage.edges}건 중 원문 대조 ${c.coverage.reviewed_edges}건` : ""]])+
   '<h3>사건 관계도</h3>'+graph(c)+
   (stages?'<details><summary>날짜별 절차와 자료 상태</summary><ol>'+stages+'</ol></details>':'')+
   '<div class="cb-gaps"><h3>근거 공백</h3>'+(list(gaps) || '<p>이 자료에 별도로 기재된 공백이 없습니다.</p>')+(c.limitations?'<p>'+e(c.limitations)+'</p>':'')+'</div>'+
   (searches?'<details><summary>추가 원문·후속 결과 조사</summary><ol>'+searches+'</ol></details>':'')+
   (clauses?'<details><summary>자료별 기록 '+c.clauses.length+'건</summary><ol>'+clauses+'</ol></details>':'')+
   '<h3>출처</h3>'+((c.sources || []).length?'<ol>'+c.sources.map(s=>'<li>'+sourceLine(s)+'</li>').join("")+'</ol>':'<p>원문 출처를 추가로 확보해야 합니다.</p>')+'</section>';
 }
 function snapshot(record, day) {
  if (!day) return record.latest;
  return record.versions.filter(([d])=>d<=day).at(-1)?.[1] || null;
 }
 async function start() {
  const $=id=>document.getElementById(id);
  const archive=$("case-archive");
  if (!archive)return;
  const raw=Uint8Array.from(atob(archive.textContent.trim()),c=>c.charCodeAt(0));
  const json=await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
  const records=json.cases, index=new Map(records.map(c=>[c.id,c]));
  const fromHash=new URLSearchParams(location.hash.slice(1)),card=fromHash.get("case");
  let selected=records.find(r=>r.id===card || r.latest.card_ids?.includes(card))?.id || "",other="",secondDay="";
  const input=$("cb-search"),cat=$("cb-category"),day=$("cb-day"),results=$("cb-list"),detail=$("cb-detail");
  day.max=json.as_of;day.value=fromHash.get("as_of") || "";
  $("cb-snapshot").textContent="공개 자료 수록 기준 "+json.as_of;
  const searchText=new WeakMap();
  function query(c) {
   if(!searchText.has(c))searchText.set(c,JSON.stringify(c).normalize("NFKC").toLocaleLowerCase("ko"));
   return searchText.get(c);
  }
  function renderList(){
   const cases=records.map(r=>snapshot(r,day.value)).filter(Boolean);
   const groups=[...new Set(cases.map(c=>c.category).filter(Boolean))].sort();
   const prev=cat.value;
   cat.innerHTML='<option value="">전체 분류</option>'+groups.map(c=>'<option>'+e(c)+'</option>').join("");
   cat.value=groups.includes(prev)?prev:"";
   const words=input.value.trim().normalize("NFKC").toLocaleLowerCase("ko").split(/\s+/).filter(Boolean);
   const filtered=cases.filter(c=>(!cat.value || text(c.category)===cat.value) && words.every(w=>query(c).includes(w)));
   if(!filtered.some(c=>c.id===selected))selected=filtered[0]?.id || "";
   $("cb-status").textContent="표시 "+filtered.length+"건 / 기준일 자료 "+cases.length+"건";
   results.innerHTML=filtered.map(c=>'<button type="button" data-case="'+e(c.id)+'" aria-current="'+(c.id===selected)+'"><small>'+e([c.id,c.category,c.investigation?.status])+'</small>'+e(c.title)+'</button>').join("");
   renderDetail();
  }
  function renderDetail(){
   const c=selected && snapshot(index.get(selected),day.value);
   if(!c){detail.innerHTML='<p class="cb-card">찾으시는 사건이 없습니다. 검색어 또는 자료 기준일을 변경하세요.</p>';return}
   const options=records.map(r=>snapshot(r,secondDay || day.value)).filter(Boolean);
   if(!options.some(c=>c.id===other))other="";
   const select='<div class="cb-compare-select"><label>비교할 사건<select id="cb-other"><option value="">사건 선택</option>'+options.map(v=>'<option value="'+e(v.id)+'" '+(other===v.id?"selected":"")+'>'+e(v.id+' · '+v.title)+'</option>').join("")+'</select></label><label>비교 자료 기준일<input type="date" id="cb-second-day" max="'+e(json.as_of)+'" value="'+e(secondDay)+'"></label></div>';
   detail.innerHTML=caseBody(c)+'<section class="cb-card"><h3>사건 관계도 비교</h3>'+select+(other?comparison(c,snapshot(index.get(other),secondDay || day.value)):"")+'</section>';
  }
  results.addEventListener("click",event=>{
   const item=event.target.closest("button[data-case]");if(!item)return;selected=item.dataset.case;
   for(const b of results.children)b.setAttribute("aria-current",String(b===item));renderDetail();
  });
  input.addEventListener("input",renderList);cat.addEventListener("change",renderList);day.addEventListener("change",renderList);
  $("cb-reset").addEventListener("click",()=>{day.value="";renderList()});
  detail.addEventListener("change",event=>{
   if(event.target.id==="cb-other"){other=event.target.value;renderDetail()}
   if(event.target.id==="cb-second-day"){secondDay=event.target.value;renderDetail()}
  });
  renderList();
 }
 return {graph,comparison,fields,sourceLine,caseBody,relation,start};
})();
if (document.getElementById("case-archive")) Casebook.start().catch(error=>{
 document.getElementById("cb-status").textContent="사건 파일을 열 수 없습니다. 최신 브라우저에서 다시 열어주세요. "+error.message;
});
