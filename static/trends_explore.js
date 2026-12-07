/* Google Trends Explore manual CSV import. The file is read in the browser and sent as text to this admin server only;
   nothing is requested from Google. Every import is shown on its own: values are relative within that file. */
const gtxKinds={TIME_SERIES:'시간별 관심도',GEO:'지역별 관심도',RELATED_QUERIES:'연관 검색어',RELATED_TOPICS:'연관 주제'};
const gtxProperties={web:'웹 검색',images:'이미지 검색',news:'뉴스 검색',shopping:'Google 쇼핑',youtube:'YouTube 검색'};
async function refreshTrendsExplore(){
  const panel=document.getElementById('trends-explore');if(!panel)return;
  panel.replaceChildren(node('h2','Google 트렌드 Explore CSV 가져오기'),
    node('p','trends.google.com Explore 화면에서 직접 내려받은 CSV(시간별 관심도·지역별 관심도·연관 검색어·연관 주제)를 가져옵니다. 이 서버는 Google에 요청하지 않습니다. 값은 파일 안에서만 의미가 있는 0~100 상대값이라 가져오기끼리 이어 붙이거나 비교하지 않습니다.','note'));
  let foods=[];
  try{foods=(await api('/api/foods')).items.filter(f=>f.status==='ACTIVE');}catch(e){panel.append(node('p','음식 목록을 불러오지 못했습니다: '+e.message,'error'));}
  const form=node('form');form.className='gtx-form';
  const field=(label,input)=>{const l=node('label',label);l.append(input);form.append(l);return input;};
  const file=field('CSV 파일 ',Object.assign(document.createElement('input'),{type:'file',accept:'.csv,text/csv',required:true}));
  const retrieved=field('조회일(내려받은 날, KST) ',Object.assign(document.createElement('input'),{type:'date',required:true,value:new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date())}));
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
      const csv_text=await f.text();
      const result=await api('/api/trends-explore/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
        csv_text,file_name:f.name,retrieved_on:retrieved.value,geo:geo.value,period_label:period.value,search_property:property.value,
        food_ids:[...foodSelect.selectedOptions].map(o=>o.value),note:note.value})});
      message.textContent=`가져옴: ${gtxKinds[result.imported.kind]||result.imported.kind} · ${result.imported.rows}행 · 검색어 ${result.imported.query.terms.join(', ')||'—'}`;
      form.reset();await refreshTrendsExploreList();
    }catch(e){message.textContent='가져오지 못했습니다: '+e.message;}
    finally{submit.disabled=false;}
  };
  const list=node('div');list.id='trends-explore-list';
  panel.append(form,message,list);
  await refreshTrendsExploreList();
}
async function refreshTrendsExploreList(){
  const list=document.getElementById('trends-explore-list');if(!list)return;
  try{
    const data=await api('/api/trends-explore');
    const rows=data.items.map(r=>{
      const row=node('div',undefined,'gtx-row');
      row.append(node('strong',`${gtxKinds[r.kind]||r.kind} · ${r.query.terms.join(', ')||'—'}`),
        node('span',` 지역 ${r.query.geo} · ${r.query.period_label} · ${gtxProperties[r.query.search_property]||r.query.search_property} · 조회일 ${r.query.retrieved_on} · ${r.rows}행 · 음식 ${r.food_ids.length}개 연결 · 파일 ${r.file.name}`));
      const del=node('button','삭제');del.type='button';
      del.onclick=async()=>{if(!confirm('이 가져오기를 삭제할까요? (Google 원본과 무관)'))return;
        try{await api('/api/trends-explore/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({import_id:r.import_id})});}catch(e){alert(e.message);}
        await refreshTrendsExploreList();};
      row.append(del);return row;});
    list.replaceChildren(node('h3',`가져온 파일 ${data.items.length}개`+(data.unreadable_files?` · 읽을 수 없는 파일 ${data.unreadable_files}개`:'')),...rows);
  }catch(e){list.replaceChildren(node('p','목록을 불러오지 못했습니다: '+e.message,'error'));}
}
document.addEventListener('DOMContentLoaded',refreshTrendsExplore);
