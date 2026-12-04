"use strict";
const $=s=>document.querySelector(s), el=id=>document.getElementById(id);
const screen=el("screen"), modal=el("dialog");
const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const u=encodeURIComponent;
const state={tab:"warnings",subject:"C:377030",day:"",mode:"reconstructed",hops:1,drafts:false,kind:"",page:0,pair:"",limit:10,market:"목록",audit:"공백",offset:0,filter:"",instrument:"",net:null,status:{},question:"",answer:null,price:"2612",percent:"100"};
let renderId=0;
const types={person:"사람",listed:"상장사",private:"법인",fund:"조합·펀드",gov:"공공기관"};
const palette={person:"#a27c38",listed:"#147366",private:"#48709a",fund:"#755697",gov:"#70818b"};
const kinds={equity:"지분",cb:"전환사채",bw:"신주인수권부사채",rights:"증자·권리",loan:"대여",sale:"매매",control:"지배·임원",family:"가족",calloption:"콜옵션",crypto:"가상자산",asset:"자산",exchange:"교환",merger:"합병",lawsuit:"소송",indictment:"기소",sanction:"제재",tax:"세무",court:"재판",refix:"전환가 조정",amend:"정정",redeem:"상환·취득"};
const tabs={warnings:["경고","검증","근거가 확인된 시나리오와 후속 공시에서 달라진 판단을 확인합니다."],catalogue:["사례·스킬","조사 자료","실제 사건에서 도출한 조사 질문과 에이전트별 검증 방법을 확인합니다."],network:["관계 탐색","RELATION EXPLORER","공시와 조사 기록을 따라 사람, 회사, 자금의 연결을 확인합니다."],money:["자금·증권 원장","CAPITAL LEDGER","회차별 조건과 자금 구성을 원문까지 대조합니다."],market:["공시 수집","DISCLOSURE MONITOR","코스피·코스닥 신규 공시의 관계도와 분석 진행 상태를 확인합니다."],evidence:["자료·누락 대조","EVIDENCE REGISTER","입력 자료의 처리 내역, 원문과 아직 확인할 내용을 조회합니다."],ask:["근거 질의","RESEARCH DESK","공시와 기존 조사 기록에서 질문에 연결되는 근거를 찾습니다."]};
async function api(path,body){
 const options=body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch("/v1/"+path,options);if(!r.ok){let err=await r.text();try{err=JSON.parse(err).detail}catch{}throw Error(typeof err==="string"?err:"입력 내용을 확인하세요.")}return r.json();
}
function btn(act,id,label,cls="textbtn"){return `<button type="button" class="${cls}" data-act="${act}" data-id="${esc(id)}">${esc(label)}</button>`}
function opt(value,label,selected){return `<option value="${esc(value)}" ${value===selected?"selected":""}>${esc(label)}</option>`}
function safeLink(url,label){try{const target=new URL(url);if(!["http:","https:"].includes(target.protocol))return "";return `<a href="${esc(target.href)}" rel="noopener noreferrer" target="_blank">${esc(label)} ↗</a>`}catch{return ""}}
function table(headers,rs){return rs.length?`<div class="tablewrap"><table><thead><tr>${headers.map(x=>`<th>${esc(x)}</th>`).join("")}</tr></thead><tbody>${rs.map(c=>`<tr>${c.map(x=>`<td>${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`:'<p class="empty">표시할 기록이 없습니다.</p>'}
function panel(title,html,right=""){return `<section class="panel section"><div class="panelhead"><h2>${esc(title)}</h2>${right}</div>${html}</section>`}
function number(x,d=2){return x==null?"미공개":Number(x).toLocaleString("ko-KR",{maximumFractionDigits:d})}
function amount(x){return x==null?"미공개":(Math.abs(Number(x))>=100000000?number(Number(x)/100000000,6)+"억 원":number(x)+"원")}
function metrics(items){return `<div class="metrics">${items.map(([k,v])=>`<div class="metric"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>`}
function message(s){el("notice").textContent=s}
function dialog(title,html){el("dialogtitle").textContent=title;el("dialogbody").innerHTML=html;if(!modal.open)modal.showModal();modal.scrollTop=0}
function record(r,action="span"){return `<div class="record">${btn(action,r.id,r.title||r.label||r.id)} <small>${esc(r.anchor||r.published||"")}</small><p>${esc((r.body||r.detail||"").slice(0,330))}</p></div>`}
function pager(page,more,prev="prev",next="next"){return `<div class="paging"><button data-act="${prev}" ${page<=0?"disabled":""}>이전</button><span>${page+1}쪽</span><button data-act="${next}" ${!more?"disabled":""}>다음</button></div>`}
function controls(){return `<form id="entityform" class="toolbar"><label class="grow">주체 찾기<input name="term" placeholder="사람, 회사, 옛 사명 또는 종목코드" required></label><button class="primary">검색</button><label>기준일<input type="date" id="day" value="${esc(state.day)}" required></label><label>시점<select id="mode">${opt("reconstructed","현재 자료로 재구성",state.mode)+opt("public","당시 공개된 정보",state.mode)}</select></label></form>`}
async function focus(id){if(modal.open)modal.close();state.subject=id;state.hops=1;state.pair="";state.kind="";state.page=0;state.limit=10;state.instrument="";await render()}
function graph(net){
 const ids=new Map(net.nodes.map(n=>[n.id,n])), center=ids.get(net.root);
 const adj=new Map();for(const e of net.edges){for(const [a,b] of [[e.src,e.dst],[e.dst,e.src]]){if(!adj.has(a))adj.set(a,new Set());if(a!==b)adj.get(a).add(b)}}
 const depth=new Map([[center.id,0]]),queue=[center.id];for(let i=0;i<queue.length;i++){const a=queue[i];for(const b of adj.get(a)||[]){if(!depth.has(b)){depth.set(b,depth.get(a)+1);queue.push(b)}}}
 const direct=[...(adj.get(center.id)||[])].sort((a,b)=>(adj.get(b)?.size||0)-(adj.get(a)?.size||0));
 const rest=queue.filter(k=>k!==center.id&&!direct.includes(k));
 const diverse=[];for(const t of ["fund","person","listed","private","gov"]){const id=direct.find(k=>ids.get(k).type===t);if(id)diverse.push(id)}
 direct.splice(0,direct.length,...new Set([...diverse,...direct]));
 const slice=state.hops>1&&rest.length?Math.max(3,Math.floor(state.limit*.65)):state.limit;
 const pick=[...new Set([...direct.slice(0,slice),...rest.slice(0,state.limit-Math.min(direct.length,slice)),...direct])].slice(0,state.limit);
 const height=Math.max(330,Math.ceil(pick.length/2)*50+50),width=760;
 const pos=new Map([[center.id,[width/2,height/2]]]);
 for(let i=0;i<pick.length;i++){const right=i%2;const count=right?Math.floor(pick.length/2):Math.ceil(pick.length/2);pos.set(pick[i],[right?width-106:106,32+(height-64)*(count===1?.5:Math.floor(i/2)/(count-1))])}
 const visible=new Set(),lines=[];
 for(const e of net.edges){if(!pos.has(e.src)||!pos.has(e.dst)||e.src===e.dst)continue;const key=[e.src,e.dst].sort().join("|");if(visible.has(key))continue;visible.add(key);
 const [x,y]=pos.get(e.src),[x2,y2]=pos.get(e.dst);lines.push(`<g class="gedge" role="button" tabindex="0" data-act="pair" data-id="${esc(key)}"><title>${esc(ids.get(e.src).name)} ↔ ${esc(ids.get(e.dst).name)} 거래 보기</title><line x1="${x}" y1="${y}" x2="${x2}" y2="${y2}" stroke="transparent" stroke-width="13"/><line x1="${x}" y1="${y}" x2="${x2}" y2="${y2}" stroke="${key===state.pair?"#008c70":"#9dbdb6"}" stroke-width="2"/></g>`)}
 const boxes=[...pos].map(([id,[x,y]])=>{const n=ids.get(id),c=id===center.id,name=n.name.length>10?n.name.slice(0,10)+"…":n.name;return `<g class="gnode" role="button" tabindex="0" aria-label="${esc(n.name)} 이력" data-act="focus" data-id="${esc(id)}"><title>${esc(n.name)}</title><rect x="${x-86}" y="${y-20}" width="172" height="40" rx="7" fill="${c?"#164b49":"white"}" stroke="${c?"#164b49":"#baccc9"}"/><circle cx="${x-72}" cy="${y}" r="4.5" fill="${c?"#96e0c3":(palette[n.type]||"#526b75")}"/><text x="${x+2}" y="${y+5}" text-anchor="middle" font-size="14" font-weight="600" fill="${c?"white":"#233f4f"}">${esc(name)}</text></g>`}).join("");
 return `<div class="graph"><svg role="group" aria-label="${esc(center.name)} 관계 그래프" viewBox="0 0 ${width} ${height}" style="max-height:${Math.max(350,height)}px">${lines.join("")}${boxes}</svg></div><div class="legend">${Object.entries(types).map(([k,v])=>`<span><i style="background:${palette[k]}"></i>${v}</span>`).join("")}<span>표시 ${pos.size} / ${net.total_nodes}개 주체</span>${pos.size<net.total_nodes?btn("expand","","더 펼치기"):""}</div>`
}
function relationTable(net){
 const list=net.edges.filter(e=>(!state.kind||e.kind===state.kind)&&(!state.pair||[e.src,e.dst].sort().join("|")===state.pair));
 const names=new Map(net.nodes.map(n=>[n.id,n.name]));const page=state.page;
 return panel("관계·거래 내역",table(["날짜","구분","관계·거래","연결 주체","금액","근거"],list.slice(page*20,page*20+20).map(e=>[esc(e.day),esc(kinds[e.kind]||e.kind),btn("span",e.span,e.label),btn("focus",e.src,names.get(e.src))+" → "+btn("focus",e.dst,names.get(e.dst)),`<span class="num">${esc(amount(e.amount))}</span>`,esc(e.status)]))+pager(page,(page+1)*20<list.length),`<div class="wrap"><small>${number(list.length)}건</small>${state.pair?btn("pair","","연결 필터 해제"):""}<select id="kind" aria-label="거래 종류">${opt("","모든 종류",state.kind)}${[...new Set(net.edges.map(e=>e.kind))].sort().map(k=>opt(k,kinds[k]||k,state.kind)).join("")}</select></div>`);
}
async function networkPage(){
 const net=await api(`entities/${u(state.subject)}/network?public_cutoff=${state.day}&snapshot_mode=${state.mode}&hops=${state.hops}&include_drafts=${state.drafts}`);
 state.net=net;const n=net.nodes.find(r=>r.id===net.root),a=n.aliases||[];
 const side=`<aside class="panel inspector"><span class="tag">${esc(types[n.type]||n.type)}</span><h2>${esc(n.name)}</h2><p>${esc(n.summary||"공시 목록에 등록된 주체")}</p><div class="line"><span>식별자</span><b>${esc(n.id)}</b></div><div class="line"><span>옛 명칭·별칭</span><b>${esc(a.join(", ")||"기록 없음")}</b></div><div class="line"><span>기존 기록 기간</span><b>${esc(n.firstYear||"미상")} – ${esc(n.lastYear||"미상")}</b></div>${btn("profile",n.id,"전체 공개 이력 열기 ↗","light")} ${btn("investigate",n.id,"공시 조사 접수","light")}</aside>`;
 return controls()+metrics([["선택한 주체",n.name],["연결된 주체",number(net.total_nodes-1)],["관계·거래 기록",number(net.total_edges)],["조회 기준일",state.day.replaceAll("-",".")]])+`<div class="workspace"><div class="panel"><div class="panelhead"><h2>${esc(n.name)} 관계망</h2><div class="chips"><label><input type="checkbox" id="drafts" ${state.drafts?"checked":""}> 작업본 포함</label>${[1,2,3].map(i=>btn("hops",i,i+"단계",i===state.hops?"on":"")).join("")}</div></div>${graph(net)}</div>${side}</div>`+relationTable(net);
}
function lineMoney(x){return `<button class="moneyline" data-act="span" data-id="${esc(x.span)}"><span>${esc(x.label)}</span><strong>${amount(x.value)} ↗</strong></button>`}
async function moneyPage(){
 const instruments=await api("instruments?subject="+u(state.subject));
 const selected=state.instrument||(state.subject==="C:377030"?"C:377030:CB6":instruments[0]?.instrument);
 if(!selected)return controls()+panel("증권 원장",'<p class="empty">이 주체에 회차까지 식별된 증권이 없습니다.</p>')+await flowTable();
 state.instrument=selected;
 const data=await api(`instruments/${u(selected)}/ledger?public_cutoff=${state.day}&snapshot_mode=${state.mode}`);
 let top=controls()+`<div class="toolbar"><label>발행 주체 · 회차<select id="instrument">${instruments.map(x=>opt(x.instrument,x.instrument+" · 기록 "+x.n+"건",selected)).join("")}</select></label></div>`;
 if(data.plan){
 const c=await api("scenario?price="+u(state.price)+"&percent="+u(state.percent));
 top+=`<div class="cols"><section class="panel pad"><span class="tag">2026.04.28 발행계획</span><h2>비트맥스 제6회 전환사채</h2>${lineMoney(c.face)}<div class="progress" aria-label="납입 구성 비율">${c.legs.map(l=>`<span style="width:${100*Number(l.value)/Number(c.face.value)}%"></span>`).join("")}</div>${c.legs.map(lineMoney).join("")}${lineMoney(c.redemption)}${lineMoney(c.cancel)}<p class="callout">두 현금 거래가 계획대로 이행될 경우 수수료 전 순현금 ${amount(c.net)}. 실제 이행과 잔액은 별도 대조 대상입니다.</p></section><section class="panel pad"><span class="tag">가정 계산</span><h2>전환·희석 시나리오</h2><form id="scenarioform" class="scenario section"><label class="field">전환가 (원)<input name="price" type="number" min=".00000001" step="any" required value="${esc(state.price)}"></label><label class="field">행사 비율 (%)<input name="percent" type="number" min="0" max="100" step="any" required value="${esc(state.percent)}"></label><button class="primary">계산</button></form><div class="record"><small>이론상 전환 주식수 · 단주 처리 전</small><div class="big">${number(c.shares)}주</div></div><div class="record"><small>전환 후 전체 주식 중 신규 주식 비율</small><div class="big">${number(c.post_pct)}%</div></div>${btn("span",c.base.span,"기발행 "+number(c.base.value)+"주")} · ${btn("span",c.reported.span,"공시 전환가능 "+number(c.reported.value)+"주")}<p class="section muted">후속 정정 ${btn("filing",c.latest_receipt,c.latest_receipt)} · 현재 조건 확인 필요</p></section></div>`;
 }
 return top+panel("회차별 사건",table(["날짜","거래·조건","금액","근거 상태"],data.events.map(e=>[esc(e.day),btn("span",e.span,e.label),amount(e.amount),esc(e.status)]))+`<p class="splitnote">잔액 상태 · ${esc(data.balance_status)}</p>`,
 data.events.length>=2?btn("compare",selected,"두 기록 비교 ↗"):"")+await findingsView()+await flowTable();
}
async function render(){
 const id=++renderId;el("screen").setAttribute("aria-busy","true");message("");const [title,kicker,desc]=tabs[state.tab];
 el("heading").textContent=el("crumb").textContent=title;el("kicker").textContent=kicker;el("desc").textContent=desc;
 for(const n of document.querySelectorAll("[data-tab]"))n.classList.toggle("active",n.dataset.tab===state.tab);
 try{
 const page=await ({warnings:warningsPage,catalogue:cataloguePage,network:networkPage,money:moneyPage,market:marketPage,evidence:evidencePage,ask:askPage}[state.tab])();
 if(id===renderId)screen.innerHTML=page;
 }catch(e){if(id===renderId)message(e.message)}finally{if(id===renderId)screen.setAttribute("aria-busy","false")}
}

