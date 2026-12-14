'use strict';
const main=document.querySelector('main'),status=document.querySelector('#announce');
const q=s=>document.querySelector(s);
const H=(v='')=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const enc=encodeURIComponent, nf=new Intl.NumberFormat('ko-KR');
const count=x=>typeof x==='number'?nf.format(x):'—';
const validFood=x=>/^FOOD_[A-Za-z0-9_-]{1,115}$/.test(x||'');
const validNo=x=>/^\d{1,20}$/.test(x||'');
const PHOTO={
 FOOD_713c8ca555e84a759e240c6866869064:'assets/asset-5.webp',
 FOOD_3007c29a43654e0fb9571c2a2c8c1c86:'assets/asset-6.webp',
 FOOD_8a50b4db087f4f6bb4240bbec77852c9:'assets/pizza-seolgi.webp',
 FOOD_fb8431149850473d9a3f81c1508c25a6:'assets/tanghulu.webp',
 FOOD_49438d4a6bb0463b9f85a82080f599e2:'assets/yakgwa.webp'
};
const tail='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg>';
const areaDefault='군산대학교';
let term='',trend='popular',seq=0;
const picked=new Map();
const cache=new Map();
const base='/api/v1/';
function api(path){
 if(!cache.has(path))cache.set(path,fetch(base+path,{headers:{Accept:'application/json'}}).then(async r=>{if(!r.ok)throw Error('HTTP '+r.status);return (await r.json()).data;}).catch(e=>{cache.delete(path);throw e;}));
 return cache.get(path);
}
const say=t=>{status.textContent=t};
const back=(path,label)=>'<a class="back" href="#'+path+'">‹ '+H(label)+'</a>';
const fail=text=>'<div class="box error" role="alert">'+H(text)+'<br><button class="btn alt" data-retry>다시 불러오기</button></div>';
const note=text=>'<p class="note">'+H(text)+'</p>';
const foodLink=(id,name,meta='',number='')=>validFood(id)?'<a class="row" href="#food/'+id+'"><span class="title"><strong>'+H(name)+'</strong>'+(meta?'<small>'+H(meta)+'</small>':'')+'</span>'+(number?'<span class="n">'+H(number)+'</span>':'')+tail+'</a>':'';
const pic=f=>PHOTO[f.food_id]?'<figure><img src="'+PHOTO[f.food_id]+'" alt="" width="520" height="360" decoding="async"></figure>':'';
let pendingRoute='', pendingBookmark='';
const bookmarkIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4h12v16l-6-4-6 4z"/></svg>';
function bookmarkText(button,on){
 button.setAttribute('aria-pressed',String(on));
 button.innerHTML=bookmarkIcon+(on?'스크랩 완료':'기사 스크랩');
}
async function toggleBookmark(button){
 const id=button.dataset.bookmark;
 if(!validFood(id))return;
 const enabled=button.getAttribute('aria-pressed')!=='true';
 button.disabled=true;
 try{
  await accountApi('bookmarks',{id,enabled});
  if(button.isConnected)bookmarkText(button,enabled);
  say(enabled?'기사를 스크랩했어요.':'스크랩을 해제했어요.');
 }catch(err){
  if(!button.isConnected)return;
  if(err.status===401){pendingRoute='food/'+id;pendingBookmark=id;location.hash='login';}
  else say(err.message||'저장하지 못했어요. 다시 시도해 주세요.');
 }finally{button.disabled=false;}
}
// Production (2026-12-15 integration): the service runs no account server (/studio-api/ is the local demo's). Then Scrap
// and comparison notes stay in this browser only (localStorage), and sign-in features say they are not offered.
let localAccount=false;
const LOCAL_KEY='mz-news-device-v1';
function deviceStore(){try{const s=JSON.parse(localStorage.getItem(LOCAL_KEY));return s&&Array.isArray(s.bookmarks)&&Array.isArray(s.reviews)?s:{bookmarks:[],reviews:[]};}catch{return {bookmarks:[],reviews:[]};}}
function deviceSave(s){try{localStorage.setItem(LOCAL_KEY,JSON.stringify(s));}catch{throw Object.assign(new Error('이 브라우저에 저장할 수 없어요.'),{status:507});}}
function deviceApi(path,body){
 const s=deviceStore(), same=r=>r.id===body.id&&r.ids.join()===body.ids.join();
 if(path==='session')return {email:null,mail_enabled:false,device:true};
 if(path==='bookmarks'){if(body&&validFood(body.id)){const set=new Set(s.bookmarks);if(body.enabled)set.add(body.id);else set.delete(body.id);s.bookmarks=[...set];deviceSave(s);}return s.bookmarks;}
 if(path==='reviews'){if(body){s.reviews=[{id:body.id,ids:body.ids,names:body.ids,reason:body.reason}].concat(s.reviews.filter(r=>!same(r)));deviceSave(s);}return s.reviews;}
 if(path==='delete-review'){s.reviews=s.reviews.filter(r=>!same(r));deviceSave(s);return s.reviews;}
 throw Object.assign(new Error('이 서비스는 계정 기능을 제공하지 않아요. 스크랩과 비교 메모는 이 기기에만 저장돼요.'),{status:501});
}
async function accountApi(path, body){
 if(localAccount)return deviceApi(path,body);
 let response,data;
 try{
  response=await fetch('/studio-api/'+path,body===undefined?{cache:'no-store'}:{
    method:'POST',headers:{'Content-Type':'application/json','X-MZ-Studio':'1'},body:JSON.stringify(body)
  });
  data=await response.json();
 }catch{localAccount=true;return deviceApi(path,body);}
 if([404,405,501].includes(response.status)&&!data?.data){localAccount=true;return deviceApi(path,body);}
 if(!response.ok)throw Object.assign(new Error(data.error?.message||'다시 시도해 주세요.'),{status:response.status});
 return data.data;
}
function accountLabel(email){
 q('#account-link').textContent=email?'내 계정':'로그인';
 const brand=q('.app-name');
 brand.href=email?'#home':'#login';
 brand.setAttribute('aria-label',email?'MZ제조기 홈':'MZ제조기 로그인');
}
async function session(){
 const result=await accountApi('session');mailEnabled=Boolean(result.mail_enabled);
 if(result.device){q('#account-link').textContent='이 기기 저장';q('#account-link').href='#saved';return '이 기기';}
 accountLabel(result.email);return result.email
}
function requireLogin(){
 const here=location.hash.slice(1);
 if(here==='saved'||here.startsWith('compare/'))pendingRoute=here;
 location.hash='login';
}
function formError(form,message){form.querySelector('[role="alert"]').textContent=message;}
let mailEnabled=false;
function accountForm(mode,token){
 const signup=mode==='signup', label=signup?'회원가입':'로그인';
 view('<section class="simple">'+title(label)+'<form class="account-form block"><label class="field">이메일<input type="email" name="email" required maxlength="254" autocomplete="username"'+(signup?'':' placeholder="email@example.com" autocapitalize="none"')+'></label><label class="field">비밀번호<input type="password" name="password" required '+(signup?'minlength="15" ':'')+'maxlength="128" autocomplete="'+(signup?'new-password':'current-password')+'"></label>'+(signup?'<label class="field">비밀번호 확인<input type="password" name="confirmation" required minlength="15" maxlength="128" autocomplete="new-password"></label>'+note('15자 이상으로 만들어 주세요.'):'')+'<p class="form-error" role="alert"></p><button class="btn dark">'+label+'</button></form><div class="inline-actions"><a class="relation" href="#'+(signup?'login':'signup')+'">'+(signup?'로그인하기':'회원가입')+'</a>'+(!signup&&mailEnabled?'<a class="relation" href="#forgot">비밀번호 찾기</a>':'')+'</div></section>',token,true);
 const form=q('.account-form');
 form.onsubmit=async e=>{
   e.preventDefault();const submit=form.querySelector('button');formError(form,'');
   if(signup&&form.elements.confirmation.value!==form.elements.password.value){formError(form,'두 비밀번호가 같지 않아요.');form.elements.confirmation.focus();return;}
   submit.disabled=true;
   try{
     const result=await accountApi(mode,{email:form.elements.email.value,password:form.elements.password.value});
     if(token!==seq)return;
     if(result.verification_required){
       view('<section class="simple">'+title('이메일을 확인해 주세요')+note('메일의 링크를 열면 가입이 완료돼요. 메일이 안 보이면 스팸함도 확인해 주세요.')+'<a class="relation" href="#login">로그인으로 돌아가기</a></section>',token,true);
       return;
     }
     await afterSignIn(result.email,token);
   }catch(err){if(token===seq)formError(form,err.message||'연결을 확인해 주세요.');}
   finally{submit.disabled=false;}
 };
}
async function afterSignIn(email,token){
 accountLabel(email);
 if(token!==seq)return;
 const to=pendingRoute||'saved', bookmark=pendingBookmark;pendingRoute='';pendingBookmark='';
 if(bookmark){
   try{await accountApi('bookmarks',{id:bookmark,enabled:true});say('기사를 스크랩했어요.');}
   catch{say('로그인했어요. 기사에서 스크랩을 다시 눌러 주세요.');}
 }
 if(token===seq)location.hash=to;
}
const validToken=key=>/^[A-Za-z0-9_-]{43}$/.test(key||'');
function confirmEmail(key,token){
 if(!validToken(key)){view(title('잘못된 확인 링크')+back('login','로그인'),token,true);return;}
 view('<section class="simple">'+title('이메일 확인')+note('가입할 때 쓴 비밀번호를 입력하면 계정이 활성화돼요.')+'<form class="account-form block"><label class="field">가입할 때 쓴 비밀번호<input name="password" type="password" autocomplete="current-password" required maxlength="128"></label><p class="form-error" role="alert"></p><button class="btn dark">가입 완료</button></form></section>',token,true);
 const form=q('.account-form');
 form.onsubmit=async e=>{
  e.preventDefault();const button=form.querySelector('button');button.disabled=true;formError(form,'');
  try{const result=await accountApi('verify',{token:key,password:form.elements.password.value});
   if(token===seq){history.replaceState(null,'','#login');await afterSignIn(result.email,token);}
  }catch(err){if(token===seq)formError(form,err.message);}finally{button.disabled=false;}
 };
}
function recover(mode,key,token){
 const reset=mode==='reset';
 if(reset&&!validToken(key)){view(title('잘못된 재설정 링크')+back('forgot','다시 요청하기'),token,true);return;}
 view('<section class="simple">'+title(reset?'새 비밀번호':'비밀번호 찾기')+'<form class="account-form block">'+(reset?'<label class="field">새 비밀번호<input name="password" type="password" autocomplete="new-password" required minlength="15" maxlength="128"></label><label class="field">비밀번호 확인<input name="confirmation" type="password" autocomplete="new-password" required minlength="15" maxlength="128"></label>':'<label class="field">가입한 이메일<input type="email" name="email" required maxlength="254" autocomplete="username"></label>')+'<p role="alert" class="form-error"></p><button class="btn dark">'+(reset?'비밀번호 변경':'재설정 링크 요청')+'</button></form>'+back('login','로그인')+'</section>',token,true);
 const form=q('.account-form');
 form.onsubmit=async e=>{
   e.preventDefault();formError(form,'');const submit=form.querySelector('button');submit.disabled=true;
   try{
     if(reset){
       const password=form.elements.password.value;
       if(password!==form.elements.confirmation.value){formError(form,'두 비밀번호가 같지 않아요.');return;}
       await accountApi('reset',{token:key,password});if(token===seq){say('비밀번호를 변경했어요.');location.replace('#login');}
     }else{
       await accountApi('request-reset',{email:form.elements.email.value});
       if(token===seq)view(title('이메일을 확인해 주세요')+note('등록된 이메일이라면 재설정 링크가 도착해요.')+back('login','로그인'),token,true);
     }
   }catch(err){if(token===seq)formError(form,err.message);}
   finally{submit.disabled=false;}
 };
}
let accountNotice='';
async function accountView(token){
 view(title('내 계정'),token,true);
 try{
  const email=await session();if(token!==seq)return;
  if(!email){accountForm('login',token);return;}
  view(`<section class="account-page" aria-labelledby="account-title">
   <h1 id="account-title" tabindex="-1">내 계정</h1>
   <div class="account-profile">
    <span class="account-avatar" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.2"/><path d="M5 20v-1a7 7 0 0 1 14 0v1"/></svg></span>
    <div><span class="account-email-label">로그인 이메일</span><p class="account-email">${H(email)}</p></div>
   </div>
   <div class="account-actions">
    <a class="account-row" href="#account/password"><span class="account-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v2"/></svg></span><span><strong>비밀번호 변경</strong></span><span class="account-next" aria-hidden="true">›</span></a>
    <button type="button" class="account-row" id="logout"><span class="account-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 4H5v16h7m4-12 4 4-4 4m4-4H9"/></svg></span><span><strong>로그아웃</strong></span><span class="account-next" aria-hidden="true">›</span></button>
   </div>
   <p class="form-error account-alert" id="account-error" role="alert"></p>
   ${accountNotice?'<p class="account-success" role="status">'+H(accountNotice)+'</p>':''}
   <a class="account-remove-link" href="#account/delete">계정 삭제 <span aria-hidden="true">›</span></a>
  </section>`,token,true);
  accountNotice='';
  q('#logout').onclick=async()=>{try{await accountApi('logout',{});accountLabel(null);pendingRoute='';picked.clear();if(token===seq)location.hash='home';}catch(err){if(token===seq)q('#account-error').textContent=err.message;}};
 }catch{view(title('내 계정')+fail('계정 정보를 불러오지 못했어요.'),token);}
}
async function accountSettings(mode,token){
 const removing=mode==='delete', label=removing?'계정 삭제':'비밀번호 변경';
 const goBack=back('account','내 계정');
 view('<section class="account-page">'+goBack+title(label)+'</section>',token,true);
 try{
  const email=await session();if(token!==seq)return;
  if(!email){pendingRoute='account/'+mode;location.hash='login';return;}
  view('<section class="account-page account-settings">'+goBack+title(label)+
   '<p class="note">'+(removing?'계정을 삭제하면 저장한 기사와 비교 메모를 복구할 수 없어요.':'비밀번호를 변경하면 다른 기기에서는 다시 로그인해야 해요.')+'</p>'+
   '<form class="account-form block" id="account-settings-form"><label class="field">현재 비밀번호<input type="password" name="current" required maxlength="128" autocomplete="current-password"></label>'+
   (removing?'':'<label class="field">새 비밀번호<input type="password" name="next" required minlength="15" maxlength="128" autocomplete="new-password"><small>15자 이상</small></label><label class="field">새 비밀번호 확인<input type="password" name="confirm" required minlength="15" maxlength="128" autocomplete="new-password"></label>')+
   '<p class="form-error" role="alert"></p><div class="inline-actions"><a class="btn alt" href="#account">취소</a><button type="submit" class="btn '+(removing?'account-destructive':'dark')+'">'+(removing?'계정과 기록 삭제':'비밀번호 저장')+'</button></div></form></section>',token,true);
  const form=q('#account-settings-form');
  form.onsubmit=async e=>{
   e.preventDefault();
   const {current,next,confirm}=form.elements, submit=form.querySelector('button');
   formError(form,'');
   if(!removing&&next.value!==confirm.value){formError(form,'새 비밀번호가 서로 달라요.');confirm.focus();return;}
   submit.disabled=true;
   try{
    if(removing){
     await accountApi('delete-account',{password:current.value});
     accountLabel(null);pendingRoute='';pendingBookmark='';picked.clear();
     if(token===seq){say('계정과 저장 기록을 삭제했어요.');location.hash='home';}
    }else{
     await accountApi('change-password',{current:current.value,password:next.value});
     if(token===seq){accountNotice='비밀번호를 변경했어요.';say(accountNotice);location.hash='account';}
    }
   }catch(err){
    if(token===seq){
     if(err.status===401){pendingRoute='account/'+mode;location.hash='login';}
     else formError(form,err.message);
    }
   }finally{submit.disabled=false;}
  };
 }catch{view('<section class="account-page">'+goBack+title(label)+fail('계정 정보를 불러오지 못했어요.')+'</section>',token);}
}
function privacy(token){
 view('<article class="simple">'+title('개인정보 안내')+'<section class="article-section"><h2>무엇을 저장하나요?</h2><p>이메일, 로그인에 필요한 정보, 본인이 저장한 기사와 제품 비교 메모를 계정별로 보관해요. 비밀번호는 원문이 아닌 해시로 저장해요.</p></section><section class="article-section"><h2>지도와 공개 데이터</h2><p>근처 가게 탭은 위치 권한을 요청하지 않아요. 지도와 가게 검색은 카카오맵을 사용해요. 카카오맵을 불러오지 못하면 OpenStreetMap의 배경 지도와 기존 학교 주변 가게 목록을 표시해요. 외부 지도 링크를 누르면 해당 서비스로 이동해요. 식품안전나라와 메뉴 관측 자료는 팀 서비스의 공개 데이터를 조회해요.</p></section><section class="article-section"><h2>내 기록 지우기</h2><p>내 계정에서 계정을 삭제하면 로그인 정보, 기사 스크랩과 비교 메모가 함께 지워져요.</p><a class="relation" href="#account">내 계정</a></section></article>',token,true);
}

function selection(id){if(!picked.has(id))picked.set(id,new Set());return picked.get(id)}
function route(){return (location.hash.slice(1)||'home').split('/')}
let lastPageMotion=0;
function view(html,token,focus=false){
 if(token!==seq)return false;
 main.innerHTML=html;
 main.setAttribute('aria-busy','false');
 if(focus)main.querySelector('h1')?.focus();
 if(lastPageMotion!==token&&main.querySelector('.welcome,#leaderboard,.article-head,.article-lead')){
   lastPageMotion=token;
   if(!matchMedia('(prefers-reduced-motion: reduce)').matches){
     [...main.children].slice(0,3).forEach(el=>el.animate?.([{opacity:.72,transform:'translateY(5px)'},{opacity:1,transform:'translateY(0)'}],{duration:210,easing:'ease-out'}));
   }
 }
 return true;
}
function title(t){return '<h1 tabindex="-1">'+H(t)+'</h1>'}
const catalog=()=>api('foods?limit=20').then(x=>x.items||[]);
const LIST_LABEL={rising:'지금 뜨는',sustained:'꾸준한 인기'};
const asRow=(x,list)=>({rank:x.rank,list,food:{food_id:x.food_id,canonical_name:x.name},movement:x.movement,
 current:{value:typeof x.posts_7d==='number'?Math.round(x.posts_7d):null,coverage:x.posts_7d_estimated?'ESTIMATED':'COMPLETE'},
 growth_rate:typeof x.growth_rate==='number'&&x.previous_72h?x.growth_rate:null,rising_basis:x.rising_basis,posts_3d:x.posts_3d});
// GET /trends/top: data.rising and data.sustained, each {status, items, basis, ranked_by}; an item is in one list only
const ranks=()=>api('trends/top?limit=10').then(d=>({top:d,items:[...(d.rising?.items||[]).map(x=>asRow(x,'rising')),...(d.sustained?.items||[]).map(x=>asRow(x,'sustained'))]}));
const supply=id=>api('foods/'+id+'/public-supply');
const trendOf=id=>api('foods/'+id+'/trend').then(x=>x?.v2||null);
const foodInfo=id=>api('foods/'+id);
// Presentation mode (2026-12-15, one-off for the final presentation; owner request "발표용 최종 데이터 적용"): the two lists, the
// News carousel and the rank charts read an attributed external snapshot (먹핑, trendplace.co.kr, retrieved 2026-12-15) as it
// is: ranks and TOP10 day counts only, never turned into post counts. The service's own evaluation (/trends/top) is not read
// for the lists in this mode, so it cannot overwrite the snapshot. Add ?live=1 to the address for the service's own lists.
const PRESENT=!/[?&]live=1(&|$)/.test(location.search);
const SNAPSHOT_URL='presentation/mukping_snapshot_2026-12-15.json';
const nameKey=x=>String(x??'').replace(/\s+/g,'').toLowerCase();
const validExt=x=>/^[mr][0-9]{1,6}$/.test(x||'');
let presentCache=null;
function presentation(){
 if(!presentCache)presentCache=Promise.all([
   fetch(SNAPSHOT_URL,{cache:'no-cache',headers:{Accept:'application/json'}}).then(r=>{if(!r.ok)throw Error('HTTP '+r.status);return r.json();}),
   api('foods?limit=100').then(x=>x.items||[]).catch(()=>[])
  ]).then(([snap,foods])=>classify(snap,foods)).catch(e=>{presentCache=null;throw e;});
 return presentCache;
}
// 지금 뜨는: in the latest main ranking and new (NEW), moved up (UP_n) or not in TOP10 during the report's prior period; then the
// report's new entries (prior period 0 days, recent period >= 1 day) that are not in the latest main ranking.
// 꾸준한 인기: in TOP10 on at least half of the recorded days of both report periods. A food is in one list only.
function classify(snap,foods){
 const own=new Map();
 for(const f of foods)for(const n of [f.canonical_name,...(f.aliases||[])])if(validFood(f.food_id)&&!own.has(nameKey(n)))own.set(nameKey(n),f.food_id);
 const rep=snap.report||{}, half=p=>Math.max(1,Math.ceil((p?.recorded_days||0)/2));
 const steady=r=>!!r&&r.prior_top10_days>=half(rep.prior_period)&&r.recent_top10_days>=half(rep.recent_period);
 const fresh=r=>!!r&&r.prior_top10_days===0&&r.recent_top10_days>0;
 const all=new Map(), add=(name,home,report,id)=>{const k=nameKey(name);if(k&&!all.has(k))all.set(k,{id,name,food_id:own.get(k)||null,home,report});};
 const reportBy=new Map((rep.items||[]).map(r=>[nameKey(r.name),r]));
 [...(snap.homepage?.items||[])].filter(h=>Number.isInteger(h.rank)).sort((a,b)=>a.rank-b.rank)
  .forEach(h=>add(h.name,h,reportBy.get(nameKey(h.name))||null,'m'+String(h.source_id??'').replace(/\D/g,'').slice(0,6)));
 (rep.items||[]).forEach((r,i)=>add(r.name,null,r,'r'+(i+1)));
 const items=[...all.values()], days=x=>x.report.prior_top10_days+x.report.recent_top10_days;
 const sustained=items.filter(x=>steady(x.report)).sort((a,b)=>days(b)-days(a)||(a.home?.rank??99)-(b.home?.rank??99));
 const rising=[...items.filter(x=>x.home&&!steady(x.report)&&(/^(NEW|UP_\d+)$/.test(x.home.movement_label||'')||fresh(x.report))),
  ...items.filter(x=>!x.home&&fresh(x.report)).sort((a,b)=>(a.report.report_latest_rank??99)-(b.report.report_latest_rank??99))];
 rising.forEach((x,i)=>{x.list='rising';x.rank=i+1;});
 sustained.forEach((x,i)=>{x.list='sustained';x.rank=i+1;});
 const listed=[...rising,...sustained];
 return {s:snap,rising,sustained,listed,byId:new Map(items.map(x=>[x.id,x])),byFood:new Map(listed.filter(x=>x.food_id).map(x=>[x.food_id,x]))};
}
const MOVE=m=>m==='NEW'?'NEW':/^UP_\d+$/.test(m||'')?'▲'+m.slice(3):/^DOWN_\d+$/.test(m||'')?'▼'+m.slice(5):'';
const extHref=x=>x.food_id?'#food/'+x.food_id:'#ext/'+x.id;
const isoDay=n=>new Date(n*864e5).toISOString().slice(0,10);
function extBadge(x){
 if(x.list==='sustained'&&x.report)return '<span class="story-trend flat" title="먹핑 인사이트 리포트 · 직전 기간 → 최근 기간 TOP10에 든 날">TOP10 '+H(x.report.prior_top10_days)+'일→'+H(x.report.recent_top10_days)+'일</span>';
 if(x.home){const m=MOVE(x.home.movement_label);return '<span class="story-trend '+(m?'up':'flat')+'" title="먹핑 메인 순위">'+H(x.home.rank)+'위'+(m?' '+H(m):'')+'</span>';}
 return '<span class="story-trend up" title="먹핑 인사이트 리포트 최근 기간 순위">리포트 '+H(x.report?.report_latest_rank??'—')+'위</span>';
}
function extSummary(x,snap){
 const rep=snap.report||{}, p=rep.prior_period||{}, r=rep.recent_period||{}, h=x.home, m=h?.movement_label||'';
 const lead=h?'먹핑 메인 순위 '+h.rank+'위('+kst(snap.homepage?.as_of)+' 기준)'+(m==='NEW'?'로 새로 들어왔어요.':/^UP_\d+$/.test(m)?'로 '+m.slice(3)+'계단 올랐어요.':'예요.')
  :x.report?'먹핑 인사이트 리포트 최근 기간 '+(x.report.report_latest_rank??'—')+'위예요.':'';
 const period=x.report?' TOP10에 든 날은 직전 기간('+shortDate(p.start)+'–'+shortDate(p.end)+') '+x.report.prior_top10_days+'일, 최근 기간('+shortDate(r.start)+'–'+shortDate(r.end)+') '+x.report.recent_top10_days+'일이에요.':'';
 return lead+period;
}
function rankChart(x,snap){
 const day=d=>Date.parse(d+'T00:00:00Z')/864e5;
 const pts=(x.home?.detail_rank_history||[]).filter(p=>/^\d{4}-\d{2}-\d{2}$/.test(p.date||'')&&Number.isInteger(p.rank)).sort((a,b)=>a.date<b.date?-1:1);
 const mainDay=String(snap.homepage?.as_of||'').slice(0,10), mainRank=x.home?.rank, hasMain=Number.isInteger(mainRank)&&/^\d{4}-\d{2}-\d{2}$/.test(mainDay);
 if(!pts.length&&!hasMain)return '<p class="box">날짜별 순위 기록이 없는 메뉴예요. 아래 기간별 비교를 봐 주세요.</p>';
 const all=[...pts.map(p=>day(p.date)),...(hasMain?[day(mainDay)]:[])], d0=Math.min(...all), d1=Math.max(...all);
 const W=600,HT=196,L=40,R=18,T=28,B=18;
 const X=d=>d1===d0?(L+W-R)/2:L+(d-d0)/(d1-d0)*(W-L-R), Y=r=>T+(Math.min(10,Math.max(1,r))-1)/9*(HT-T-B);
 const f=n=>n.toFixed(1);
 const grid=[1,5,10].map(r=>'<path d="M'+L+' '+f(Y(r))+'H'+(W-R)+'" stroke="#dfcfca" fill="none"/><text x="'+(L-8)+'" y="'+f(Y(r)+4)+'" text-anchor="end" font-size="12" fill="#8a7570">'+r+'위</text>').join('');
 let lines='';
 for(let i=1;i<pts.length;i++){const a=pts[i-1],b=pts[i];if(day(b.date)-day(a.date)===1)lines+='<path d="M'+f(X(day(a.date)))+' '+f(Y(a.rank))+'L'+f(X(day(b.date)))+' '+f(Y(b.rank))+'" stroke="#ad3047" stroke-width="2.2" fill="none"/>';}
 const dots=pts.map(p=>'<circle cx="'+f(X(day(p.date)))+'" cy="'+f(Y(p.rank))+'" r="5" fill="#ad3047"><title>'+H(p.date)+' · '+H(p.rank)+'위 (상세 페이지 기록)</title></circle><text x="'+f(X(day(p.date)))+'" y="'+f(Y(p.rank)-9)+'" text-anchor="middle" font-size="11" fill="#5c4944">'+H(p.rank)+'</text>').join('');
 const mx=hasMain?f(X(day(mainDay))):'', my=hasMain?f(Y(mainRank)):'';
 const mark=hasMain?'<rect x="'+f(X(day(mainDay))-7)+'" y="'+f(Y(mainRank)-7)+'" width="14" height="14" transform="rotate(45 '+mx+' '+my+')" fill="none" stroke="#1f1a17" stroke-width="1.6"><title>'+H(mainDay)+' · 메인 순위 '+H(mainRank)+'위</title></rect>':'';
 const label=pts.map(p=>p.date.slice(5)+' '+p.rank+'위').join(', ')+(hasMain?' · 메인 순위 '+mainRank+'위':'');
 return '<svg class="bar-chart rank-chart" viewBox="0 0 '+W+' '+HT+'" role="img" aria-label="'+H(x.name+' 먹핑 날짜별 순위: '+label)+'">'+grid+lines+dots+mark+'</svg><div class="chart-axis"><span>'+shortDate(isoDay(d0))+'</span><span>'+shortDate(isoDay(d1))+'</span></div><p class="chart-label">● 상세 페이지의 날짜별 순위(위쪽이 1위)'+(hasMain?' · ◇ 메인 순위 '+shortDate(mainDay):'')+' · 기록이 없는 날은 비워 둬요(순위 밖이라는 뜻 아님) · 선은 이어진 날짜만 연결</p>';
}
function periodChart(x,snap){
 if(!x.report)return '<p class="box">인사이트 리포트에 없는 메뉴예요.</p>';
 const rep=snap.report||{};
 const rows=[['직전 기간',rep.prior_period||{},x.report.prior_top10_days],['최근 기간',rep.recent_period||{},x.report.recent_top10_days]];
 return '<div class="period-bars">'+rows.map(([label,per,n])=>{const max=per.recorded_days||0, pct=max?Math.min(100,Math.round(100*n/max)):0;
  return '<div class="period-row"><span>'+H(label)+'<small>'+shortDate(per.start)+'–'+shortDate(per.end)+'</small></span><span class="period-track" role="img" aria-label="'+H(label+' TOP10 '+n+'일 / 기록된 '+max+'일')+'"><i style="width:'+pct+'%"></i></span><b>'+H(n)+'<small>/'+H(max)+'일</small></b></div>';}).join('')+
  '</div><p class="chart-label">먹핑 인사이트 리포트 · 기간 중 순위가 기록된 날 가운데 TOP10에 든 날 수'+(x.report.report_latest_rank?' · 리포트 최신 순위 '+H(x.report.report_latest_rank)+'위':'')+'</p>';
}
function extSection(x,snap){
 return '<section id="ext-rank" class="article-section"><h2>먹핑 순위 추이</h2><span class="figure-label">날짜별 순위</span>'+rankChart(x,snap)+'<span class="figure-label">기간별 TOP10 진입 일수</span>'+periodChart(x,snap)+'</section>';
}
function extSource(x,snap){
 const rep=snap.report||{}, p=rep.prior_period||{}, r=rep.recent_period||{};
 const link=(url,label)=>/^https:\/\/trendplace\.co\.kr\//.test(url||'')?'<a href="'+H(url)+'" target="_blank" rel="noopener noreferrer">'+H(label)+'</a>':H(label);
 return '<div class="source-note ext-source"><strong>출처 · '+H(snap.source||'먹핑')+'</strong><p>메인 순위 '+H(kst(snap.homepage?.as_of))+' 기준('+link(snap.homepage?.source_url,'trendplace.co.kr')+') · 인사이트 리포트 직전 기간 '+shortDate(p.start)+'–'+shortDate(p.end)+', 최근 기간 '+shortDate(r.start)+'–'+shortDate(r.end)+'('+link(rep.source_url,'insights')+')'+
  (x?.home?.detail_history_last_date?' · 날짜별 순위는 '+shortDate(x.home.detail_history_last_date)+'까지('+link(x.home.detail_url,'상세 페이지')+')':'')+' · 수집일 '+H(snap.retrieval_date)+'</p><p>외부 서비스의 순위예요. MZ제조기 점수, SNS 게시물 수, 판매량이 아니에요.</p></div>';
}
function extFacts(x){
 const r=x.report;
 return (x.home?'<div><strong>'+H(x.home.rank)+'<small>위</small></strong><span>먹핑 메인 순위</span></div>':'<div><strong>'+H(r?.report_latest_rank??'—')+'<small>위</small></strong><span>먹핑 리포트 순위</span></div>')+
  (r?'<div><strong>'+H(r.recent_top10_days)+'<small>일</small></strong><span>최근 기간 TOP10</span></div>':'<div><strong>'+H(MOVE(x.home?.movement_label)||'—')+'</strong><span>순위 변동</span></div>');
}
function extRow(x){
 const photo=x.food_id&&PHOTO[x.food_id];
 return '<a class="story-row" data-story-id="'+H(x.food_id||x.id)+'" href="'+H(extHref(x))+'"><span class="story-rank" aria-label="'+H(x.rank)+'위">'+H(x.rank)+'</span>'+(photo?'<img src="'+photo+'" alt="" width="64" height="48" loading="lazy">':'')+'<span class="story-row-name"><strong>'+H(x.name)+'</strong>'+extBadge(x)+'</span><svg class="story-arrow" aria-hidden="true" viewBox="0 0 20 20"><path d="m7 4 6 6-6 6" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></a>';
}
const slideOf=x=>({rank:x.rank,list:x.list,food:{food_id:x.food_id||'',canonical_name:x.name},ext:x});
const kst=iso=>{const t=Date.parse(iso||'');if(!Number.isFinite(t))return '';const d=new Date(t+9*3600e3);return (d.getUTCMonth()+1)+'월 '+d.getUTCDate()+'일 '+String(d.getUTCHours()).padStart(2,'0')+':'+String(d.getUTCMinutes()).padStart(2,'0');};
const takeTotal=x=>x?.counts?.products;
const observed=x=>typeof x?.current?.value==='number';
const estimated=x=>x?.current?.coverage==='ESTIMATED';   // fewer than 7 whole days read: the daily mean x 7
const shortDate=x=>x?H(x.slice(5).replace('-','.')):'';
const periodLabel=b=>b?.period?.start_date?shortDate(b.period.start_date)+'–'+shortDate(b.period.end_date):'';
function delta(item){
 if(!item)return '';
 if(item.rising_basis==='NEW_INTEREST')return '<span class="story-trend no-compare" title="비교할 앞 3일이 아직 없어 새 관심 규모로 판단">새 관심</span>';
 const g=item.growth_rate;
 if(typeof g!=='number'||!Number.isFinite(g))return '<span class="story-trend no-compare" title="최근 3일과 그 앞 3일을 비교할 수 없음">비교 전</span>';
 const pct=Math.round(g*100);
 if(pct===0)return '<span class="story-trend flat" aria-label="최근 3일, 그 앞 3일과 비슷함" title="변화 없음">—</span>';
 const up=pct>0, desc='최근 3일 게시물이 그 앞 3일보다 '+Math.abs(pct)+'% '+(up?'증가':'감소');
 return '<span class="story-trend '+(up?'up':'down')+'" aria-label="'+H(desc)+'" title="'+H(desc)+'"><span aria-hidden="true">'+(up?'▲':'▼')+' '+H(Math.abs(pct))+'%</span></span>';
}
function measure(x){return observed(x)?count(x.current.value)+'건'+(estimated(x)?'(추정)':''):'—'}
function chart(v2,span=30){
 const days=(v2?.days||[]).slice(-span);
 const val=d=>d.state==='COMPLETE'&&typeof d.posts==='number'?d.posts:null;
 if(!days.some(d=>val(d)!==null))return '<p class="box">표시할 일별 관측 기록이 아직 없어요.</p>';
 const max=Math.max(1,...days.map(val).filter(v=>v!==null)), step=600/days.length;
 return '<svg class="bar-chart" viewBox="0 0 600 180" role="img" aria-label="최근 '+days.length+'일 Instagram 일별 게시물. 하루 전체를 읽지 못한 날은 빈칸"><path d="M0 166H600 M0 92H600 M0 18H600" fill="none" stroke="#dfcfca"/>'+days.map((d,i)=>{
   const v=val(d), x=(i*step).toFixed(1), w=Math.max(1,step-3).toFixed(1);
   if(v===null)return d.state==='LIMITED'?'<rect x="'+x+'" y="160" width="'+w+'" height="6" fill="#e8d9d4"><title>'+H(d.date)+' · 일부만 읽음(값 없음)</title></rect>':'';
   const h=Math.max(1,v/max*148);
   return '<rect x="'+x+'" y="'+(166-h).toFixed(1)+'" width="'+w+'" height="'+h.toFixed(1)+'" fill="'+(i>=days.length-7?'#ad3047':'#c5aaa2')+'"><title>'+H(d.date)+' · '+count(v)+'건</title></rect>';
 }).join('')+'</svg><div class="chart-axis"><span>'+shortDate(days[0]?.date)+'</span><span>'+shortDate(days.at(-1)?.date)+'</span></div><p class="chart-label">Instagram 직접 검색 게시물(KST 하루) · 최근 7일은 붉은색 · 빈칸은 하루 전체를 읽지 못한 날(0 아님)</p>';
}
function rankLink(x){
 if(!validFood(x.food?.food_id))return '';
 return '<a class="rank" href="#food/'+x.food.food_id+'"><span class="index">'+H(x.rank)+'</span><span>'+H(x.food.canonical_name)+'</span><b>'+H(measure(x))+' '+delta(x)+'</b></a>';
}
function savedArticle(f){
 if(!validFood(f.food_id))return '';
 const photo=PHOTO[f.food_id];
 return '<a class="scrap-article" href="#food/'+H(f.food_id)+'"><span class="scrap-photo" aria-hidden="true">'+(photo?'<img src="'+photo+'" alt="" loading="lazy">':bookmarkIcon)+'</span><h3>'+H(f.canonical_name)+'</h3><span class="scrap-open" aria-hidden="true">›</span></a>';
}
function displayMeasure(x){
 return observed(x)?H(count(x.current.value))+'<small>건'+(estimated(x)?'(추정)':'')+'</small>':'—';
}
let stopLeaderboard=()=>{};
const leaderboardSlides=rows=>['rising','sustained'].flatMap(l=>rows.filter(x=>x.list===l&&validFood(x?.food?.food_id)).slice(0,5));
function leaderboardMarkup(slides){
 const multi=slides.length>1;
 return '<section id="leaderboard" class="leaderboard" aria-label="이번 주 메뉴 순위" aria-roledescription="캐러셀"><div id="rank-display"></div>'+(multi?'<div class="rank-controls"><button type="button" id="rank-toggle" class="rank-toggle" aria-controls="rank-display">일시정지</button><div class="rank-pages" role="group" aria-label="순위 선택"><button type="button" class="rank-arrow" data-rank-step="-1" aria-label="이전 메뉴">‹</button>'+slides.map((slide,i)=>'<button type="button" class="rank-page" data-rank-index="'+i+'" aria-label="'+H(LIST_LABEL[slide.list]||'')+' '+H(slide.rank||i+1)+'위 '+H(slide.food.canonical_name)+'">'+H(slide.rank||i+1)+'</button>').join('')+'<button type="button" class="rank-arrow" data-rank-step="1" aria-label="다음 메뉴">›</button></div></div>':'')+'</section>';
}
function setupLeaderboard(slides,token,pres=null){
 if(!slides.length)return;
 const carousel=q('#leaderboard'), stage=q('#rank-display'), toggle=q('#rank-toggle');
 const reduce=window.matchMedia('(prefers-reduced-motion: reduce)'), supportsAuto=slides.length>1;
 const images=new Map();
 const heroChart=slide=>slide.ext&&pres?Promise.resolve(rankChart(slide.ext,pres.s)):trendOf(slide.food.food_id).then(x=>chart(x,30));
 let photoRequest=0;
 for(const [i,slide] of slides.entries()){
   const id=slide.food.food_id, src=PHOTO[id];
   if(!src||images.has(id))continue;
   const image=new Image(520,360);
   image.alt='';
   if(i===0)image.fetchPriority='high';
   const photo={image,ready:false,loaded:false};
   images.set(id,photo);
   image.src=src;
   photo.pending=image.decode().then(()=>{photo.loaded=true;},()=>{}).finally(()=>{photo.ready=true;});
 }
 let index=0, timer, serial=0, finishSlide=()=>{}, running=supportsAuto&&!reduce.matches, hover=false, touch, stopped=false;
 const schedule=()=>{
   clearTimeout(timer);
   if(!stopped&&running&&!hover&&!touch&&!document.hidden)timer=setTimeout(()=>{move(index+1);schedule();},7000);
 };
 function runningState(value){
   running=supportsAuto&&value;
   if(toggle){toggle.textContent=running?'일시정지':'자동 재생';toggle.setAttribute('aria-label',running?'순위 자동 넘김 일시정지':'순위 자동 넘김 재생');}
   schedule();
 }
 function move(next,announce=false){
   if(stopped||seq!==token)return;
   const request=++photoRequest;
   const photo=images.get(slides[(next+slides.length)%slides.length].food.food_id);
   if(serial&&photo&&!photo.ready){
     photo.pending.then(()=>{if(request===photoRequest&&!stopped)move(next,announce);});
     return;
   }
   const direction=next<index?-1:1;
   const target=(next+slides.length)%slides.length;
   if(serial&&target===index)return;
   finishSlide();
   const outgoing=stage.firstElementChild;
   const focusWasInside=outgoing?.contains(document.activeElement);
   index=target;
   const version=++serial, slide=slides[index], f=slide.food, rank=slide.rank, name=H(f.canonical_name), link=slide.ext?extHref(slide.ext):'#food/'+f.food_id;
   const rankCaption=H(LIST_LABEL[slide.list]||'')+(rank?' · '+H(rank)+'위':'');
   const hasPhoto=photo&&(!photo.ready||photo.loaded);
   const visual=hasPhoto?'<figure></figure>':'<span class="rank-print" aria-hidden="true"><small>'+H(LIST_LABEL[slide.list]||'')+'</small><b>'+H(rank??'—')+'</b><span>'+name+'</span></span>';
   stage.insertAdjacentHTML('beforeend','<article class="news-lead rank-slide" aria-roledescription="슬라이드" aria-label="'+H(index+1)+' / '+H(slides.length)+'"><div class="news-copy"><span class="kicker">'+rankCaption+'</span><h2><a href="'+link+'">'+name+'</a></h2><div class="scan-facts">'+(slide.ext?extFacts(slide.ext):'<div><strong>'+displayMeasure(slide)+'</strong><span>Instagram · 최근 7일</span></div><div><strong id="hero-supply">…</strong><span>등록 제품 · 누적</span></div>')+'</div><a class="story-link" href="'+link+'">기사 읽기 →</a></div><div class="news-cover'+(hasPhoto?'':' photos-unavailable')+'">'+visual+'</div></article>');
   const incoming=stage.lastElementChild;
   if(hasPhoto){
     const frame=incoming.querySelector('.news-cover figure');
     frame.append(photo.image);
     photo.pending.then(()=>{
       if(photo.loaded||!frame.isConnected)return;
       frame.parentElement.classList.add('photos-unavailable');
       const fallback=document.createElement('span');
       fallback.className='rank-print';
       fallback.textContent=f.canonical_name;
       frame.replaceWith(fallback);
     });
   }
   outgoing?.querySelector('#hero-supply')?.removeAttribute('id');
   if(outgoing&&typeof incoming.animate==='function'&&!reduce.matches){
     outgoing.inert=true;
     outgoing.setAttribute('aria-hidden','true');
     const offset=direction*100;
     const slideOptions={duration:360,easing:'cubic-bezier(.22,.68,.26,1)',fill:'both'};
     const enter=incoming.animate([{transform:'translateX('+offset+'%)'},{transform:'translateX(0)'}],slideOptions);
     const exit=outgoing.animate([{transform:'translateX(0)'},{transform:'translateX('+(-offset)+'%)'}],slideOptions);
     const clean=()=>{outgoing.remove();exit.cancel();enter.cancel();if(finishSlide===clean)finishSlide=()=>{};};
     finishSlide=clean;
     enter.onfinish=clean;
   }else outgoing?.remove();
   if(focusWasInside)incoming.querySelector('h2 a')?.focus({preventScroll:true});
   carousel.querySelectorAll('[data-rank-index]').forEach(btn=>btn.setAttribute('aria-current',String(Number(btn.dataset.rankIndex)===index)));
   const valid=()=>!stopped&&token===seq&&version===serial;
   q('#hero-chart-title').textContent=f.canonical_name+(slide.ext?' · 먹핑 날짜별 순위':' · 최근 30일 게시물');
   q('#hero-chart').innerHTML=note('관측 기록을 불러오는 중…');
   if(!slide.ext)supply(f.food_id).then(x=>{if(valid())q('#hero-supply').innerHTML=typeof takeTotal(x)==='number'?H(count(takeTotal(x)))+'<small>건</small>':'—';}).catch(()=>{if(valid())q('#hero-supply').textContent='—';});
   if(q('#rank-evidence').open||index===0)heroChart(slide).then(html=>{if(valid())q('#hero-chart').innerHTML=html;}).catch(()=>{if(valid())q('#hero-chart').innerHTML=note('관측 기록을 불러오지 못했어요.');});
   if(announce)say((rank?rank+'위 ':'')+f.canonical_name);
 }
 function manual(next){runningState(false);move(next,true);}
 const evidence=q('#rank-evidence');
 evidence.addEventListener('toggle',()=>{
   if(!evidence.open)return;
   runningState(false);
   const version=serial;
   heroChart(slides[index]).then(html=>{if(seq===token&&version===serial)q('#hero-chart').innerHTML=html;}).catch(()=>{if(seq===token&&version===serial)q('#hero-chart').innerHTML=note('관측 기록을 불러오지 못했어요.');});
 });
 if(supportsAuto){
   carousel.addEventListener('click',e=>{
     const button=e.target.closest('button');if(!button)return;
     if(button===toggle){runningState(!running);return;}
     if(button.dataset.rankStep)manual(index+Number(button.dataset.rankStep));
     else if(button.dataset.rankIndex!==undefined)manual(Number(button.dataset.rankIndex));
   });
   carousel.addEventListener('keydown',e=>{
     if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
     e.preventDefault();manual(index+(e.key==='ArrowLeft'?-1:1));
   });
   carousel.addEventListener('pointerenter',e=>{if(e.pointerType==='mouse'){hover=true;schedule();}});
   carousel.addEventListener('pointerleave',e=>{if(e.pointerType==='mouse'){hover=false;schedule();}});
   carousel.addEventListener('focusin',e=>{if(e.target!==toggle)runningState(false);});
   stage.addEventListener('touchstart',e=>{
     const p=e.touches[0];touch=e.touches.length===1?{x:p.clientX,y:p.clientY}:null;schedule();
   },{passive:true});
   stage.addEventListener('touchend',e=>{
     const p=e.changedTouches[0];
     if(touch&&p){
       const x=p.clientX-touch.x,y=p.clientY-touch.y;
       if(Math.abs(x)>46&&Math.abs(x)>Math.abs(y)*1.3){if(e.cancelable)e.preventDefault();manual(index+(x<0?1:-1));}
     }
     touch=null;schedule();
   },{passive:false});
   stage.addEventListener('touchcancel',()=>{touch=null;schedule();},{passive:true});
   document.addEventListener('visibilitychange',schedule);
   const motionChange=e=>{if(e.matches){finishSlide();runningState(false);}};
   reduce.addEventListener('change',motionChange);
   stopLeaderboard=()=>{stopped=true;finishSlide();clearTimeout(timer);document.removeEventListener('visibilitychange',schedule);reduce.removeEventListener('change',motionChange);};
 }
 move(0);runningState(running);
}

function home(token){
 view('<section class="welcome"><p class="welcome-eyebrow">MZ제조기</p>'+title('요즘 뜨는 메뉴, 한눈에.')+'<p>어떤 메뉴가 관심을 받고 있는지 보고, 실제 등록 제품과 근처 가게까지 찾아보세요.</p></section><section class="home-guide" aria-labelledby="guide-title"><h2 id="guide-title">어디부터 볼까요?</h2><div class="guide-grid">'+[
  ['articles','News','요즘 뜨는 메뉴가 궁금할 때','이번 주 순위와 게시물 추이, 등록 제품 원재료를 확인해요.'],
  ['near','Store','근처에서 가게를 찾고 싶을 때','지도에서 가게 위치를 확인하고 길찾기를 열어요.'],
  ['saved','Scrap','나중에 다시 보고 싶을 때','저장한 기사와 제품 비교 메모를 모아 봐요.']
 ].map(([route,label,heading,copy])=>'<a class="guide-card" href="#'+route+'"><span class="guide-tab">'+label+'</span><div><h3>'+heading+'</h3><p>'+copy+'</p></div><span class="guide-next" aria-hidden="true">›</span></a>').join('')+'</div></section>',token,true);
}
const rankEvidence='<details class="evidence-fold" id="rank-evidence"><summary>그래프와 출처 보기</summary><div class="evidence-inner"><section><span class="figure-label" id="hero-chart-title">최근 30일 게시물</span><div id="hero-chart"></div></section><aside><div class="source-note"><strong>Instagram</strong><p>서비스가 메뉴 해시태그를 직접 검색해 읽은 최근 7일 게시물(KST 하루 단위)이에요. 하루 전체를 읽은 날이 7일보다 적으면 ‘(추정)’으로 표시해요.</p></div><div class="source-note"><strong>식품안전나라</strong><p>식품안전나라 품목제조보고 자료에 등록된 제품 수예요. 판매량이나 현재 판매 여부는 알 수 없어요.</p></div><div class="source-note"><strong>두 목록</strong><p>지금 뜨는: 최근 3일이 그 앞 3일보다 늘어난 메뉴(‘새 관심’은 비교할 앞 기간이 아직 없는 새 메뉴). 꾸준한 인기: 인기가 이어지는 메뉴. 순위는 서버가 정해요.</p></div></aside></div></details>';

function storyRow(f,r){
 if(!validFood(f.food_id))return '';
 const number=r?'<span class="story-rank" aria-label="'+H(r.rank)+'위">'+H(r.rank)+'</span>':'';
 return '<a class="story-row" data-story-id="'+H(f.food_id)+'" href="#food/'+H(f.food_id)+'">'+number+(PHOTO[f.food_id]?'<img src="'+PHOTO[f.food_id]+'" alt="" width="64" height="48" loading="lazy">':'')+'<span class="story-row-name"><strong>'+H(f.canonical_name)+'</strong>'+delta(r)+'</span><svg class="story-arrow" aria-hidden="true" viewBox="0 0 20 20"><path d="m7 4 6 6-6 6" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></a>';
}
const LIST_EMPTY={EMPTY:'오늘은 조건을 만족한 메뉴가 없어요.',INSUFFICIENT_DATA:'판단할 관측이 아직 부족해요.'};
const presentEvidence='<details class="evidence-fold" id="rank-evidence"><summary>그래프와 출처 보기</summary><div class="evidence-inner"><section><span class="figure-label" id="hero-chart-title">날짜별 순위</span><div id="hero-chart"></div></section><aside><div class="source-note"><strong>먹핑 (trendplace.co.kr)</strong><p>2026-12-15에 공개 페이지에서 한 번 받은 순위 자료예요. 메인 순위와 인사이트 리포트는 집계 시점이 달라요. 순위를 게시물 수나 판매량으로 바꾸지 않아요.</p></div><div class="source-note"><strong>두 목록</strong><p>지금 뜨는: 최신 메인 순위에 새로 들어오거나(NEW) 오른(▲) 메뉴, 또는 직전 기간 TOP10에 없다가 최근 기간에 든 메뉴. 꾸준한 인기: 직전·최근 기간 모두 기록된 날의 절반 이상 TOP10에 든 메뉴.</p></div><div class="source-note"><strong>Instagram · 식품안전나라</strong><p>MZ제조기가 직접 추적하는 메뉴는 기사에서 자체 Instagram 관측과 등록 제품을 함께 보여 줘요.</p></div></aside></div></details>';
async function presentArticles(token){
 const header='<div class="section-head">'+title(term.trim()?'메뉴 검색':'News')+'</div>';
 view(header,token,true);
 const [a,r]=await Promise.allSettled([catalog(),presentation()]);
 if(token!==seq)return;
 const p=r.status==='fulfilled'?r.value:null, foods=a.status==='fulfilled'?a.value:[];
 const key=nameKey(term), byId=new Map(foods.map(f=>[f.food_id,f]));
 const matches=names=>!key||names.some(x=>nameKey(x).includes(key));
 const namesOf=x=>[x.name,...(byId.get(x.food_id)?.aliases||[])];
 const listHTML=['rising','sustained'].map(l=>{
  const rows=(p?.[l]||[]).filter(x=>matches(namesOf(x)));
  if(key&&!rows.length)return '';
  return '<section class="story-list" data-list="'+l+'"><h2 class="news-section-title">'+LIST_LABEL[l]+'</h2>'+(rows.length?rows.map(extRow).join(''):note(p?'조건을 만족한 메뉴가 없어요.':'목록을 불러오지 못했어요.'))+'</section>';
 }).join('');
 const listed=new Set((p?.listed||[]).map(x=>x.food_id).filter(Boolean));
 const others=key?foods.filter(f=>!listed.has(f.food_id)&&matches([f.canonical_name,...(f.aliases||[])])):[];
 const otherHTML=others.map(f=>storyRow(f,null)).join('');
 const countAll=(p?.listed||[]).filter(x=>matches(namesOf(x))).length+others.length;
 const slides=!key&&p?['rising','sustained'].flatMap(l=>p[l].slice(0,5)).map(slideOf):[];
 const lead=slides.length?'<h2 class="news-section-title">지금 뜨는 · 꾸준한 인기</h2>'+leaderboardMarkup(slides)+presentEvidence:'';
 const head=p?'먹핑(trendplace.co.kr) 외부 순위 · 메인 '+kst(p.s.homepage?.as_of)+' 기준 · 수집 '+p.s.retrieval_date+' · 게시물 수·판매량 아님':'';
 view('<div class="section-head article-head">'+title(key?'메뉴 검색':'News')+(key?note('‘'+term+'’ · '+countAll+'건'):note(head))+'</div>'+
  (!p&&!key?fail('외부 순위 자료를 불러오지 못했어요.'):'')+lead+
  (countAll||!key?'<section class="article-index"><div class="story-feed">'+listHTML+(otherHTML?'<section class="story-others"><h2>검색 결과</h2>'+otherHTML+'</section>':'')+'</div></section>':'<p class="box">일치하는 메뉴가 없어요.</p>'),token);
 if(slides.length)setupLeaderboard(slides,token,p);
}
async function extDetail(id,token){
 view(back('articles','News')+title('기사를 불러오는 중…'),token,true);
 let p;
 try{p=await presentation();}catch{if(token===seq)view(back('articles','News')+fail('외부 순위 자료를 불러오지 못했어요.'),token);return;}
 if(token!==seq)return;
 const x=validExt(id)?p.byId.get(id):null;
 if(!x){view(back('articles','News')+fail('이 메뉴는 열 수 없어요.'),token);return;}
 if(x.food_id){location.replace('#food/'+x.food_id);return;}
 view('<div class="article-layout"><nav class="toc" aria-label="기사 목차">'+back('articles','News')+'<button data-jump="ext-rank">순위 추이</button><button data-jump="references">출처</button></nav><article><header class="article-lead"><div><span class="kicker">메뉴 기사'+(x.list?' · '+H(LIST_LABEL[x.list])+' '+H(x.rank)+'위':'')+'</span><h1 tabindex="-1">'+H(x.name)+'</h1><p>'+H(extSummary(x,p.s))+'</p><div class="quick-read"><div class="facts">'+extFacts(x).replace(/<span>/g,'<small>').replace(/<\/span>/g,'</small>')+'</div></div></div></header>'+
  extSection(x,p.s)+'<section class="article-section"><h2>자체 관측</h2>'+note('MZ제조기가 직접 추적하는 메뉴가 아니어서 Instagram 게시물과 식품안전나라 등록 제품 자료는 없어요.')+'</section><section id="references" class="article-section"><h2>출처</h2>'+extSource(x,p.s)+'</section></article></div>',token,true);
}
async function articles(token){
 if(PRESENT)return presentArticles(token);
 const header='<div class="section-head">'+title(term.trim()?'메뉴 검색':'News')+'</div>';
 view(header,token,true);
 const [a,r]=await Promise.allSettled([catalog(),ranks()]);
 if(token!==seq)return;
 if(a.status!=='fulfilled'){view(header+fail('메뉴를 불러오지 못했어요.'),token);return}
 const index=(r.status==='fulfilled'?r.value.items:[]).filter(x=>validFood(x.food?.food_id));
 const top=r.status==='fulfilled'?r.value.top:null;
 const key=term.replace(/\s+/g,'').toLowerCase(), inRank=new Set(index.map(x=>x.food.food_id));
 const matches=f=>!key||[f.canonical_name,...(f.aliases||[])].some(x=>String(x).replace(/\s+/g,'').toLowerCase().includes(key));
 const byId=new Map(a.value.map(f=>[f.food_id,f]));
 const listHTML=['rising','sustained'].map(l=>{
  const rows=index.filter(x=>x.list===l&&matches(byId.get(x.food.food_id)||x.food));
  if(key&&!rows.length)return '';
  const state=top?.[l]?.status;
  return '<section class="story-list" data-list="'+l+'"><h2 class="news-section-title">'+LIST_LABEL[l]+'</h2>'+(rows.length?rows.map(x=>storyRow(byId.get(x.food.food_id)||x.food,x)).join(''):note(r.status!=='fulfilled'?'목록을 불러오지 못했어요.':LIST_EMPTY[state]||'표시할 메뉴가 없어요.'))+'</section>';
 }).join('');
 // the trend page shows the two public lists only; a food in neither list is found by an explicit search (2026-12-15)
 const others=key?a.value.filter(f=>!inRank.has(f.food_id)&&matches(f)):[];
 const otherHTML=others.map(f=>storyRow(f,null)).join('');
 const countAll=index.filter(x=>matches(byId.get(x.food.food_id)||x.food)).length+others.length;
 const slides=!key?leaderboardSlides(index):[];
 const asOf=top?.as_of_date?shortDate(top.as_of_date)+' 기준 · ':'';
 const lead=slides.length?'<h2 class="news-section-title">지금 뜨는 · 꾸준한 인기</h2>'+leaderboardMarkup(slides)+rankEvidence:'';
 view('<div class="section-head article-head">'+title(key?'메뉴 검색':'News')+(key?note('‘'+H(term)+'’ · '+countAll+'건'):note(asOf+'승인된 메뉴의 Instagram 직접 검색 기준 · 판매량 아님'))+'</div>'+
  (r.status!=='fulfilled'&&!key?fail('유행 목록을 불러오지 못했어요.'):'')+lead+
  (countAll||!key?'<section class="article-index"><div class="story-feed">'+listHTML+(otherHTML?'<section class="story-others"><h2>검색 결과</h2>'+otherHTML+'</section>':'')+'</div></section>':'<p class="box">일치하는 메뉴가 없어요.</p>'),token);
 if(slides.length)setupLeaderboard(slides,token);
}

async function detail(id,token,restore){
 if(!validFood(id)){view(fail('이 메뉴는 열 수 없어요.'),token);return}
 view(back('articles','News')+title('기사를 불러오는 중…'),token,true);
 const result=await Promise.allSettled([catalog(),supply(id),PRESENT?Promise.resolve(null):ranks(),trendOf(id),foodInfo(id),PRESENT?presentation():Promise.resolve(null)]);
 if(token!==seq)return;
 const [list,info,ranking,history,about,pres]=result.map(x=>x.status==='fulfilled'?x.value:null);
 const px=pres?.byFood.get(id)||null;
 const f=list?.find(x=>x.food_id===id)||info?.food;
 if(!f){view(back('articles','News')+fail('기사를 불러오지 못했어요.'),token);return}
 const rank=ranking?.items?.find(x=>x.food.food_id===id), products=(info?.recent_products||[]).filter(p=>validNo(p.report_no));
 const selected=selection(id);
 const rows=products.map(p=>'<label class="product"><input type="checkbox" data-pick="'+H(p.report_no)+'" '+(selected.has(p.report_no)?'checked':'')+'><span class="title"><strong>'+H(p.name)+'</strong><small>'+H([p.maker,p.food_type].filter(Boolean).join(' · '))+'</small></span><span class="report">'+H(p.report_no)+'</span></label>').join('');
 const g=rank?.growth_rate, pct=typeof g==='number'?Math.round(g*100):null;
 const summary=px?extSummary(px,pres.s):rank?.rising_basis==='NEW_INTEREST'?'새로 관심이 모이는 메뉴예요'+(typeof rank.posts_3d==='number'?'(최근 3일 '+count(rank.posts_3d)+'건)':'')+'. 증가율은 비교할 앞 기간이 쌓이면 보여 드려요.':
  pct?'최근 3일 게시물이 그 앞 3일보다 '+Math.abs(pct)+'% '+(pct>0?'늘었어요.':'줄었어요.'):'Instagram 게시물 추이와 식품안전나라에 등록된 제품을 따로 살펴볼 수 있어요.';
 const own=rank||(typeof history?.posts_7d==='number'?{current:{value:Math.round(history.posts_7d),coverage:'COMPLETE'}}:null);
 const seen=about?.freshness?.last_observed_at, updated=seen?'최근 업데이트 '+kst(seen):'';
 const named=H(f.canonical_name);
 const headline=named;
 const total=takeTotal(info);
 view('<div class="article-layout"><nav class="toc" aria-label="기사 목차">'+back('articles','News')+
 (px?'<button data-jump="ext-rank">먹핑 순위</button>':'')+'<button data-jump="observed">최근 동향</button><button data-jump="market">등록 제품</button><button data-jump="references">출처</button></nav><article><header class="article-lead"><div><span class="kicker">메뉴 기사'+(px?' · '+H(LIST_LABEL[px.list])+' '+H(px.rank)+'위':rank?' · '+H(LIST_LABEL[rank.list])+' '+H(rank.rank)+'위':'')+'</span><h1 tabindex="-1">'+headline+'</h1><p>'+H(summary)+'</p><div class="inline-actions"><button class="bookmark-btn" data-bookmark="'+H(id)+'" aria-pressed="false">'+bookmarkIcon+'기사 스크랩</button><button class="btn alt" data-jump="market">등록 제품 보기 ↓</button></div><div class="quick-read"><div class="facts"><div><strong>'+H(measure(own))+'</strong><small>최근 7일 게시물</small></div><div><strong>'+(typeof total==='number'?count(total)+'건':'—')+'</strong><small>식품안전나라 등록 제품</small></div></div></div></div>'+(PHOTO[id]?'<div class="article-image">'+pic({food_id:id})+'</div>':'')+'</header>'+(px?extSection(px,pres.s):'')+'<section id="observed" class="article-section"><h2>'+(px?'Instagram 자체 관측':'최근 동향')+'</h2>'+(updated?note(updated):'')+'<div class="span-pick" role="group" aria-label="기간">'+[7,30,90].map(n=>'<button type="button" class="btn alt" data-span="'+n+'" aria-pressed="'+(n===30)+'">'+n+'일</button>').join(' ')+'</div><div id="observed-chart">'+(result[3].status==='fulfilled'?chart(history,30):fail('관측 기록을 불러오지 못했어요.'))+'</div></section><section id="market" class="article-section"><h2>등록 제품 비교</h2>'+note('제품을 두 개 고르면 등록 자료에 기재된 원재료를 나란히 볼 수 있어요.')+
 (rows?'<form id="product-picks" data-food="'+H(id)+'"><fieldset style="border:0;padding:0;margin:0"><legend class="sr">비교할 제품 두 개</legend>'+rows+'</fieldset><div class="compare-tray"><span><strong id="picked-count">'+selected.size+'개 선택</strong><small id="pick-limit">최대 2개</small></span><button class="btn dark" id="compare-go" '+(selected.size===2?'':'disabled')+'>원재료 비교</button></div></form>':info?'<p class="box">표시할 등록 제품이 없어요.</p>':fail('등록 제품을 불러오지 못했어요.'))+'</section><section id="references" class="article-section"><h2>출처</h2>'+(px?extSource(px,pres.s):'')+note('Instagram 게시물은 수집된 범위의 관측치이고, 제품 수는 식품안전나라 품목제조보고 자료 기준이에요. 두 지표 모두 판매량은 아니에요.')+'</section></article></div>',token,!restore);
 if(restore&&q('#market'))q('#market').scrollIntoView({block:'start'});
 accountApi('bookmarks').then(ids=>{if(token===seq&&q('[data-bookmark]'))bookmarkText(q('[data-bookmark]'),ids.includes(id));}).catch(()=>{});
 q('.span-pick')?.addEventListener('click',e=>{const b=e.target.closest('[data-span]');if(!b||token!==seq)return;q('.span-pick').querySelectorAll('[data-span]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));q('#observed-chart').innerHTML=history?chart(history,Number(b.dataset.span)):fail('관측 기록을 불러오지 못했어요.');});
}

async function showTrend(token){
 const mode=trend,panel=q('#trend-data');if(!panel)return;
 panel.innerHTML='<p class="box">불러오는 중…</p>';
 main.querySelectorAll('[data-trend]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.trend===mode)));
 try{
  const list=mode==='rising'?'rising':'sustained', r=await ranks();
  if(seq!==token||mode!==trend||!panel.isConnected)return;
  const rows=r.items.filter(x=>x.list===list);
  panel.innerHTML=rows.length?rows.map(x=>foodLink(x.food.food_id,x.food.canonical_name,LIST_LABEL[list],measure(x))).join(''):'<p class="box">'+H(LIST_EMPTY[r.top?.[list]?.status]||'표시할 메뉴가 없어요.')+'</p>';
 }catch{if(seq===token&&mode===trend&&panel.isConnected)panel.innerHTML=fail('관심 기록을 불러오지 못했어요.')}
}
function spec(p,no){
 if(!p)return '<article class="spec"><h2>제품 정보를 불러오지 못했어요</h2>'+note('품목보고번호 '+no)+'</article>';
 const list=p.ingredients||[];
 return '<article class="spec"><h2>'+H(p.name)+'</h2><p class="note">'+H(p.maker?.name||'제조사 미기재')+'</p><p class="note">품목번호 '+H(no)+'<br>보고일 '+H(p.reported_on||'미기재')+'</p><h3 class="block">원재료 '+(list.length?list.length+'개':'')+'</h3>'+(list.length?'<ol>'+list.map(i=>'<li>'+H(i.label)+'</li>').join('')+'</ol>':note('등록 자료에 원재료 정보가 없어요.'))+'</article>';
}
async function compare(id,a,b,token){
 if(!validFood(id)||!validNo(a)||!validNo(b)||a===b){view(fail('비교할 제품을 다시 골라 주세요.'),token);return}
 selection(id).clear();selection(id).add(a).add(b);
 view('<div class="compare-page">'+back('food/'+id+'/picks','제품 선택')+title('원재료 비교')+'<p class="box">두 제품을 불러오는 중…</p></div>',token,true);
 const [r, user]=await Promise.all([Promise.allSettled([api('public-data/products/'+a),api('public-data/products/'+b)]),session().then(email=>({email}),()=>({failed:true}))]);
 if(token!==seq)return;
 const docs=r.map(x=>x.status==='fulfilled'?x.value:null), ids=[a,b];
 const keys=p=>new Set((p?.ingredients||[]).map(i=>String(i.label||'').trim()).filter(Boolean));
 const names=[...keys(docs[0])].filter(k=>keys(docs[1]).has(k));
 const healthy=docs.every(Boolean);
 view('<div class="compare-page">'+back('food/'+id+'/picks','제품 선택')+title('원재료 비교')+note('식품안전나라 · 기재된 원재료를 표시 순서대로 비교해요.')+(healthy&&names.length?'<p class="box block">같은 이름으로 기재된 재료: '+H(names.join(', '))+'</p>':'')+'<div class="compare-grid">'+docs.map((p,i)=>spec(p,ids[i])).join('')+'</div>'+note('표기는 함량·판매 여부를 뜻하지 않아요.')+(healthy?(user.failed?fail('계정 정보를 불러오지 못했어요.'):!user.email?'<p class="block"><button class="btn dark" data-review-login>로그인하고 스크랩 저장</button></p>':'<details class="save-form"><summary>Scrap에 저장</summary><form id="save-pair"><label class="field">이 제품을 살펴보는 이유<textarea id="why" name="why" maxlength="300" required placeholder="예: 냉동 생지로 운영할 수 있는지 확인"></textarea></label><button class="btn dark">스크랩 저장</button> <span class="form-error" role="alert"></span></form></details>'):fail('비교를 완료하려면 두 제품을 모두 불러와야 해요.'))+'</div>',token);
 const form=q('#save-pair');
 if(form)form.onsubmit=async e=>{
  e.preventDefault();const reason=q('#why').value.trim();if(!reason){q('#why').focus();return;}
  const submit=form.querySelector('button');submit.disabled=true;formError(form,'');
  try{await accountApi('reviews',{id,ids,reason});if(token===seq){say('검토를 저장했어요.');location.hash='saved';}}
  catch(err){if(token===seq){if(err.status===401)requireLogin();else formError(form,err.message);}}
  finally{submit.disabled=false;}
 };
}
async function saved(token){
 const intro='<div class="section-head">'+title('Scrap')+note('저장한 기사와 제품 비교 메모')+'</div>';
 view(intro+note('저장한 검토를 불러오는 중…'),token,true);
 try{
  const [data,foods,bookmarks]=await Promise.all([accountApi('reviews'),catalog().catch(()=>[]),accountApi('bookmarks')]);
  if(token!==seq)return;
  const articles=bookmarks.map(id=>foods.find(f=>f.food_id===id)).filter(Boolean).map(savedArticle).join('');
  const articlesBlock='<section class="article-section bookmarked-list"><h2>저장한 기사</h2>'+(articles?'<div class="scrap-list">'+articles+'</div>':note('기사에서 스크랩 버튼을 누르면 여기 보여요.'))+'</section>';
  const clips=data.map(r=>'<article class="clip">'+(PHOTO[r.id]?pic({food_id:r.id}):'')+'<span class="stamp">검토 메모</span><h2>'+H(foods.find(f=>f.food_id===r.id)?.canonical_name||'제품 비교')+'</h2><p class="note">'+H(r.names.join(' · '))+'</p><blockquote>“'+H(r.reason)+'”</blockquote><a class="story-link" href="#compare/'+H(r.id)+'/'+r.ids.map(H).join('/')+'">비교 다시 보기 →</a><details class="clip-remove"><summary>메모 삭제</summary><button class="btn alt" data-remove-review="'+H(r.id)+'" data-products="'+H(r.ids.join(','))+'">지우기</button></details></article>').join('');
  view(intro+articlesBlock+'<section class="article-section"><h2>비교 메모</h2>'+(clips?'<div class="clip-grid">'+clips+'</div>':note('두 제품을 비교하고 이유를 남기면 여기 모여요.'))+'</section>',token);
 }catch(err){
  if(token!==seq)return;
  view(intro+(err.status===401?'<div class="box"><p>로그인하면 비교와 메모를 저장할 수 있어요.</p><button class="btn dark" data-review-login>로그인</button></div>':fail('Scrap을 불러오지 못했어요.')),token);
 }
}

let stopNearby=()=>{};
function nearby(token){
 if(!view('<div class="section-head">'+title('Store')+'</div><div id="near-app"></div>',token,true))return;
 const root=q('#near-app');
 if(typeof window.mountMZNearby==='function'){
   stopNearby=window.mountMZNearby({root,escape:H,region:areaDefault})||(()=>{});
 }else root.innerHTML=note('지도를 불러오지 못했어요.');
}
function render(){
 stopLeaderboard();stopLeaderboard=()=>{};stopNearby();stopNearby=()=>{};
 const [screen,id,a,b]=route(),t=++seq;
 main.setAttribute('aria-busy','true');window.scrollTo(0,0);updateProgress();
 const selectedTab=['home','near','saved','articles'].includes(screen)?screen:['food','compare','ext'].includes(screen)?'articles':null;
 document.querySelectorAll('[data-nav]').forEach(link=>link.dataset.nav===selectedTab?link.setAttribute('aria-current','page'):link.removeAttribute('aria-current'));
 if(screen==='food')detail(id,t,a==='picks');else if(screen==='ext')extDetail(id,t);else if(screen==='compare')compare(id,a,b,t);else if(screen==='saved')saved(t);else if(screen==='articles')articles(t);else if(screen==='near')nearby(t);else if(screen==='account'){if(id==='password'||id==='delete')accountSettings(id,t);else accountView(t);}else if(screen==='login'||screen==='signup'){session().catch(()=>{}).then(()=>{if(t===seq)accountForm(screen,t);});}else if(screen==='forgot'||screen==='reset')recover(screen,id,t);else if(screen==='verify')confirmEmail(id,t);else if(screen==='privacy')privacy(t);else home(t);
}
document.querySelector('.skip').addEventListener('click',e=>{e.preventDefault();main.focus()});
main.addEventListener('click',e=>{const t=e.target.closest('[data-trend],[data-retry],[data-review-login],[data-jump],[data-bookmark],[data-remove-review]');if(t?.dataset.removeReview){t.disabled=true;accountApi('delete-review',{id:t.dataset.removeReview,ids:t.dataset.products.split(',')}).then(()=>{if(t.isConnected){say('비교 메모를 지웠어요.');render();}}).catch(err=>{if(t.isConnected){say(err.message);t.disabled=false;}});}else if(t?.dataset.bookmark)toggleBookmark(t);else if(t?.dataset.jump)document.getElementById(t.dataset.jump)?.scrollIntoView();else if(t?.hasAttribute('data-review-login'))requireLogin();else if(t?.hasAttribute('data-retry'))render();else if(t?.dataset.trend){trend=t.dataset.trend;showTrend(seq);}});
main.addEventListener('change',e=>{
 const c=e.target.closest('[data-pick]');if(!c)return;
 const set=selection(c.closest('form').dataset.food);
 if(c.checked&&set.size===2){c.checked=false;q('#pick-limit').textContent='먼저 선택한 제품을 하나 해제해 주세요.';say('두 개까지만 선택할 수 있어요.');return}
 if(c.checked)set.add(c.dataset.pick);else set.delete(c.dataset.pick);
 q('#picked-count').textContent=set.size+'개 선택';q('#pick-limit').textContent='최대 2개';q('#compare-go').disabled=set.size!==2;
});
main.addEventListener('submit',e=>{
 if(e.target.id!=='product-picks')return;
 e.preventDefault();const id=e.target.dataset.food, ids=[...selection(id)];if(ids.length===2)location.hash='compare/'+id+'/'+ids.join('/');
});
const searchForm=q('#header-search'), searchButton=q('#find-menu');
function searchOpen(on){
 searchForm.hidden=!on;searchButton.setAttribute('aria-expanded',String(on));
 if(on)q('#query').focus();
}
searchButton.onclick=()=>searchOpen(searchForm.hidden);
searchForm.addEventListener('keydown',event=>{if(event.key==='Escape'){searchOpen(false);searchButton.focus()}});
searchForm.onsubmit=e=>{e.preventDefault();term=q('#query').value.trim();searchOpen(false);if(location.hash==='#articles')render();else location.hash='articles';};
function updateProgress(){
 const height=document.documentElement.scrollHeight-window.innerHeight;
 const amount=['food','ext'].includes(route()[0])&&height>0?Math.min(100,100*window.scrollY/height):0;
 document.documentElement.style.setProperty('--progress',amount+'%');
}
window.addEventListener('scroll',updateProgress,{passive:true});
window.addEventListener('resize',updateProgress);
document.querySelectorAll('.app-tabs a').forEach(link=>link.addEventListener('click',()=>{if(link.dataset.nav==='articles')term='';if(location.hash===link.hash)render();}));
window.addEventListener('hashchange',render);session().catch(()=>{});render();
