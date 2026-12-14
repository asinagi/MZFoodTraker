/* trend-v2.0 admin panel (2026-12-14, F08): every approved food's scores, lifecycle and public status, the TOP snapshot the
   public lists come from, a food's evaluated days, episodes and events, manual lifecycle changes, the versioned v2 settings
   with their history and rollback, and the candidate lists and candidate detail that left the public API. Admin server
   only: reads are GET, every change is a POST with a handler name and a reason, audited server-side (tr_events). */
(() => {
  const panel = document.querySelector('#trend-v2-admin'); if (!panel) return;
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined && text !== null) n.textContent = text; if (cls) n.className = cls; return n; };
  const api = async (path, body) => {
    const response = await fetch(path, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
    const data = await response.json().catch(() => ({error: '응답 형식 오류'})); if (!response.ok) throw Error(data.error || '요청 실패'); return data;
  };
  const when = (v) => v ? new Date(v).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'}) + ' KST' : '—';
  const num = (v) => v === null || v === undefined ? '—' : String(Math.round(Number(v) * 10) / 10);
  const LIFE = {PROVISIONAL: '임시 추적', ACTIVE: '활성', COOLING: '식는 중', DORMANT: '휴면'};
  const PUB = {RISING: '지금 뜨는', SUSTAINED: '지속', NONE: '해당 없음', UNKNOWN: '판단 보류'};
  const DAY = {COMPLETE: '완전', LIMITED: '일부(하한)', NOT_OBSERVED: '미관측'};
  const TYPES = ['new_candidates', 'early_candidates', 'candidate_rising', 'candidate_popular', 'candidate_tracked', 'popular', 'rising', 'trend', 'sustained', 'resurgent', 'market'];

  const heading = el('h2', '유행 판정 v2 (trend-v2.0) · 관리자 전용');
  const intro = el('p', '공개 목록은 확인된(승인) 음식만, 마지막 TOP 스냅숏 그대로입니다. 후보 이름·근거는 이 화면에서만 봅니다. 변경은 처리자와 사유가 필요하며 모두 기록됩니다.', 'note');
  const message = el('p'); message.setAttribute('role', 'status'); message.setAttribute('aria-live', 'polite');
  const who = el('input'); who.placeholder = '처리자(예: admin)'; who.maxLength = 100; who.id = 'v2-actor';
  const reload = el('button', '새로고침'); reload.type = 'button';
  const whoLabel = el('label', '처리자 '); whoLabel.append(who);
  const toolbar = el('div', '', 'tools'); toolbar.append(whoLabel, reload);
  const snapBox = el('div'), foodsBox = el('div'), eventsBox = el('details'), settingsBox = el('details'), probesBox = el('details'), candBox = el('details');
  panel.append(heading, intro, toolbar, message, snapBox, foodsBox, eventsBox, settingsBox, probesBox, candBox);
  const dialog = el('dialog'); dialog.id = 'v2-dialog';
  const dHead = el('div', '', 'detail-head'), dTitle = el('h2'), dClose = el('button', '닫기'), dBody = el('div');
  dClose.type = 'button'; dClose.onclick = () => dialog.close(); dHead.append(dTitle, dClose); dialog.append(dHead, dBody); panel.append(dialog);
  const actor = () => { const v = who.value.trim(); if (!v) { who.focus(); throw Error('처리자를 입력하세요.'); } return v; };
  const ask = (label) => { const r = prompt(label + ' 사유를 입력하세요'); if (!r || !r.trim()) throw Error('사유가 필요합니다.'); return r.trim(); };
  const table = (head, rows) => {
    const t = el('table', '', 'v2-table'), tr = el('tr');
    head.forEach((h) => { const th = el('th', h); th.scope = 'col'; tr.append(th); });
    const thead = el('thead'); thead.append(tr); const tbody = el('tbody');
    rows.forEach((cells) => { const r = el('tr'); cells.forEach((c) => { const td = el('td'); if (c instanceof Node) td.append(c); else td.textContent = c; r.append(td); }); tbody.append(r); });
    t.append(thead, tbody); const wrap = el('div', '', 'v2-scroll'); wrap.append(t); return wrap;
  };
  const show = (title, nodes) => { dTitle.textContent = title; dBody.replaceChildren(...nodes); if (!dialog.open) dialog.showModal(); };

  function renderSnapshot(snap) {
    snapBox.replaceChildren(el('h3', '공개 TOP 스냅숏'));
    if (!snap) { snapBox.append(el('p', '아직 스냅숏이 없습니다(첫 완결일 평가 후 생깁니다).')); return; }
    const p = snap.payload || {};
    snapBox.append(el('p', `기준일 ${snap.as_of_day} · 계산 ${when(snap.calculated_at)} · 이전 기준일 ${p.previous_as_of_day || '—'} · 평가 음식 ${p.foods_evaluated ?? '—'} · 정책 ${p.policy_version || '—'}`));
    for (const [key, label] of [['rising', '지금 뜨는 음식(D 순)'], ['sustained', '유행이 지속되는 음식(P 순)']]) {
      const b = p[key] || {};
      snapBox.append(el('p', `${label} · ${b.status || '—'} · ${(b.items || []).length}개`));
      if ((b.items || []).length) snapBox.append(table(['순위', '음식', '이동', 'P', 'G', 'D', 'T', '7일'], b.items.map((it) =>
        [String(it.rank), it.name, it.movement + (it.rank_change ? ' ' + it.rank_change : ''), num(it.components?.popularity), num(it.components?.growth),
          num(it.components?.detection), num(it.components?.tracking), num(it.posts_7d)])));
    }
  }
  function lifecycleControl(f) {
    const box = el('span'); const sel = el('select'); sel.setAttribute('aria-label', f.name + ' 생애주기');
    ['ACTIVE', 'COOLING', 'DORMANT'].forEach((x) => sel.append(new Option(LIFE[x], x, false, x === f.lifecycle)));
    const go = el('button', '변경'); go.type = 'button';
    go.onclick = async () => {
      go.disabled = true;
      try {
        if (sel.value === f.lifecycle) throw Error('이미 그 상태입니다.');
        await api('/api/trend-admin/v2_lifecycle', {actor_ref: actor(), reason: ask(f.name + ' 생애주기 변경'), food_id: f.food_id, lifecycle: sel.value, expected_revision: f.revision});
        message.textContent = f.name + ' 생애주기를 ' + LIFE[sel.value] + '(으)로 바꿨습니다.'; await render();
      } catch (e) { message.textContent = e.message; } finally { go.disabled = false; }
    };
    box.append(sel, go); return box;
  }
  function renderFoods(foods) {
    foodsBox.replaceChildren(el('h3', `승인 음식 평가 ${foods.length}개`));
    if (!foods.length) { foodsBox.append(el('p', '평가된 음식이 없습니다.')); return; }
    foodsBox.append(table(['음식', '검증', '생애주기', '공개 상태', '마지막 완결일', '그날', '7일', 'P', 'G', 'A', 'B', 'R', 'S', 'D', 'T', 'D(단기)', '게이트 미충족', '주기', '변경', '기록'], foods.map((f) => {
      const c = f.components || {}, hist = el('button', '보기'); hist.type = 'button'; hist.onclick = () => foodDetail(f).catch((e) => { message.textContent = e.message; });
      const gate = f.gate && f.gate.failed ? f.gate.failed.join(', ') : '';
      return [f.name, f.verification, `${LIFE[f.lifecycle] || f.lifecycle} · ${when(f.lifecycle_since)} · 에피소드 ${f.episode_no}`, `${PUB[f.public_status] || f.public_status}${f.sustained ? ' (지속)' : ''}`,
        f.last_day || '—', `${DAY[f.day_state] || f.day_state || '—'} ${f.posts ?? '—'}`, num(f.posts_7d), num(c.popularity), num(c.growth), num(c.acceleration), num(c.diffusion),
        num(c.recency), num(c.sustain), num(c.detection), num(c.tracking), num(f.detection_short), gate || (f.missing.length ? '결측 ' + f.missing.join(', ') : ''),
        f.cadence_seconds ? Math.round(f.cadence_seconds / 3600) + '시간' : '—', lifecycleControl(f), hist];
    })));
  }
  async function foodDetail(f) {
    const d = await api('/api/trend-admin/v2/foods/' + encodeURIComponent(f.food_id));
    const days = table(['날짜', '관측', '게시물', '7일', 'P', 'G', 'A', 'B', 'R', 'S', 'D', 'T', '공개', '생애주기'], d.days.slice().reverse().map((x) =>
      [x.day_key, DAY[x.day_state] || x.day_state, x.posts ?? '—', num(x.posts_7d), num(x.popularity), num(x.growth), num(x.acceleration), num(x.diffusion),
        num(x.recency), num(x.sustain), num(x.detection), num(x.tracking), PUB[x.public_status] || x.public_status || '—', LIFE[x.lifecycle] || x.lifecycle || '—']));
    const eps = table(['에피소드', '시작', '끝', '시작 사유', '끝 사유'], d.episodes.map((e) => [String(e.episode_no), e.started_day, e.ended_day || '진행 중', e.start_reason || '—', e.end_reason || '—']));
    const evs = table(['시각', '이벤트', '이전', '이후', '처리자', '사유'], d.events.map((e) => [when(e.occurred_at), e.action, e.from_state || '—', e.to_state || '—', e.actor_ref || 'system', e.reason || '']));
    show(f.name + ' · 일별 평가', [el('h3', '일별 평가(최근이 위)'), days, el('h3', '에피소드'), eps, el('h3', '이벤트'), evs]);
  }
  function renderEvents(events) {
    eventsBox.replaceChildren(el('summary', `최근 전이 ${events.length}건`));
    if (events.length) eventsBox.append(table(['시각', '음식', '이벤트', '이전', '이후', '처리자'], events.map((e) => [when(e.occurred_at), e.subject_id, e.action, e.from_state || '—', e.to_state || '—', e.actor_ref || 'system'])));
  }
  function renderSettings(settings, history) {
    settingsBox.replaceChildren(el('summary', 'v2 설정(버전 관리)·변경 이력·되돌리기'));
    for (const [key, value] of Object.entries(settings)) {
      const area = el('textarea'); area.value = JSON.stringify(value, null, 2); area.rows = Math.min(16, area.value.split('\n').length + 1); area.cols = 60;
      area.setAttribute('aria-label', key + ' 설정 JSON');
      const save = el('button', key + ' 저장'); save.type = 'button';
      save.onclick = async () => {
        save.disabled = true;
        try {
          let parsed; try { parsed = JSON.parse(area.value); } catch { throw Error(key + ': JSON 형식이 아닙니다.'); }
          await api('/api/trend-admin/setting', {actor_ref: actor(), reason: ask(key + ' 설정 변경'), key, value: parsed});
          message.textContent = key + ' 설정을 저장했습니다(다음 평가부터 적용).'; await render();
        } catch (e) { message.textContent = e.message; } finally { save.disabled = false; }
      };
      const box = el('div', '', 'v2-setting'); box.append(el('h4', key), area, save); settingsBox.append(box);
    }
    settingsBox.append(el('h4', `변경 이력 ${history.length}건`));
    if (history.length) settingsBox.append(table(['시각', '설정', '작업', '처리자', '사유', '되돌리기'], history.map((h) => {
      const back = el('button', '이 변경 이전으로'); back.type = 'button';
      if (h.action !== 'SETTING_CHANGED') back.disabled = true;
      back.onclick = async () => {
        back.disabled = true;
        try { await api('/api/trend-admin/setting_rollback', {actor_ref: actor(), reason: ask(h.subject_id + ' 되돌리기'), event_id: h.event_id}); message.textContent = h.subject_id + ' 설정을 되돌렸습니다.'; await render(); }
        catch (e) { message.textContent = e.message; back.disabled = false; }
      };
      return [when(h.occurred_at), h.subject_id, h.action, h.actor_ref || '—', h.reason || '', back];
    })));
  }
  function renderProbes(probes) {
    probesBox.replaceChildren(el('summary', `임시 추적(후보 직접 검색) ${probes.length}건 · CANDIDATE / PROVISIONAL`));
    if (probes.length) probesBox.append(table(['후보 ID', '상태', '시작', '검증', '생애주기'], probes.map((p) => [p.term_id, p.status, when(p.selected_at), p.verification, p.lifecycle])));
  }
  function renderCandidates() {
    candBox.replaceChildren(el('summary', '후보 목록·후보 상세 (공개 API에서 옮겨 옴)'));
    const sel = el('select'); sel.setAttribute('aria-label', '목록 종류'); TYPES.forEach((t) => sel.append(new Option(t, t)));
    const go = el('button', '불러오기'); go.type = 'button'; const out = el('div');
    go.onclick = async () => {
      go.disabled = true;
      try {
        const d = await api('/api/trend-admin/candidate-lists?type=' + encodeURIComponent(sel.value));
        out.replaceChildren(el('p', `${d.type} · 계산 ${when(d.calculated_at)} · ${d.algorithm_version || ''} · ${d.items.length}개`, 'note'));
        out.append(table(['순위', '이름', '종류', '점수', '상태', '상세'], d.items.map((it) => {
          const id = it.candidate_id || it.food_id, b = el('button', '보기'); b.type = 'button';
          if (!it.candidate_id) b.disabled = true;
          b.onclick = async () => { try { const c = await api('/api/trend-admin/candidate/' + encodeURIComponent(it.candidate_id)); show(c.name + ' · 후보 상세', [el('pre', JSON.stringify(c, null, 2))]); } catch (e) { message.textContent = e.message; } };
          return [String(it.rank), it.name, it.subject === 'CANDIDATE' ? '후보' : '음식', num(it.score), it.lifecycle_state || '—', b];
        })));
      } catch (e) { out.replaceChildren(el('p', e.message)); } finally { go.disabled = false; }
    };
    const row = el('div', '', 'tools'); row.append(sel, go); candBox.append(row, out);
  }
  async function render() {
    const o = await api('/api/trend-admin/v2');
    renderSnapshot(o.snapshot); renderFoods(o.foods); renderEvents(o.events); renderSettings(o.settings, o.settings_history); renderProbes(o.probes || []);
    if (!candBox.childElementCount) renderCandidates();
  }
  reload.onclick = () => render().catch((e) => { message.textContent = e.message; });
  render().catch((e) => { message.textContent = e.message; });
})();
