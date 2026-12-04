async function flowTable(){
 const net=await api("entities/"+u(state.subject)+"/network?public_cutoff="+state.day+"&snapshot_mode="+state.mode);
 const names=new Map(net.nodes.map(n=>[n.id,n.name]));
 const financial=new Set(["cb","bw","rights","loan","sale","calloption","crypto","asset","exchange","merger","redeem","refix","amend","equity","출자"]);
 const es=net.edges.filter(e=>financial.has(e.kind)||e.amount!=null||e.pct!=null||e.shares!=null||e.price!=null);
 return panel("선택 주체의 자금·권리 거래",table(["기록일","보내는 쪽 / 연결 시작","받는 쪽 / 연결 끝","거래·단위","금액","수량·비율·단가"],es.map(e=>[
 esc(e.day),btn("focus",e.src,names.get(e.src)),btn("focus",e.dst,names.get(e.dst)),btn("span",e.span,e.label),esc(amount(e.amount)),
 [e.shares==null?"":number(e.shares)+"주",e.pct==null?"":number(e.pct,5)+"%",e.price==null?"":number(e.price)+"원"].filter(Boolean).join(" · ")||"—"
 ])),`<small>전체 ${es.length}건 · 원자료 연결 방향</small>`);
}
async function fullProfile(id,offset=0){
 const params="public_cutoff="+state.day+"&snapshot_mode="+state.mode;
 const [net,history]=await Promise.all([api("entities/"+u(id)+"/network?"+params),api("entities/"+u(id)+"/history?"+params+"&offset="+offset)]);
 const n=net.nodes.find(v=>v.id===id);
 dialog(n.name+" · 전체 이력",`<span class="tag">${esc(types[n.type]||n.type)}</span><p class="section">${esc(n.summary||"")}</p><p>${esc(n.notes||"")}</p><h3 class="section">연대기 · ${net.total_edges}건</h3>${table(["날짜","사건·거래","근거 상태"],net.edges.map(e=>[esc(e.day),btn("span",e.span,e.label),esc(e.status)]))}<h3 class="section">이름·별칭·식별자 관련 근거 · ${number(history.total)}건</h3><p>${esc(history.identity_status)}</p>${history.sources.map(r=>record(r)).join("")}<div class="paging">${offset?btn("profilepage",JSON.stringify([id,Math.max(0,offset-60)]),"이전"):""}${offset+60<history.total?btn("profilepage",JSON.stringify([id,offset+60]),"다음"):""}</div>`);
}


function flagDetail(c){
 return '<p>'+esc(c.detail)+'</p><h3 class="section">지지 근거</h3>'+c.evidence.map((k,i)=>btn("span",k,"근거 "+(i+1),"light")).join(" ")+
 '<h3 class="section">반증·비교 자료</h3>'+(c.counter.map((k,i)=>btn("span",k,"비교 근거 "+(i+1),"light")).join(" ")||"검토 대기")+
 '<p class="callout section">'+esc(c.gap)+'</p>';
}
async function findingsView(){
 const cards=await api("findings?subject="+u(state.subject)+"&public_cutoff="+state.day);
 return cards.length?panel("추가 검토 항목",cards.map(c=>'<div class="record">'+btn("flag",c.id,c.title)+'<p>'+esc(c.gap)+'</p></div>').join("")):"";
}

async function showDiff(before,after,offset){
 const x=await api("comparison?before="+u(before)+"&after="+u(after)+"&offset="+offset);
 const cell=r=>r?btn("span",r.id,r.anchor)+"<p>"+esc(r.body)+"</p>":"—";
 dialog("원문 변경 구간 · "+x.total+"행",table(["앞 문서","뒤 문서"],x.rows.map(r=>[cell(r.before),cell(r.after)]))+
 '<div class="paging">'+(offset?btn("diffpage",JSON.stringify([before,after,Math.max(0,offset-60)]),"이전"):"")+
 (offset+60<x.total?btn("diffpage",JSON.stringify([before,after,offset+60]),"다음"):"")+'</div>');
}
