/* Google Trends Explore manual CSV import. The operator opens each planned Explore URL in their own browser, downloads the
   CSVs and imports them here; this admin server never requests anything from Google. Every import is shown on its own:
   values are relative within that file. */
const gtxKinds={TIME_SERIES:'시간별 관심도',GEO:'지역별 관심도',RELATED_QUERIES:'연관 검색어',RELATED_TOPICS:'연관 주제'};
const gtxProperties={web:'웹 검색',images:'이미지 검색',news:'뉴스 검색',shopping:'Google 쇼핑',youtube:'YouTube 검색'};
const gtxRowKinds={GROUP:'비교 그룹',LOW_VOLUME:'저검색량 비교',SOLO:'단독'};
const gtxToday=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date());
const gtxPost=(path,body)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});

/* Explore exports UTF-8 (with a BOM). A file re-saved by a spreadsheet app may be UTF-16 or EUC-KR: decode those too, and
   send anything undecodable as-is so the server refuses it with reason "encoding" instead of importing broken text. */
async function gtxDecode(file){
  const bytes=new Uint8Array(await file.arrayBuffer());
  if(bytes[0]===0xFF&&bytes[1]===0xFE)return {text:new TextDecoder('utf-16le').decode(bytes),encoding:'utf-16le'};
  if(bytes[0]===0xFE&&bytes[1]===0xFF)return {text:new TextDecoder('utf-16be').decode(bytes),encoding:'utf-16be'};
  try{return {text:new TextDecoder('utf-8',{fatal:true}).decode(bytes),encoding:'utf-8'};}catch(e){}
  try{return {text:new TextDecoder('euc-kr',{fatal:true}).decode(bytes),encoding:'euc-kr'};}catch(e){}
  return {text:new TextDecoder('utf-8').decode(bytes),encoding:'unknown'};
}

async function refreshTrendsExplore(){
  const panel=document.getElementById('trends-explore');if(!panel)return;
  panel.replaceChildren(node('h2','Google 트렌드 Explore CSV 가져오기'),
    node('p','아래 계획의 각 행에서 "Google 트렌드에서 열기"를 눌러 운영자 브라우저로 Explore를 열고, 화면의 차트마다 있는 내려받기(↓) 버튼으로 CSV를 받은 뒤 그 행에 올립니다. 이 서버는 Google에 요청하지 않으며 Explore 화면의 자동 조작도 하지 않습니다(trends.google.com robots.txt가 /trends/explore 자동 접근을 막습니다). 값은 파일 안에서만 의미가 있는 0~100 상대값이라 가져오기끼리 이어 붙이거나 비교하지 않습니다.','note'));
  const top=node('div',undefined,'tools');
  const retrieved=Object.assign(document.createElement('input'),{type:'date',required:true,value:gtxToday()});
  const dateLabel=node('label','조회일(내려받은 날, KST) ');dateLabel.append(retrieved);top.append(dateLabel);
  const plan=node('div');plan.id='trends-explore-plan';
  const manual=node('details');manual.append(node('summary','계획 밖 파일 가져오기(지역·기간 직접 입력)'));
  const list=node('div');list.id='trends-explore-list';
  panel.append(top,plan,manual,list);
  panel.gtxRetrieved=retrieved;
  await Promise.all([refreshTrendsExplorePlan(),gtxManualForm(manual),refreshTrendsExploreList()]);
}

async function refreshTrendsExplorePlan(){
  const box=document.getElementById('trends-explore-plan');if(!box)return;
  let data;
  try{data=await api('/api/trends-explore/plan');}catch(e){box.replaceChildren(node('p','조회 계획을 불러오지 못했습니다: '+e.message,'error'));return;}
  const head=node('h3',`조회 계획 ${data.done}/${data.total}행 완료`);
  const help=node('p','비교 그룹은 한 요청 안에서만 음식끼리 비교됩니다. 단독 행은 음식마다 자기 최고점이 100인 별도 척도입니다. 비교 그룹 12개월 파일에서 대부분 0이나 "<1"로 눌린 음식이 둘 이상이면 저검색량 비교 행이 생깁니다. 권장 파일명은 내려받은 파일 이름을 바꿀 때 쓰는 이름이고, 바꾸지 않아도 가져올 수 있습니다.','note');
  const table=node('table');
  const thead=node('thead');const hr=node('tr');
  for(const h of ['구분','검색어(Explore 입력 그대로)','기간','받을 파일','가져온 파일','올리기'])hr.append(node('th',h));
  thead.append(hr);const tbody=node('tbody');
  for(const row of data.rows){
    const tr=node('tr');tr.dataset.plan=row.plan_id;
    const label=node('td');label.append(node('strong',row.title),node('br'),node('span',gtxRowKinds[row.kind]||row.kind,'badge'));
    const terms=node('td');terms.append(node('span',row.terms.join(' , ')),node('br'));
    const open=node('a','Google 트렌드에서 열기');open.href=row.explore_url;open.target='_blank';open.rel='noopener noreferrer';terms.append(open);
    const files=node('td');
    for(const kind of row.accepts){const line=node('div',`${gtxKinds[kind]}${row.recommended.includes(kind)?'':' (선택)'} `);line.append(node('code',row.file_names[kind],'note'));files.append(line);}
    const done=node('td');
    for(const kind of row.accepts){
      const got=row.imported[kind];
      done.append(node('div',got?`✓ ${gtxKinds[kind]} · 조회일 ${got.retrieved_on}${got.low_resolution_terms.length?' · 눌린 검색어 '+got.low_resolution_terms.join(', '):''}`:`– ${gtxKinds[kind]} 없음`,got?'':'note'));
    }
    const upload=node('td');
    const input=Object.assign(document.createElement('input'),{type:'file',accept:'.csv,text/csv',multiple:true});
    input.setAttribute('aria-label',row.title+' CSV 파일');
    const go=node('button','가져오기');go.type='button';
    const status=node('div','','note');status.setAttribute('role','status');
    go.onclick=()=>gtxImportFiles(row,input,go,status);
    upload.append(input,go,status);
    tr.append(label,terms,node('td',row.period_label),files,done,upload);tbody.append(tr);
  }
  table.append(thead,tbody);
  const wrap=node('div',undefined,'table-wrap');wrap.append(table);
  box.replaceChildren(head,help,wrap);
}

async function gtxImportFiles(row,input,button,status){
  const files=[...input.files];if(!files.length){status.textContent='파일을 고르세요.';return;}
  const retrieved=document.getElementById('trends-explore').gtxRetrieved.value;
  button.disabled=true;const lines=[];
  for(const f of files){
    if(f.size>512*1024){lines.push(`${f.name}: 512KB를 넘습니다.`);continue;}
    try{
      const {text,encoding}=await gtxDecode(f);
      const r=await gtxPost('/api/trends-explore/import',{csv_text:text,file_name:f.name,retrieved_on:retrieved,plan_id:row.plan_id,encoding});
      const warn=r.imported.warnings.length?' · '+r.imported.warnings.join(' '):'';
      lines.push(`${f.name}: ${gtxKinds[r.imported.kind]} ${r.imported.rows}행 → ${r.imported.file.normalized_name}${warn}`);
    }catch(e){lines.push(`${f.name}: 가져오지 못함 — ${e.message}`);}
  }
  button.disabled=false;input.value='';
  await Promise.all([refreshTrendsExplorePlan(),refreshTrendsExploreList()]);
  const again=document.querySelector(`#trends-explore-plan tr[data-plan="${CSS.escape(row.plan_id)}"] [role=status]`);
  (again||status).textContent=lines.join(' / ');
}

async function gtxManualForm(box){
  let foods=[];
  try{foods=(await api('/api/foods')).items.filter(f=>f.status==='ACTIVE');}catch(e){box.append(node('p','음식 목록을 불러오지 못했습니다: '+e.message,'error'));}
  const form=node('form');form.className='gtx-form';
  const field=(label,input)=>{const l=node('label',label);l.append(input);form.append(l);return input;};
  const file=field('CSV 파일 ',Object.assign(document.createElement('input'),{type:'file',accept:'.csv,text/csv',required:true}));
  const retrieved=field('조회일(내려받은 날, KST) ',Object.assign(document.createElement('input'),{type:'date',required:true,value:gtxToday()}));
  const geo=field('지역 코드 ',Object.assign(document.createElement('input'),{value:'KR',required:true,maxLength:10,placeholder:'KR, KR-11, WORLDWIDE'}));
  const period=field('Explore 기간 표시 ',Object.assign(document.createElement('input'),{required:true,maxLength:60,placeholder:'예: 지난 12개월 / 2025-01-01 - 2025-12-31'}));
  const property=field('검색 유형 ',document.createElement('select'));
  for(const [v,l] of Object.entries(gtxProperties))property.append(Object.assign(document.createElement('option'),{value:v,textContent:l}));
  const foodSelect=field('연결할 음식(여러 개 선택 가능) ',Object.assign(document.createElement('select'),{multiple:true,size:Math.min(6,Math.max(2,foods.length))}));
  for(const f of foods)foodSelect.append(Object.assign(document.createElement('option'),{value:f.food_id,textContent:f.canonical_name}));
  const note=field('메모(선택) ',Object.assign(document.createElement('input'),{maxLength:300}));
  const submit=node('button','가져오기');submit.type='submit';form.append(submit);
  const message=node('p','','note');message.setAttribute('role','status');
  form.onsubmit=async event=>{
    event.preventDefault();const f=file.files[0];if(!f)return;
    if(f.size>512*1024){message.textContent='CSV가 512KB를 넘습니다.';return;}
    submit.disabled=true;message.textContent='가져오는 중…';
    try{
      const {text,encoding}=await gtxDecode(f);
      const result=await gtxPost('/api/trends-explore/import',{csv_text:text,file_name:f.name,retrieved_on:retrieved.value,geo:geo.value,
        period_label:period.value,search_property:property.value,food_ids:[...foodSelect.selectedOptions].map(o=>o.value),note:note.value,encoding});
      message.textContent=`가져옴: ${gtxKinds[result.imported.kind]||result.imported.kind} · ${result.imported.rows}행 · 검색어 ${result.imported.query.terms.join(', ')||'—'}`;
      form.reset();retrieved.value=gtxToday();await Promise.all([refreshTrendsExploreList(),refreshTrendsExplorePlan()]);
    }catch(e){message.textContent='가져오지 못했습니다: '+e.message;}
    finally{submit.disabled=false;}
  };
  box.append(node('p','계획에 없는 조회(다른 지역, 직접 고른 기간, 다른 검색 유형)를 한 파일씩 가져옵니다. 조회 조건은 Explore 화면에 보이는 그대로 적으세요.','note'),form,message);
}

async function refreshTrendsExploreList(){
  const list=document.getElementById('trends-explore-list');if(!list)return;
  try{
    const data=await api('/api/trends-explore');
    const rows=data.items.map(r=>{
      const row=node('div',undefined,'gtx-row');
      row.append(node('strong',`${gtxKinds[r.kind]||r.kind} · ${r.query.terms.join(', ')||'—'}`),
        node('span',` 지역 ${r.query.geo} · ${r.query.period_label} · ${gtxProperties[r.query.search_property]||r.query.search_property} · 조회일 ${r.query.retrieved_on} · ${r.rows}행 · 음식 ${r.food_ids.length}개 연결 · ${r.query.plan_id?'계획 '+r.query.plan_id:'계획 밖'} · 파일 ${r.file.name}${r.file.normalized_name?' ('+r.file.normalized_name+')':''}`));
      for(const w of r.warnings||[])row.append(node('div',w,'note'));
      const del=node('button','삭제');del.type='button';
      del.onclick=async()=>{if(!confirm('이 가져오기를 삭제할까요? (Google 원본과 무관)'))return;
        try{await gtxPost('/api/trends-explore/delete',{import_id:r.import_id});}catch(e){alert(e.message);}
        await Promise.all([refreshTrendsExploreList(),refreshTrendsExplorePlan()]);};
      row.append(del);return row;});
    list.replaceChildren(node('h3',`가져온 파일 ${data.items.length}개`+(data.unreadable_files?` · 읽을 수 없는 파일 ${data.unreadable_files}개`:'')),...rows);
  }catch(e){list.replaceChildren(node('p','목록을 불러오지 못했습니다: '+e.message,'error'));}
}
document.addEventListener('DOMContentLoaded',refreshTrendsExplore);
