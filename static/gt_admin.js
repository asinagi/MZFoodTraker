/* GT-PIPELINE-1 admin panel: the Google Trends Explore pipeline (food_trends/gt_*). Reads are GET /api/gt/*; the actions
   (load imported CSVs now, close a checked circuit, submit or dismiss a related-query suggestion) are POST with the admin
   token (admin.js). Nothing here makes a request to Google. An automated adapter shows "연결됨" only when the server's
   permission check would let a request through; otherwise it shows why it is refused. */
(() => {
  const panel=document.querySelector('#gt-admin');if(!panel)return;
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=String(text);if(cls)n.className=cls;return n;};
  const api=async(path,body)=>{
    const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await response.json().catch(()=>({error:'응답 형식 오류'}));if(!response.ok)throw Error(data.error||'요청 실패');return data;
  };
  const when=v=>v?new Date(String(v).replace(' ','T')+(/[zZ+]|[+-]\d\d:?\d\d$/.test(String(v))?'':'Z')).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})+' KST':'—';
  const KIND={TIME_SERIES:'관심도 변화',GEO:'지역',RELATED_QUERIES:'관련 검색어',RELATED_TOPICS:'관련 주제'};
  const METHOD={MANUAL_CSV:'수동 CSV',OFFICIAL_API:'공식 API',TRENDSPYG_HTTP:'trendspyg 방식',DIRECT_HTTP:'직접 HTTP',BROWSER:'브라우저'};
  const JOB={NEW_FOOD_BACKFILL:'신규 음식 과거 확보',INCREMENTAL:'최근 갱신',LONG_TERM:'장기',COMPARISON:'그룹 비교',RELATED:'관련 검색어',REGION:'지역',CANDIDATE_CHECK:'후보 검색어 확인'};
  const STATUS={QUEUED:'대기',WAITING_PROVIDER:'제공처 대기',RUNNING:'실행 중',SUCCEEDED:'완료',FAILED:'실패',BLOCKED:'차단',CANCELLED:'취소'};
  const POLICY={ACTIVE:'허용',BLOCKED_POLICY:'금지(정책)',NOT_CONFIGURED:'미설정(승인 필요)',UNCLEAR:'불명확'};
  const table=(head,rows)=>{const t=el('table'),h=el('tr');head.forEach(x=>h.append(el('th',x)));const th=el('thead');th.append(h);const b=el('tbody');
    rows.forEach(r=>{const tr=el('tr');r.forEach(c=>{const td=el('td');if(c instanceof Node)td.append(c);else td.textContent=c??'—';tr.append(td);});b.append(tr);});t.append(th,b);
    const w=el('div','','table-wrap');w.append(t);return w;};
  const message=el('p');message.setAttribute('role','status');message.setAttribute('aria-live','polite');
  const say=(text,bad)=>{message.textContent=text;message.className=bad?'error':'note';};
  const ask=label=>{const r=prompt(label);if(!r||!r.trim())throw Error('확인 내용(사유)이 필요합니다.');return r.trim();};
  const statusBox=el('div'),loadsBox=el('details'),coverageBox=el('details'),jobsBox=el('details'),eventsBox=el('details'),suggestBox=el('details');
  const sync=el('button','가져온 CSV 지금 반영');sync.type='button';
  const reload=el('button','새로고침');reload.type='button';
  const tools=el('div','','tools');tools.append(sync,reload);
  const dialog=el('dialog');dialog.id='gt-dialog';const dHead=el('div','','detail-head'),dTitle=el('h2'),dClose=el('button','닫기'),dBody=el('div');
  dClose.type='button';dClose.onclick=()=>dialog.close();dHead.append(dTitle,dClose);dialog.append(dHead,dBody);
  panel.replaceChildren(el('h2','Google 트렌드 수집 파이프라인'),
    el('p','Explore 자료를 공통 모델로 저장하고 분석 API에 넘깁니다. 자동 수집 어댑터는 정책 허용·환경 스위치·구현·회로 닫힘·일일 한도·robots.txt 확인을 모두 통과해야만 요청하며, 지금은 운영자가 가져온 CSV만 들어옵니다. 429·CAPTCHA·차단·인증 요구를 만나면 회로를 열고 멈추며 우회하지 않습니다.','note'),
    tools,message,statusBox,loadsBox,coverageBox,jobsBox,eventsBox,suggestBox,dialog);

  const batchLink=id=>{if(!id)return '—';const a=el('a',id);a.href='#';a.onclick=e=>{e.preventDefault();openBatch(id);};return a;};

  function renderStatus(s){
    const head=el('p',`스키마 ${s.schema_ready?'준비됨 v'+s.schema_version:'없음(관리자가 gt_store --migrate 실행 필요)'} · 작업 스케줄러 ${s.jobs_enabled?'켜짐':'꺼짐(GT_JOBS_ENABLED)'} · 분석에 쓰는 방식 ${s.active_methods.map(m=>METHOD[m]||m).join(', ')}`);
    const rows=s.adapters.map(a=>{
      const state=el('strong',a.connected?'연결됨':a.automated?'연결 안 됨':'수동(자동 요청 없음)');
      const why=el('div',a.refusal?a.refusal.message:a.automated?'':'운영자가 내려받아 올린 파일만 받습니다.','note');
      const cell=el('div');cell.append(state,why);
      let circuit=el('span',a.circuit==='OPEN'?`열림 · ${a.circuit_reason||''} · ${when(a.circuit_opened_at)}`:'닫힘');
      if(a.circuit==='OPEN'){const c=el('div');const b=el('button','확인 후 닫기');b.type='button';
        b.onclick=async()=>{try{const reason=ask(`${a.name} 회로를 닫는 이유(차단·429가 풀렸는지 확인한 내용)를 입력하세요`);await api('/api/gt/circuit',{adapter:a.adapter,reason});say('회로를 닫았습니다.');refresh();}catch(e){say(e.message,true);}};
        c.append(circuit,b);circuit=c;}
      const policy=el('div');policy.append(el('span',POLICY[a.policy_status]||a.policy_status),el('div',a.policy_evidence||'','note'));
      return [a.name,METHOD[a.method]||a.method,policy,a.automated?(a.switch_on?'켜짐':'꺼짐')+` (${a.switch})`:'해당 없음',a.implemented?'있음':'없음',circuit,String(a.requests_today),cell];
    });
    statusBox.replaceChildren(el('h3','어댑터와 권한 상태'),head,table(['어댑터','방식','정책','스위치','구현','회로','오늘 요청','상태'],rows));
    if(s.counts)statusBox.append(el('p','저장: '+Object.entries(s.counts).map(([k,v])=>`${k} ${v}`).join(' · '),'note'));
    renderLoads(s.loads);
  }
  function renderLoads(l){
    loadsBox.replaceChildren(el('summary','적재와 중복 제거'));
    if(!l){loadsBox.append(el('p','스키마가 없어 적재 기록이 없습니다.','note'));return;}
    loadsBox.append(el('p','같은 내용(조회 조건+값)은 방식이 달라도 한 배치로 저장되고, 두 번째부터는 중복(DUPLICATE)으로 기록만 남습니다. 지운 CSV의 적재는 철회(WITHDRAWN)됩니다.','note'),
      table(['방식','결과','상태','건수'],l.counts.map(c=>[METHOD[c.acquisition_method]||c.acquisition_method,c.outcome==='NEW'?'새 배치':'중복',c.status==='ACTIVE'?'유효':'철회',String(c.n)])),
      table(['적재 시각','방식','원본','결과','배치'],l.recent.map(r=>[when(r.loaded_at),METHOD[r.acquisition_method]||r.acquisition_method,r.origin_ref,(r.outcome==='NEW'?'새 배치':'중복')+(r.status==='ACTIVE'?'':' · 철회'),batchLink(r.batch_id)])));
  }
  function renderCoverage(items){
    coverageBox.replaceChildren(el('summary',`음식별 수집 범위 (${items.length}개 음식)`),
      el('p','기간·종류마다 가장 최근 배치입니다. "부족"은 아직 없는 조회나 품질이 OK가 아닌 조회입니다. 점 개수는 이 음식만 넣었거나 자기 검색어가 확인된 조회 기준입니다.','note'),
      table(['음식','있는 조회','점(일·주·월)','마지막 수집','작업','부족','장기 추정'],items.map(f=>{
        const slots=el('div');f.slots.forEach(s=>{const line=el('div');line.append(el('span',`${KIND[s.kind]||s.kind} ${s.period_code} ${s.scope==='SOLO'?'단독':'그룹'} · ${METHOD[s.method]||s.method} ${s.collected_on}${s.quality_state==='OK'?'':' · '+s.quality_state} `),batchLink(s.batch_id));slots.append(line);});
        const p=f.points_by_resolution;
        return [f.canonical_name,f.slots.length?slots:'없음',`${p.DAY} · ${p.WEEK} · ${p.MONTH}`,f.last_success_on||'—',Object.entries(f.jobs).map(([k,v])=>`${STATUS[k]||k} ${v}`).join(', ')||'—',
          f.insufficient.join(', ')||'없음',f.stitches.map(s=>s.status==='SUCCEEDED'?`추정 ${s.period_start}~${s.period_end}`:`실패 ${s.failure_reason}`).join(' / ')||'—'];
      })));
  }
  function renderJobs(j){
    const types=Object.keys(j.counts),states=[...new Set(types.flatMap(t=>Object.keys(j.counts[t])))];
    jobsBox.replaceChildren(el('summary',`수집 작업 (${j.items.length}건 표시)`),
      el('p','작업은 음식·기간·창마다 한 번만 만들어집니다(job_key). 허가된 자동 제공처가 없으면 "제공처 대기"로 남고, 같은 조회의 CSV를 가져오면 그 배치로 완료됩니다. 실패는 30분부터 두 배씩 늦춰 다시 시도합니다.','note'),
      table(['종류',...states.map(s=>STATUS[s]||s)],types.map(t=>[JOB[t]||t,...states.map(s=>String(j.counts[t][s]||0))])),
      table(['종류','대상','기간','상태','시도','다음 시도','마지막 오류','마지막 성공','결과'],j.items.slice(0,80).map(r=>[JOB[r.job_type]||r.job_type,
        `${r.subject_kind==='FOOD'?'':r.subject_kind+' '}${(r.keywords_json||[]).join(' , ')}`,`${r.period_code||''}${r.window_start?' '+r.window_start+'~'+r.window_end:''}`,STATUS[r.status]||r.status,
        `${r.attempts}/${r.max_attempts}`,when(r.next_attempt_at),r.last_error||'—',when(r.last_success_at),batchLink(r.result_batch_id)])));
  }
  function renderEvents(items){
    const blocks=items.filter(e=>['RATE_LIMITED','CAPTCHA','BLOCKED','AUTH_REQUIRED','CIRCUIT_OPEN'].includes(e.action)||String(e.action).startsWith('REFUSED_')).length;
    eventsBox.replaceChildren(el('summary',`오류·차단 기록 (${items.length}건, 차단·거부 ${blocks}건)`),
      table(['시각','범위','동작','어댑터','대상','내용'],items.map(e=>[when(e.occurred_at),e.scope,e.action,e.adapter||'—',e.subject||'—',
        e.detail_json?JSON.stringify(e.detail_json).slice(0,240):'—'])));
  }
  function renderSuggestions(items){
    suggestBox.replaceChildren(el('summary',`연관 검색어 후보 제안 (${items.length}건)`),
      el('p','관련 검색어 중 등록된 음식 이름이 아닌 것입니다. 검색어라는 이유만으로 승인하지 않습니다. "후보로 올리기"는 기존 음식 후보 검토 대기열에 넣을 뿐이고, 승인은 그 검토에서 따로 합니다.','note'),
      table(['검색어','구분','기준 검색어','본 횟수','최근','처리'],items.map(s=>{
        const cell=el('div'),kind=el('select');[['DISH','요리'],['PRODUCT','제품'],['INGREDIENT','재료'],['BEVERAGE','음료']].forEach(([v,t])=>kind.append(new Option(t,v)));
        kind.setAttribute('aria-label',s.label+' 종류');
        const up=el('button','후보로 올리기'),no=el('button','무시');up.type=no.type='button';
        up.onclick=async()=>{try{up.disabled=no.disabled=true;const r=await api('/api/gt/suggestions/submit',{suggestion_key:s.suggestion_key,entity_kind:kind.value});say(`후보 검토 대기열에 올렸습니다(${r.candidate_id||'—'}).`);refresh();}catch(e){up.disabled=no.disabled=false;say(e.message,true);}};
        no.onclick=async()=>{try{up.disabled=no.disabled=true;await api('/api/gt/suggestions/dismiss',{suggestion_key:s.suggestion_key});say('무시했습니다.');refresh();}catch(e){up.disabled=no.disabled=false;say(e.message,true);}};
        cell.append(kind,up,no);
        return [s.label,s.section==='RISING'?'급상승':'인기',s.source_keyword,String(s.times_seen),s.last_seen_on,cell];
      })));
  }
  async function openBatch(id){
    dTitle.textContent='배치 '+id;dBody.replaceChildren(el('p','불러오는 중…','note'));if(!dialog.open)dialog.showModal();
    try{
      const d=await api('/api/gt/batches/'+encodeURIComponent(id)),b=d.batch,v=d.values;
      const q=b.quality_json||{};
      dBody.replaceChildren(el('p',`${KIND[b.kind]||b.kind} · ${(b.keywords_json||[]).join(' , ')} · ${b.geo} · ${b.period_label||b.period_code} · ${METHOD[b.acquisition_method]||b.acquisition_method} · 수집 ${b.collected_on}`),
        el('p',`정규화 ${b.normalization} · 그룹 ${b.normalization_group} · 품질 ${b.quality_state} · 내용 해시 ${String(b.payload_hash).slice(0,16)}…`,'note'),
        el('p',d.note,'note'));
      if((q.terms||[]).length)dBody.append(table(['검색어','점','0','<1','빈 칸','최고','값이 작음'],q.terms.map(t=>[t.term,String(t.points),String(t.zero),String(t.below_one),String(t.no_data),t.peak??'—',t.low_volume?'예':'아니오'])));
      if((v.points||[]).length)dBody.append(el('h3','원본 값'),table(['날짜','검색어','표시값','상태','진행 중'],v.points.slice(0,400).map(p=>[p.obs_date,(b.keywords_json||[])[p.term_no]||p.term_no,p.value_text??'—',p.value_state,p.is_partial?'예':''])));
      if((v.regions||[]).length)dBody.append(el('h3','지역 원본 값'),table(['지역','검색어','표시값','상태'],v.regions.map(r=>[r.region_name,(b.keywords_json||[])[r.term_no]||r.term_no,r.value_text??'—',r.value_state])));
      if((v.related||[]).length)dBody.append(el('h3','관련 항목 원본'),table(['구분','순위','항목','표시값'],v.related.map(r=>[r.section,String(r.rank_no),r.label,r.value_text??'—'])));
      dBody.append(el('h3','이 배치를 쓴 보정(추정)'));
      if(!d.estimates.length)dBody.append(el('p','이 배치를 이어 붙인 추정은 없습니다. 보정값은 원본과 따로 저장됩니다.','note'));
      d.estimates.forEach(s=>{const m=s.metrics_json||{},c=m.calibration||{};
        dBody.append(el('p',`${s.status==='SUCCEEDED'?'추정 성공':'추정 실패 '+s.failure_reason} · ${s.period_start||''}~${s.period_end||''} · 조각 ${(s.chunk_batch_ids_json||[]).length}개 · 주간 기준 ${s.reference_batch_id||'—'} · 배율 ${c.scalar??'—'} · 상관 ${c.corr??'—'}`));});
    }catch(e){dBody.replaceChildren(el('p',e.message,'error'));}
  }
  async function refresh(){
    let s;
    try{s=await api('/api/gt/status');}catch(e){statusBox.replaceChildren(el('p','상태를 불러오지 못했습니다: '+e.message,'error'));return;}
    renderStatus(s);
    if(!s.schema_ready){[coverageBox,jobsBox,eventsBox,suggestBox].forEach(b=>b.replaceChildren());return;}
    const [c,j,e,g]=await Promise.allSettled([api('/api/gt/coverage'),api('/api/gt/jobs'),api('/api/gt/events'),api('/api/gt/suggestions')]);
    const fail=(box,label,r)=>box.replaceChildren(el('summary',label),el('p','불러오지 못했습니다: '+r.reason.message,'error'));
    c.status==='fulfilled'?renderCoverage(c.value.items):fail(coverageBox,'음식별 수집 범위',c);
    j.status==='fulfilled'?renderJobs(j.value):fail(jobsBox,'수집 작업',j);
    e.status==='fulfilled'?renderEvents(e.value.items):fail(eventsBox,'오류·차단 기록',e);
    g.status==='fulfilled'?renderSuggestions(g.value.items):fail(suggestBox,'연관 검색어 후보 제안',g);
  }
  sync.onclick=async()=>{sync.disabled=true;try{const r=await api('/api/gt/sync',{});const n=r.sync_csv||{};say(`반영했습니다: CSV ${n.records??0}개 · 새 배치 ${n.NEW??0} · 중복 ${n.DUPLICATE??0} · 이미 적재 ${n.ALREADY_LOADED??0} · 거부 ${(n.rejected||[]).length} · 철회 ${n.withdrawn??0}`+(r.suggested!==undefined?` · 새 제안 ${typeof r.suggested==='number'?r.suggested:JSON.stringify(r.suggested)}`:''));refresh();}catch(e){say(e.message,true);}finally{sync.disabled=false;}};
  reload.onclick=refresh;
  refresh();
})();
