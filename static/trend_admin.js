/* TREND-UPGRADE-2 admin panel: discovery candidates, LLM verdicts (admin only), gates, decisions, LLM usage and the
   auto-approval mode. Reads are GET; every action needs a handler name and reason and is audited server-side. */
(() => {
  const panel=document.querySelector('#trend-admin');if(!panel)return;
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=text;if(cls)n.className=cls;return n;};
  const api=async(path,body)=>{
    const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await response.json().catch(()=>({error:'응답 형식 오류'}));if(!response.ok)throw Error(data.error||'요청 실패');return data;
  };
  const when=v=>v?new Date(v).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})+' KST':'—';
  const num=v=>v===null||v===undefined?'—':Math.round(Number(v)*10)/10;
  const STATES=['PROVISIONAL_TRACKING','PENDING_APPROVAL','WATCHLIST','LLM_PENDING','NLP_FILTERED','AUTO_APPROVED','MANUALLY_APPROVED','TRACKING','MERGED','REJECTED','DORMANT','REACTIVATED'];
  const LABEL={NLP_FILTERED:'규칙 통과',LLM_PENDING:'LLM 대기',LLM_VALIDATED:'LLM 판별됨',PROVISIONAL_TRACKING:'임시 추적',WATCHLIST:'관찰',PENDING_APPROVAL:'승인 조건 충족(섀도)',
    AUTO_APPROVED:'자동 승인',MANUALLY_APPROVED:'수동 승인',TRACKING:'정식 추적',REJECTED:'제외',MERGED:'기존 음식에 병합',DORMANT:'휴면',REACTIVATED:'재활성'};
  const heading=el('h2','유행 후보 자동 판별·승인');
  const notice=el('p','','note'),modeBox=el('div'),llmBox=el('div'),gateBox=el('details'),toolbar=el('div','','tools'),list=el('div'),decisions=el('details'),workerBox=el('p','','note');
  const message=el('p');message.setAttribute('role','status');message.setAttribute('aria-live','polite');
  const who=el('input');who.placeholder='처리자(예: admin)';who.maxLength=100;who.id='trend-actor';
  const filter=el('select');filter.id='trend-filter';filter.append(new Option('열린 후보 전체',''));STATES.forEach(s=>filter.append(new Option(LABEL[s]||s,s)));
  const reload=el('button','새로고침');reload.type='button';
  const whoLabel=el('label','처리자 ');whoLabel.append(who);const filterLabel=el('label','상태 ');filterLabel.append(filter);
  toolbar.append(filterLabel,whoLabel,reload);
  panel.append(heading,notice,modeBox,llmBox,gateBox,workerBox,toolbar,message,list,decisions);
  const dialog=el('dialog');dialog.id='trend-dialog';const dHead=el('div','','detail-head'),dTitle=el('h2'),dClose=el('button','닫기'),dBody=el('div');
  dClose.type='button';dClose.onclick=()=>dialog.close();dHead.append(dTitle,dClose);dialog.append(dHead,dBody);panel.append(dialog);
  const actor=()=>{const v=who.value.trim();if(!v){who.focus();throw Error('처리자를 입력하세요.');}return v;};
  const ask=label=>{const r=prompt(label+' 사유를 입력하세요');if(!r||!r.trim())throw Error('사유가 필요합니다.');return r.trim();};

  function renderMode(o){
    const m=o.mode;notice.textContent=o.terms_notice;
    modeBox.replaceChildren(el('p',`자동 승인 설정 ${m.setting} · 실제 동작 ${m.effective}${m.note?' · '+m.note:''} · 서버 AUTO_APPROVAL_ENABLED ${m.auto_approval_enabled_env?'켜짐':'꺼짐'}`));
    const sel=el('select');sel.id='trend-mode';['OFF','SHADOW','LIMITED','ON'].forEach(x=>sel.append(new Option(x,x,false,x===m.setting)));
    const save=el('button','모드 변경');save.type='button';
    save.onclick=async()=>{save.disabled=true;try{const value={mode:sel.value};await api('/api/trend-admin/setting',{actor_ref:actor(),reason:ask('모드 변경'),key:'auto_approval',value});message.textContent='모드를 '+sel.value+'(으)로 바꿨습니다.';await render();}catch(e){message.textContent=e.message;}finally{save.disabled=false;}};
    const row=el('div','','tools');const lab=el('label','자동 승인 모드 ');lab.append(sel);row.append(lab,save);
    row.append(el('span',' OFF=판정만 · SHADOW=승인 조건 충족만 기록 · LIMITED=여유 기준·일일 상한 · ON=조건 충족 시 승인(환경변수 두 개 모두 필요)','note'));
    modeBox.append(row);
    modeBox.append(el('p','상태별 후보: '+Object.entries(o.states||{}).map(([k,v])=>(LABEL[k]||k)+' '+v).join(' · ')));
  }
  function renderLlm(o){
    const l=o.llm,u=l.usage||{};
    llmBox.replaceChildren(el('p',`LLM ${l.enabled?'사용':'꺼짐'} · ${l.provider} · 기본 ${l.primary_model} · 대체 ${l.fallback_model} · 키 ${l.key_configured?'설정됨':'없음'} · 온도 ${l.temperature} · 분당 ${u.last_minute??0}/${l.max_rpm} · 오늘 ${u.requests_today??0}/${l.daily_request_limit}${u.circuit_open?' · 차단기 열림(연속 실패)':''}${u.cooldown_until?' · 대기 '+when(u.cooldown_until):''}`));
    if(l.problems&&l.problems.length)llmBox.append(el('p','설정 문제: '+l.problems.join(', ')));
    Object.entries(u.by_model||{}).forEach(([model,s])=>llmBox.append(el('p',`${model} · 7일 호출 ${s.requests_7d} · 실패 ${s.failed_7d} (오류율 ${s.error_rate_7d===null?'—':Math.round(s.error_rate_7d*1000)/10+'%'}) · 평균 ${s.mean_latency_ms??'—'}ms · 입력 토큰 ${s.prompt_tokens_7d} · 출력 토큰 ${s.completion_tokens_7d} · 오늘 ${s.requests_today}`,'note')));
    gateBox.replaceChildren(el('summary','자동 승인 조건·재평가 주기 보기'),el('pre',JSON.stringify({gates:o.gates,llm:o.llm_settings,review_hours:o.review_hours},null,2)));
    decisions.replaceChildren(el('summary',`최근 결정 ${o.decisions.length}건`));
    o.decisions.forEach(d=>decisions.append(el('p',`${when(d.decided_at)} · ${d.stage} · ${d.outcome} · ${d.status}${d.food_id?' · '+d.food_id:''}${d.actor_ref?' · '+d.actor_ref:''}${d.error?' · 오류 '+d.error:''}`)));
  }
  async function renderWorker(){
    try{const w=await api('/api/trend-admin/worker');
      if(w.status==='NO_STATUS_FILE'){workerBox.textContent='유행 워커 상태 파일이 아직 없습니다.';return;}
      const steps=Object.entries(w.steps||{}).map(([k,v])=>`${k} 성공 ${when(v.last_ok_at)}${v.errors?' · 오류 '+v.errors+'회':''}${v.last_error?' ('+v.last_error+')':''}`).join(' / ');
      workerBox.textContent=`유행 워커 갱신 ${when(w.at)} · 언론 RSS 수집 ${w.collect_enabled?'켜짐':'꺼짐(GCP만 수집)'} · ${steps}`;}
    catch(e){workerBox.textContent='유행 워커 상태: '+e.message;}
  }
  function card(t){
    const c=el('article','','food-card');c.dataset.termId=t.term_id;
    c.append(el('strong',`${t.surface_form}${t.canonical_name&&t.canonical_name!==t.surface_form?' → '+t.canonical_name:''} · ${LABEL[t.state]||t.state}`));
    c.append(el('p',`발견 점수 ${num(t.discovery_score)} · 규칙 확신 ${num(t.food_confidence)} · LLM ${t.llm_entity_type||'미판정'} ${t.llm_food_confidence!==null&&t.llm_food_confidence!==undefined?num(t.llm_food_confidence):''} · 맥락 ${t.trend_context||'—'} · 광고 위험 ${t.ad_risk||'—'}`));
    c.append(el('p',`마지막 근거 ${when(t.last_seen_at)} · 다음 재평가 ${when(t.next_review_at)}${t.provisional_since?' · 임시 추적 시작 '+when(t.provisional_since):''}${t.food_id?' · 음식 '+t.food_id:''}${t.alias_of_food_id?' · 병합 대상 '+t.alias_of_food_id:''}`));
    if(t.gates_failed&&t.gates_failed.length)c.append(el('p','미충족 조건: '+t.gates_failed.join(', ')+' ('+when(t.gates_checked_at)+')','note'));
    const open=el('button','상세');open.type='button';open.onclick=()=>detail(t.term_id).catch(e=>{message.textContent=e.message;});c.append(open);
    return c;
  }
  async function act(action,body,label){
    const data=await api('/api/trend-admin/'+action,Object.assign({actor_ref:actor(),reason:ask(label)},body));
    message.textContent=label+' 완료';return data;
  }
  async function detail(id){
    const t=await api('/api/trend-admin/terms/'+encodeURIComponent(id));
    dTitle.textContent=`${t.surface_form} · ${LABEL[t.state]||t.state}`;dBody.replaceChildren();
    const j=(t.judgements||[])[0];
    if(j)dBody.append(el('p',`LLM 판정(${when(j.created_at)}) · ${j.valid?'유효':'무효 '+JSON.stringify(j.errors_json)} · ${j.decision||''} · ${j.entity_type||''} · 음식 확신 ${num(j.food_confidence)} · 대표명 ${j.canonical_name||'—'}${j.canonical_grounded?'':' (근거 없음→미사용)'} · 별칭 ${(j.aliases_json||[]).join(', ')||'없음'} · 맥락 ${j.trend_context||'—'} · 근거 ${(j.evidence_ids_json||[]).join(', ')}`),el('p','판정 사유: '+(j.reason||'—'),'note'));
    else dBody.append(el('p','LLM 판정 없음'));
    const tools=el('div','','tools');
    const button=(label,fn)=>{const b=el('button',label);b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn();await detail(id);await render();}catch(e){message.textContent=e.message;}finally{b.disabled=false;}};tools.append(b);};
    const rev={expected_revision:t.revision,term_id:t.term_id};
    if(!['AUTO_APPROVED','MANUALLY_APPROVED','TRACKING','MERGED'].includes(t.state))button('수동 승인',()=>act('approve',rev,'수동 승인'));
    if(!['AUTO_APPROVED','MANUALLY_APPROVED','TRACKING','REJECTED'].includes(t.state))button('제외',()=>act('reject',rev,'제외'));
    if(['AUTO_APPROVED','MANUALLY_APPROVED','TRACKING'].includes(t.state))button('승인 취소',()=>act('revoke',rev,'승인 취소'));
    if(t.state==='MERGED')button('병합 취소',()=>act('undo_merge',rev,'병합 취소'));
    if(!['AUTO_APPROVED','MANUALLY_APPROVED','TRACKING'].includes(t.state))button('LLM 재판정',()=>act('requeue',rev,'LLM 재판정'));
    const kind=el('select');['FOOD','FOOD_PRODUCT','INGREDIENT','BRAND','RESTAURANT','GENERAL_KEYWORD','PERSON','NON_FOOD'].forEach(x=>kind.append(new Option(x,x)));
    const canon=el('input');canon.placeholder='대표명(선택)';canon.maxLength=60;
    button('판정 수정',()=>act('override',Object.assign({entity_type:kind.value},canon.value.trim()?{canonical_name:canon.value.trim()}:{},rev),'판정 수정'));
    tools.append(kind,canon);dBody.append(tools);
    const ev=el('details');ev.append(el('summary',`근거 ${t.evidence.length}건(관리자 전용, 기사 제목은 보존 기간 동안만)`));
    t.evidence.forEach(e=>{const p=el('p',`${when(e.observed_at)} · ${e.source_code} · ${e.outlet||''} · ${e.title||'(제목 없음)'}${e.promo?' · 홍보성':''}`);ev.append(p);});
    const hist=el('details');hist.append(el('summary',`결정 ${t.decisions.length} · 이벤트 ${t.events.length} · 백필 작업 ${t.jobs.length}`),el('pre',JSON.stringify({decisions:t.decisions,events:t.events,jobs:t.jobs},null,2)));
    dBody.append(ev,hist);if(!dialog.open)dialog.showModal();
  }
  async function render(){
    const o=await api('/api/trend-admin/overview');renderMode(o);renderLlm(o);renderWorker();
    const q=filter.value?'?state='+encodeURIComponent(filter.value):'';
    const data=await api('/api/trend-admin/candidates'+q);list.replaceChildren();
    if(!data.items.length)list.append(el('p','표시할 후보가 없습니다.'));
    data.items.slice(0,100).forEach(t=>list.append(card(t)));
  }
  reload.onclick=()=>render().catch(e=>{message.textContent=e.message;});filter.onchange=reload.onclick;
  render().catch(e=>{message.textContent=e.message;});
})();
