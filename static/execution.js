/* Execution metadata is read-only until an explicit queue/run command. */
(() => {
  const panel=document.querySelector('#execution-overview');if(!panel)return;
  const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  const heading=el('h2','추적 실행 관리'),note=el('p'),toolbar=el('div'),summary=el('p'),sources=el('div'),list=el('div');
  note.className='note';note.textContent='미리보기는 읽기 전용입니다. 실행은 승인된 대상·정책·예산을 다시 확인하며, 운영 자동 실행은 기본 비활성입니다.';
  toolbar.className='tools';panel.append(heading,note,toolbar,summary,sources,list);
  const message=el('p');message.setAttribute('role','status');panel.append(message);
  const refresh=el('button','실행 상태 새로고침');refresh.id='execution-refresh';refresh.type='button';toolbar.append(refresh);
  const queue=el('button','Mock 예정 작업 등록');queue.id='execution-schedule';queue.type='button';toolbar.append(queue);
  const auto=el('button','자동 수집 일시 중지');auto.id='execution-automatic';auto.type='button';auto.hidden=true;toolbar.append(auto);
  const discover=el('button','신규 음식 발견 실행');discover.id='execution-discover';discover.type='button';toolbar.append(discover);
  const maintain=el('button','보존 기간 정리 실행');maintain.id='execution-maintain';maintain.type='button';toolbar.append(maintain);
  const history=el('div');history.className='note';panel.append(history);
  const reportsBox=r=>{const box=el('div');if(!r||!r.names){box.append(el('p','식품안전나라 신규 신고 음식명: 아직 조회하지 않았습니다(하루 1회).'));return box;}
    box.append(el('p',`식품안전나라 신규 신고(최근 ${r.since_days}일 ${r.new_reports}건)에서 제조사 3곳 이상이 쓴 음식명 · ${r.note}`));
    r.names.forEach(n=>{const line=el('p',`${n.name} · 신고 ${n.reports}건 · 제조사 ${n.makers}곳 · ${n.food_types.join(', ')} · 예: ${n.examples.join(' / ')} `);
      if(!n.already_candidate){const add=el('button','후보로 등록');add.type='button';add.onclick=async()=>{add.disabled=true;try{
        await api('/api/foods/submit',{request_key:'reports:'+n.name+':'+r.at.slice(0,10),name:n.name,aliases:[],description:`식품안전나라 신규 신고 근거: 최근 ${r.since_days}일 ${n.reports}건, 제조사 ${n.makers}곳. 신고는 유행 지표가 아니며 관리자가 등록한 후보입니다.`});
        message.textContent=n.name+' 후보 등록 완료 · 음식 검토 목록에서 승인하세요.';}catch(error){message.textContent=error.message;add.disabled=false;}};line.append(add);}
      else line.append(el('span','(이미 후보)'));box.append(line);});
    const linked=Object.entries(r.candidate_reports||{});if(linked.length)box.append(el('p','기존 후보의 신규 신고 근거: '+linked.map(([k,v])=>k+' '+v+'건').join(', ')));return box;};
  const api=async(path,body)=>{
    const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await response.json();if(!response.ok)throw Error(data.error||'실행 요청 실패');return data;
  };
  const when=value=>value?new Date(value).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})+' KST':'없음';
  async function render() {
    const data=await api('/api/execution/status');list.replaceChildren();
    queue.disabled=!data.available_modes.includes('mock');
    const state=data.automatic||{};
    const d=state.last_discovery,m=state.last_maintenance;
    history.replaceChildren(el('p',d?`최근 발견 ${when(d.at)} · 분석 게시물 ${d.posts} · 새 후보 ${d.submitted.length}개(${d.submitted.map(s=>s.tag).join(', ')||'없음'}) · 제외 ${JSON.stringify(d.dropped)}`:'아직 발견을 실행하지 않았습니다.'),
      reportsBox(state.last_report_discovery),
      el('p',m?`최근 보존 정리 ${when(m.at)} · 만료 항목 ${m.staging.expired_items} · 삭제 원문 ${m.staging.purged_contents} · 비운 캡션 ${m.staging.purged_captions} · 보존 일수 ${JSON.stringify(m.retention_days)}`:'아직 보존 정리를 실행하지 않았습니다.'));
auto.hidden=!state.running;auto.dataset.action=state.paused?'resume':'pause';auto.textContent=state.paused?'자동 수집 재개':'자동 수집 일시 중지';
    note.textContent=state.running?(state.paused?'자동 수집이 일시 중지되어 있습니다. 새 작업을 예약하지 않습니다(수동 실행은 가능).':`자동 수집 실행 중 · 마지막 점검 ${when(state.last_tick_at)} · 예정된 추적과 RSS를 주기에 맞춰 실행합니다.`):'미리보기는 읽기 전용입니다. 자동 수집은 꺼져 있습니다(운영 시작 옵션 -Collect).';
    summary.textContent=`모드 ${data.available_modes.join(' / ')} · 자동 수집 ${state.running?(state.paused?'일시 중지':'실행 중'):'꺼짐'} · 마지막 성공 ${when(data.last_success_at)} · 상태 ${JSON.stringify(data.counts)}`;
    sources.replaceChildren(...(data.sources||[]).map(s=>el('p',`${s.source_id} · 작업 ${JSON.stringify(s.job_counts)} · 마지막 성공 ${when(s.last_success_at)} · 최근 실패 ${s.last_failure?(s.last_failure.error_kind||s.last_failure.error||s.last_failure.status):'없음'} · 차단 ${s.block?s.block.error_kind:'없음'} · 예산 ${s.budget?s.budget.status:'해당 없음'}`)));
    if(!data.items.length)list.append(el('p','등록된 실행 작업이 없습니다. 음식을 승인하고 출처별 대상을 활성화한 후 작업을 등록하세요.'));
    data.items.forEach(job=>{
      const card=el('article');card.className='food-card execution-job';card.dataset.jobId=job.job_id;
      card.append(el('strong',`${job.source_id} · ${job.mode} · ${job.status}`));
      card.append(el('p',`시도 ${job.attempt_count}/${job.max_attempts} · 다음 재시도 ${when(job.next_retry_at)} · 오류 ${job.error_kind||'없음'}`));
      card.append(el('p',`활성 결과 대상 ${job.eligible_target_ids.length} · 원격 중복 가능성 ${job.remote_duplicate_possible?'있음':'기록 없음'} · 수집 범위 ${job.run.result_contract?.coverage||'미확정'}`));
      if(job.execution_blockers.length)card.append(el('p','차단: '+job.execution_blockers.join(', ')));
      job.current_budget.lines.forEach(line=>card.append(el('p',`${line.resource}: 예상 상한 ${line.estimated_cost} / 사용 기록 ${line.observed_usage} / 예약 ${line.reserved_cost} / 남은 로컬 예산 ${line.remaining_budget??'별도 상한 없음'}`)));
      const canRun=['READY','RETRY_WAIT'].includes(job.status)&&!job.execution_blockers.length&&(!job.next_retry_at||new Date(job.next_retry_at)<=new Date());
      if(canRun&&data.available_modes.includes(job.mode)){
        const run=el('button',job.mode==='mock'?'Mock 한 번 실행':'승인된 Live 작업 한 번 실행');run.type='button';run.className='execution-run';
        run.onclick=async()=>{run.disabled=true;try{const result=await api('/api/execution/run',{job_id:job.job_id});message.textContent=result.result?'실행 상태: '+result.result.status:'현재 실행 가능한 작업이 없습니다.';await render();}catch(error){message.textContent=error.message;run.disabled=false;}};
        card.append(run);
      }
      const details=el('details');details.append(el('summary','작업·호출 이력 보기'),el('pre',JSON.stringify({job_id:job.job_id,run_id:job.run_id,query_id:job.query_id,calls:job.calls,result:job.run.result_contract},null,2)));card.append(details);list.append(card);
    });
  }
  refresh.onclick=()=>render().catch(error=>{message.textContent=error.message;});
  discover.onclick=async()=>{discover.disabled=true;try{const r=await api('/api/execution/discover',{submit:true});message.textContent=`발견 완료 · 새 후보 ${r.discovery.submitted.length}개 · 음식 검토 목록에서 승인하세요(자동 승인 없음).`;await render();}catch(error){message.textContent=error.message;}finally{discover.disabled=false;}};
  maintain.onclick=async()=>{maintain.disabled=true;try{const r=await api('/api/execution/maintain',{});message.textContent=`보존 정리 완료 · 삭제 원문 ${r.maintenance.staging.purged_contents} · 비운 캡션 ${r.maintenance.staging.purged_captions}`;await render();}catch(error){message.textContent=error.message;}finally{maintain.disabled=false;}};
  auto.onclick=async()=>{auto.disabled=true;try{const data=await api('/api/execution/automatic',{action:auto.dataset.action});message.textContent=data.automatic.paused?'자동 수집을 일시 중지했습니다.':'자동 수집을 재개했습니다.';await render();}catch(error){message.textContent=error.message;}finally{auto.disabled=false;}};
  queue.onclick=async()=>{queue.disabled=true;try{const data=await api('/api/execution/schedule',{mode:'mock'});message.textContent=`작업 ${data.items.length}개 확인 · 아직 API를 실행하지 않았습니다.`;await render();}catch(error){message.textContent=error.message;queue.disabled=false;}};
  render().catch(error=>{message.textContent=error.message;});
})();
