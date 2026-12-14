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
const pic=(f,cap=true)=>PHOTO[f.food_id]?'<figure><img src="'+PHOTO[f.food_id]+'" alt="" width="520" height="360" decoding="async">'+(cap?'<figcaption class="cap">연출 이미지</figcaption>':'')+'</figure>':'';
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
async function accountApi(path, body){
 const response=await fetch('/studio-api/'+path,body===undefined?{cache:'no-store'}:{
   method:'POST',headers:{'Content-Type':'application/json','X-MZ-Studio':'1'},body:JSON.stringify(body)
 });
 const data=await response.json();
 if(!response.ok)throw Object.assign(new Error(data.error?.message||'다시 시도해 주세요.'),{status:response.status});
 return data.data;
}
function accountLabel(email){q('#account-link').textContent=email?'내 계정':'로그인'}
async function session(){const result=await accountApi('session');mailEnabled=Boolean(result.mail_enabled);accountLabel(result.email);return result.email}
function requireLogin(){
 const here=location.hash.slice(1);
 if(here==='saved'||here.startsWith('compare/'))pendingRoute=here;
 location.hash='login';
}
function formError(form,message){form.querySelector('[role="alert"]').textContent=message;}
let mailEnabled=false;
function accountForm(mode,token){
 const signup=mode==='signup', label=signup?'회원가입':'로그인';
 view('<section class="simple">'+title(label)+'<form class="account-form block"><label class="field">이메일<input type="email" name="email" required maxlength="254" autocomplete="username"></label><label class="field">비밀번호<input type="password" name="password" required '+(signup?'minlength="15" ':'')+'maxlength="128" autocomplete="'+(signup?'new-password':'current-password')+'"></label>'+(signup?'<label class="field">비밀번호 확인<input type="password" name="confirmation" required minlength="15" maxlength="128" autocomplete="new-password"></label>'+note('15자 이상으로 만들어 주세요.'):'')+'<p class="form-error" role="alert"></p><button class="btn dark">'+label+'</button></form><div class="inline-actions"><a class="relation" href="#'+(signup?'login':'signup')+'">'+(signup?'로그인하기':'회원가입')+'</a>'+(!signup&&mailEnabled?'<a class="relation" href="#forgot">비밀번호 찾기</a>':'')+'</div></section>',token,true);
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
async function accountView(token){
 view(title('내 계정'),token,true);
 try{
  const email=await session();if(token!==seq)return;
  if(!email){accountForm('login',token);return;}
  view('<section class="simple">'+title('내 계정')+note(email)+'<div class="inline-actions"><a class="relation" href="#saved">스크랩북</a><button class="btn alt" id="logout">로그아웃</button></div><p class="form-error" id="account-error" role="alert"></p><details class="evidence-fold"><summary>계정 삭제</summary>'+note('계정을 삭제하면 스크랩과 비교 메모도 삭제돼요.')+'<form id="account-delete"><label class="field">현재 비밀번호<input type="password" name="password" required maxlength="128" autocomplete="current-password"></label><p class="form-error" role="alert"></p><button class="btn alt">계정과 기록 삭제</button></form></details><a class="relation" href="#privacy">개인정보 안내</a></section>',token);
  q('#logout').onclick=async()=>{try{await accountApi('logout',{});accountLabel(null);pendingRoute='';picked.clear();if(token===seq)location.hash='home';}catch(err){if(token===seq)q('#account-error').textContent=err.message;}};
  const form=q('#account-delete');
  form.onsubmit=async e=>{
   e.preventDefault();const submit=form.querySelector('button');submit.disabled=true;formError(form,'');
   try{await accountApi('delete-account',{password:form.elements.password.value});if(token===seq){accountLabel(null);picked.clear();say('계정과 저장 기록을 삭제했어요.');location.hash='home';}}
   catch(err){if(token===seq)formError(form,err.message);}finally{submit.disabled=false;}
  };
 }catch{view(title('내 계정')+fail('계정 정보를 불러오지 못했어요.'),token);}
}
function privacy(token){
 view('<article class="simple">'+title('개인정보 안내')+'<section class="article-section"><h2>무엇을 저장하나요?</h2><p>이메일, 로그인에 필요한 정보, 본인이 저장한 기사와 제품 비교 메모를 계정별로 보관해요. 비밀번호는 원문이 아닌 해시로 저장해요.</p></section><section class="article-section"><h2>지도와 공개 데이터</h2><p>근처 가게 탭은 위치 권한을 요청하지 않아요. 지도 배경은 OpenStreetMap에서 불러오며, 다른 지도 링크를 열면 해당 서비스가 표시돼요. 식품안전나라와 메뉴 관측 자료는 팀 서비스의 공개 데이터를 조회해요.</p></section><section class="article-section"><h2>내 기록 지우기</h2><p>내 계정에서 계정을 삭제하면 로그인 정보, 기사 스크랩과 비교 메모가 함께 지워져요.</p><a class="relation" href="#account">내 계정</a></section></article>',token,true);
}

function selection(id){if(!picked.has(id))picked.set(id,new Set());return picked.get(id)}
function route(){return (location.hash.slice(1)||'home').split('/')}
function view(html,token,focus=false){if(token!==seq)return false;main.innerHTML=html;main.setAttribute('aria-busy','false');if(focus)main.querySelector('h1')?.focus();return true}
function title(t){return '<h1 tabindex="-1">'+H(t)+'</h1>'}
const catalog=()=>api('foods?limit=20').then(x=>x.items||[]);
const ranks=()=>api('trends/rankings?source=instagram_graph&period=7d&limit=5');
const supply=id=>api('foods/'+id+'/public-supply');
const timeline=id=>api('foods/'+id+'/timeline');
const takeTotal=x=>x?.counts?.products;
const observed=x=>typeof x?.current?.value==='number';
const limited=x=>['LIMITED','PARTIAL'].includes(x?.current?.coverage);
const shortDate=x=>x?H(x.slice(5).replace('-','.')):'';
const periodLabel=b=>b?.period?.start_date?shortDate(b.period.start_date)+'–'+shortDate(b.period.end_date):'';
function delta(item){
 if(!item)return '';
 const value=item.change;
 if(value?.state!=='COMPARABLE'||!Number.isFinite(value.absolute)){
   return '<span class="story-trend no-compare" title="두 기간을 비교할 수 없음">비교 불가</span>';
 }
 const d=value.absolute;
 if(d===0)return '<span class="story-trend flat" aria-label="이전 같은 기간과 변화 없음" title="변화 없음">—</span>';
 const up=d>0, diff=count(Math.abs(d)), desc='이전 같은 기간보다 '+diff+'건 '+(up?'증가':'감소');
 return '<span class="story-trend '+(up?'up':'down')+'" aria-label="'+H(desc)+'" title="'+H(desc)+'"><span aria-hidden="true">'+(up?'▲':'▼')+' '+H(diff)+'</span></span>';
}
function measure(x){return observed(x)?count(x.current.value)+'건'+(limited(x)?' 이상':''):'관측 없음'}
function chart(series){
 const block=series?.series?.find(s=>s.source_code==='instagram_graph');
 const points=block?.points||[], vals=points.map(p=>p.value);
 if(!vals.some(v=>typeof v==='number'))return '<p class="box">표시할 일별 관측 기록이 없어요.</p>';
 const max=Math.max(1,...vals.filter(v=>typeof v==='number')), step=600/points.length;
 return '<svg class="bar-chart" viewBox="0 0 600 180" role="img" aria-label="인스타그램 일별 확인 게시물, 관측되지 않은 날은 비워 둔 막대그래프"><path d="M0 166H600 M0 92H600 M0 18H600" fill="none" stroke="#dfcfca"/>'+points.map((p,i)=>{
   if(typeof p.value!=='number')return '';
   const h=Math.max(1,p.value/max*148);
   return '<rect x="'+(i*step).toFixed(1)+'" y="'+(166-h).toFixed(1)+'" width="'+Math.max(1,step-3).toFixed(1)+'" height="'+h.toFixed(1)+'" fill="'+(i>=points.length-7?'#ad3047':'#c5aaa2')+'"><title>'+H(p.start_date)+' · '+count(p.value)+'건'+(['LIMITED','PARTIAL'].includes(p.coverage)?' 이상':'')+'</title></rect>';
 }).join('')+'</svg><div class="chart-axis"><span>'+shortDate(points[0]?.start_date)+'</span><span>'+shortDate(points.at(-1)?.start_date)+'</span></div><p class="chart-label">Instagram에서 확인된 게시물 · 최근 7일은 붉은색, 미관측일은 빈칸</p>';
}
function rankLink(x){
 if(!validFood(x.food?.food_id))return '';
 return '<a class="rank" href="#food/'+x.food.food_id+'"><span class="index">'+H(x.rank)+'</span><span>'+H(x.food.canonical_name)+'</span><b>'+H(measure(x))+' '+delta(x)+'</b></a>';
}
function brief(f,x){
 if(!validFood(f.food_id))return '';
 return '<a class="brief" href="#food/'+f.food_id+'">'+(PHOTO[f.food_id]?pic(f):'<span class="paper-index" aria-hidden="true">'+(x?'0'+H(x.rank):'MZ')+'</span>')+'<span class="kicker">'+(x?H(x.rank)+'면 순위 · '+H(measure(x)):'메뉴 기사')+'</span><h3>'+H(f.canonical_name)+'</h3><p class="note">관측 기록과 신고 제품 보기</p></a>';
}
function displayMeasure(x){
 return observed(x)?H(count(x.current.value))+'<small>건'+(limited(x)?' 이상':'')+'</small>':'—';
}
let stopLeaderboard=()=>{};
const leaderboardSlides=(rows,fallback)=>rows.length?rows.filter(x=>validFood(x?.food?.food_id)).slice(0,5):fallback?[{food:fallback}]:[];
function leaderboardMarkup(slides){
 const multi=slides.length>1;
 return '<section id="leaderboard" class="leaderboard" aria-label="이번 주 메뉴 순위" aria-roledescription="캐러셀"><div id="rank-display"></div>'+(multi?'<div class="rank-controls"><button type="button" id="rank-toggle" class="rank-toggle" aria-controls="rank-display">일시정지</button><div class="rank-pages" role="group" aria-label="순위 선택"><button type="button" class="rank-arrow" data-rank-step="-1" aria-label="이전 메뉴">‹</button>'+slides.map((slide,i)=>'<button type="button" class="rank-page" data-rank-index="'+i+'" aria-label="'+H(slide.rank||i+1)+'위 '+H(slide.food.canonical_name)+'">'+H(slide.rank||i+1)+'</button>').join('')+'<button type="button" class="rank-arrow" data-rank-step="1" aria-label="다음 메뉴">›</button></div></div>':'')+'</section>';
}
function setupLeaderboard(slides,token){
 if(!slides.length)return;
 const carousel=q('#leaderboard'), stage=q('#rank-display'), toggle=q('#rank-toggle');
 const reduce=window.matchMedia('(prefers-reduced-motion: reduce)'), supportsAuto=slides.length>1;
 let index=0, timer, serial=0, running=supportsAuto&&!reduce.matches, hover=false, touch, stopped=false;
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
   index=(next+slides.length)%slides.length;
   const version=++serial, slide=slides[index], f=slide.food, rank=slide.rank, name=H(f.canonical_name), link='#food/'+f.food_id;
   const rankCaption=rank?'인스타그램 관측 · '+H(rank)+'위':'이번 주 메뉴';
   const visual=PHOTO[f.food_id]?pic(f):'<span class="rank-print" aria-hidden="true"><small>이번 주 순위</small><b>'+H(rank??'—')+'</b><span>'+name+'</span></span>';
   stage.innerHTML='<article class="news-lead rank-slide" aria-roledescription="슬라이드" aria-label="'+H(index+1)+' / '+H(slides.length)+'"><div class="news-copy"><span class="kicker">'+rankCaption+'</span><h2><a href="'+link+'">'+name+'</a></h2><div class="scan-facts"><div><strong>'+displayMeasure(slide)+'</strong><span>인스타그램 · 7일</span></div><div><strong id="hero-supply">…</strong><span>신고 제품 · 누적</span></div></div><a class="story-link" href="'+link+'">기사 읽기 →</a></div><div class="news-cover'+(PHOTO[f.food_id]?'':' photos-unavailable')+'">'+visual+'</div></article>';
   carousel.querySelectorAll('[data-rank-index]').forEach(btn=>btn.setAttribute('aria-current',String(Number(btn.dataset.rankIndex)===index)));
   const valid=()=>!stopped&&token===seq&&version===serial;
   q('#hero-chart-title').textContent=f.canonical_name+' · 최근 30일 게시물';
   q('#hero-chart').innerHTML=note('관측 기록을 불러오는 중…');
   supply(f.food_id).then(x=>{if(valid())q('#hero-supply').innerHTML=typeof takeTotal(x)==='number'?H(count(takeTotal(x)))+'<small>건</small>':'—';}).catch(()=>{if(valid())q('#hero-supply').textContent='—';});
   if(q('#rank-evidence').open||index===0)timeline(f.food_id).then(x=>{if(valid())q('#hero-chart').innerHTML=chart(x);}).catch(()=>{if(valid())q('#hero-chart').innerHTML=note('관측 기록을 불러오지 못했어요.');});
   if(announce)say((rank?rank+'위 ':'')+f.canonical_name);
 }
 function manual(next){runningState(false);move(next,true);}
 const evidence=q('#rank-evidence');
 evidence.addEventListener('toggle',()=>{
   if(!evidence.open)return;
   runningState(false);
   const version=serial;
   timeline(slides[index].food.food_id).then(x=>{if(seq===token&&version===serial)q('#hero-chart').innerHTML=chart(x);}).catch(()=>{if(seq===token&&version===serial)q('#hero-chart').innerHTML=note('관측 기록을 불러오지 못했어요.');});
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
   const motionChange=e=>{if(e.matches)runningState(false)};
   reduce.addEventListener('change',motionChange);
   stopLeaderboard=()=>{stopped=true;clearTimeout(timer);document.removeEventListener('visibilitychange',schedule);reduce.removeEventListener('change',motionChange);};
 }
 move(0);runningState(running);
}

async function home(token){
 view('<div class="news-head">'+title('이번 주 브리핑')+'</div>'+note('메뉴를 불러오는 중…'),token);
 const [rf,rc]=await Promise.allSettled([ranks(),catalog()]);
 if(token!==seq)return;
 const ranking=rf.status==='fulfilled'?rf.value:null, all=rc.status==='fulfilled'?rc.value:[];
 if(!ranking&&!all.length){view(fail('메뉴를 불러오지 못했어요.'),token);return}
 const rows=ranking?.items||[], top=rows[0], fallback=all.find(f=>PHOTO[f.food_id])||all[0], f=top?.food||fallback, cap=periodLabel(ranking?.basis);
 const slides=leaderboardSlides(rows,f);
 const more=rows.length?rows.slice(1,3).map(x=>storyRow(x.food,x)).join(''):all.filter(x=>x.food_id!==f?.food_id).slice(0,2).map(x=>storyRow(x,null)).join('');
 view('<div class="news-head">'+title('이번 주 브리핑')+'<small>'+cap+'</small></div>'+(slides.length?leaderboardMarkup(slides):note('관측된 메뉴가 아직 없어요.'))+'<section class="quick-feed"><div class="feed-heading"><h2>다음 기사</h2><a class="story-link" href="#articles">전체 보기 →</a></div><div class="story-feed home-stories">'+more+'</div></section><details class="evidence-fold" id="rank-evidence"><summary>그래프와 출처 보기</summary><div class="evidence-inner"><section><span class="figure-label" id="hero-chart-title">최근 30일 게시물</span><div id="hero-chart"></div></section><aside><div class="source-note"><strong>Instagram</strong><p>같은 7일 동안 각 메뉴에서 확인된 게시물. 수집이 제한된 값은 ‘이상’으로 표시해요.</p></div><div class="source-note"><strong>식품안전나라</strong><p>품목 신고 건수로, 판매량이나 현재 판매 여부를 뜻하지 않아요.</p></div><div class="source-note"><strong>증감 표기</strong><p>두 기간을 비교할 수 있는 메뉴에만 붙였어요.</p></div></aside></div></details>',token);
 setupLeaderboard(slides,token);

}

function storyRow(f,r){
 if(!validFood(f.food_id))return '';
 const number=r?'<span class="story-rank" aria-label="'+H(r.rank)+'위">'+H(r.rank)+'</span>':'';
 return '<a class="story-row" data-story-id="'+H(f.food_id)+'" href="#food/'+H(f.food_id)+'">'+number+(PHOTO[f.food_id]?'<img src="'+PHOTO[f.food_id]+'" alt="" width="64" height="48" loading="lazy">':'')+'<span class="story-row-name"><strong>'+H(f.canonical_name)+'</strong>'+delta(r)+'</span><svg class="story-arrow" aria-hidden="true" viewBox="0 0 20 20"><path d="m7 4 6 6-6 6" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></a>';
}
async function articles(token){
 const header='<div class="section-head">'+title('메뉴 기사')+'</div>';
 view(header,token,true);
 const [a,r]=await Promise.allSettled([catalog(),ranks()]);
 if(token!==seq)return;
 if(a.status!=='fulfilled'){view(header+fail('메뉴를 불러오지 못했어요.'),token);return}
 const index=(r.status==='fulfilled'&&Array.isArray(r.value.items)?r.value.items:[]).filter(x=>validFood(x.food?.food_id)).sort((a,b)=>a.rank-b.rank);
 const key=term.replace(/\s+/g,'').toLowerCase(), inRank=new Set(index.map(x=>x.food.food_id));
 const matches=f=>!key||[f.canonical_name,...(f.aliases||[])].some(x=>String(x).replace(/\s+/g,'').toLowerCase().includes(key));
 const byId=new Map(a.value.map(f=>[f.food_id,f]));
 const ranked=index.filter(x=>matches(byId.get(x.food.food_id)||x.food));
 const others=a.value.filter(f=>!inRank.has(f.food_id)&&matches(f));
 const rankedHTML=ranked.map(x=>storyRow(byId.get(x.food.food_id)||x.food,x)).join('');
 const otherHTML=others.map(f=>storyRow(f,null)).join('');
 const countAll=ranked.length+others.length;
 view('<div class="section-head article-head">'+title(key?'메뉴 검색':'메뉴 기사')+(key?note('‘'+term+'’ · '+countAll+'건'):note('최근 7일 인스타그램 순위 · 전주 대비 변화'))+'</div>'+
  (countAll?'<div class="story-feed">'+rankedHTML+(otherHTML?'<section class="story-others"><h2>다른 메뉴</h2>'+otherHTML+'</section>':'')+'</div>':'<p class="box">일치하는 메뉴가 없어요.</p>')+
  (key?'':'<details class="evidence-fold" id="rising-articles"><summary>최근 언급이 늘어난 메뉴</summary><div id="trend-data"></div></details>'),token);
 const rising=q('#rising-articles');
 if(rising)rising.addEventListener('toggle',()=>{if(rising.open){trend='rising';showTrend(token);}});
}

async function detail(id,token,restore){
 if(!validFood(id)){view(fail('이 메뉴는 열 수 없어요.'),token);return}
 view(back('articles','메뉴 기사')+title('기사를 불러오는 중…'),token,true);
 const result=await Promise.allSettled([catalog(),supply(id),ranks(),timeline(id)]);
 if(token!==seq)return;
 const [list,info,ranking,history]=result.map(x=>x.status==='fulfilled'?x.value:null);
 const f=list?.find(x=>x.food_id===id)||info?.food;
 if(!f){view(back('articles','메뉴 기사')+fail('기사를 불러오지 못했어요.'),token);return}
 const rank=ranking?.items?.find(x=>x.food.food_id===id), products=(info?.recent_products||[]).filter(p=>validNo(p.report_no));
 const selected=selection(id);
 const rows=products.map(p=>'<label class="product"><input type="checkbox" data-pick="'+H(p.report_no)+'" '+(selected.has(p.report_no)?'checked':'')+'><span class="title"><strong>'+H(p.name)+'</strong><small>'+H([p.maker,p.food_type].filter(Boolean).join(' · '))+'</small></span><span class="report">'+H(p.report_no)+'</span></label>').join('');
 const increase=rank?.change;
 const summary=increase?.state==='COMPARABLE'&&Number.isFinite(increase.absolute)&&increase.absolute?'이전 7일보다 '+count(Math.abs(increase.absolute))+'건 '+(increase.absolute>0?'더 확인됐어요.':'덜 확인됐어요.'):'게시물 기록과 식품안전나라의 품목 신고를 따로 살펴볼 수 있어요.';
 const named=H(f.canonical_name);
 const headline=named;
 const total=takeTotal(info);
 view('<div class="article-layout"><nav class="toc" aria-label="기사 목차">'+back('articles','메뉴 기사')+
 '<button data-jump="observed">최근 동향</button><button data-jump="market">신고 제품</button><button data-jump="references">출처</button></nav><article><header class="article-lead"><div><span class="kicker">메뉴 기사'+(rank?' · '+H(rank.rank)+'위':'')+'</span><h1 tabindex="-1">'+headline+'</h1><p>'+H(summary)+'</p><div class="inline-actions"><button class="bookmark-btn" data-bookmark="'+H(id)+'" aria-pressed="false">'+bookmarkIcon+'기사 스크랩</button><button class="btn alt" data-jump="market">신고 제품 보기 ↓</button></div><div class="quick-read"><div class="facts"><div><strong>'+H(measure(rank))+'</strong><small>7일 확인 게시물</small></div><div><strong>'+(typeof total==='number'?count(total)+'건':'—')+'</strong><small>식품안전나라 신고 제품</small></div></div></div></div>'+(PHOTO[id]?'<div class="article-image">'+pic({food_id:id})+'</div>':'')+'</header><section id="observed" class="article-section"><h2>최근 동향</h2>'+chart(history)+'</section><section id="market" class="article-section"><h2>신고 제품 비교</h2>'+note('제품을 두 개 고르면 신고된 원재료를 나란히 볼 수 있어요.')+
 (rows?'<form id="product-picks" data-food="'+H(id)+'"><fieldset style="border:0;padding:0;margin:0"><legend class="sr">비교할 제품 두 개</legend>'+rows+'</fieldset><div class="compare-tray"><span><strong id="picked-count">'+selected.size+'개 선택</strong><small id="pick-limit">최대 2개</small></span><button class="btn dark" id="compare-go" '+(selected.size===2?'':'disabled')+'>원재료 비교</button></div></form>':info?'<p class="box">표시할 신고 제품이 없어요.</p>':fail('신고 제품을 불러오지 못했어요.'))+'</section><section id="references" class="article-section"><h2>출처</h2>'+note('Instagram 게시물은 수집된 범위의 관측치이고, 식품안전나라 제품은 품목 신고 건수입니다. 두 지표 모두 판매량은 아니에요.')+'</section></article></div>',token,!restore);
 if(restore&&q('#market'))q('#market').scrollIntoView({block:'start'});
 accountApi('bookmarks').then(ids=>{if(token===seq&&q('[data-bookmark]'))bookmarkText(q('[data-bookmark]'),ids.includes(id));}).catch(()=>{});
}

async function showTrend(token){
 const mode=trend,panel=q('#trend-data');if(!panel)return;
 panel.innerHTML='<p class="box">불러오는 중…</p>';
 main.querySelectorAll('[data-trend]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.trend===mode)));
 try{
  if(mode==='popular'){
   const r=await api('trends/rankings?source=instagram_graph&period=7d&limit=5');
   if(seq!==token||mode!==trend||!panel.isConnected)return;
   const period=r.basis?.period;
   panel.innerHTML=r.items?.length?r.items.map(({food,current})=>foodLink(food.food_id,food.canonical_name,'Instagram 게시물',count(current?.value)+(current?.coverage==='LIMITED'||current?.coverage==='PARTIAL'?'건 이상':'건'))).join('')+(period?note(period.start_date+' ~ '+period.end_date+' · 판매량 아님'):''):'<p class="box">7일간 비교할 관측 기록이 아직 부족해요.</p>';
  }else{
   const result=await Promise.all([api('trends/lists?type=rising&limit=5'),api('trends/lists?type=candidate_rising&limit=5')]);
   if(seq!==token||mode!==trend||!panel.isConnected)return;
   const approved=result[0].items||[],candidates=(result[1].items||[]).filter(x=>x.rise?.status==='RISING');
   panel.innerHTML=approved.length||candidates.length?approved.map(x=>validFood(x.food_id)?foodLink(x.food_id,x.name||x.canonical_name,'언급 증가 확인'):('<div class="row"><strong>'+H(x.name||x.canonical_name)+'</strong></div>')).join('')+candidates.map(x=>'<div class="row"><span class="title"><strong>'+H(x.name||x.canonical_name)+'</strong><small>신규 후보 · 언급 증가 확인</small></span></div>').join('')+note('비교할 수 있는 이전 관측을 기준으로 판단했어요.'):'<p class="box">아직 언급이 늘어난 메뉴가 없어요.</p>';
  }
 }catch{if(seq===token&&mode===trend&&panel.isConnected)panel.innerHTML=fail('관심 기록을 불러오지 못했어요.')}
}
function spec(p,no){
 if(!p)return '<article class="spec"><h2>제품 정보를 불러오지 못했어요</h2>'+note('품목보고번호 '+no)+'</article>';
 const list=p.ingredients||[];
 return '<article class="spec"><h2>'+H(p.name)+'</h2><p class="note">'+H(p.maker?.name||'제조사 미기재')+'</p><p class="note">품목번호 '+H(no)+'<br>보고일 '+H(p.reported_on||'미기재')+'</p><h3 class="block">원재료 '+(list.length?list.length+'개':'')+'</h3>'+(list.length?'<ol>'+list.map(i=>'<li>'+H(i.label)+'</li>').join('')+'</ol>':note('신고 자료에 원재료 정보가 없어요.'))+'</article>';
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
 view('<div class="compare-page">'+back('food/'+id+'/picks','제품 선택')+title('원재료 비교')+note('식품안전나라 · 기재된 원재료를 표시 순서대로 비교해요.')+(healthy&&names.length?'<p class="box block">같은 이름으로 기재된 재료: '+H(names.join(', '))+'</p>':'')+'<div class="compare-grid">'+docs.map((p,i)=>spec(p,ids[i])).join('')+'</div>'+note('표기는 함량·판매 여부를 뜻하지 않아요.')+(healthy?(user.failed?fail('계정 정보를 불러오지 못했어요.'):!user.email?'<p class="block"><button class="btn dark" data-review-login>로그인하고 스크랩 저장</button></p>':'<details class="save-form"><summary>스크랩북에 오리기</summary><form id="save-pair"><label class="field">이 제품을 살펴보는 이유<textarea id="why" name="why" maxlength="300" required placeholder="예: 냉동 생지로 운영할 수 있는지 확인"></textarea></label><button class="btn dark">스크랩 저장</button> <span class="form-error" role="alert"></span></form></details>'):fail('비교를 완료하려면 두 제품을 모두 불러와야 해요.'))+'</div>',token);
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
 const intro='<div class="section-head">'+title('스크랩북')+note('오려 둔 제품 비교와 검토 메모')+'</div>';
 view(intro+note('저장한 검토를 불러오는 중…'),token,true);
 try{
  const [data,foods,bookmarks]=await Promise.all([accountApi('reviews'),catalog().catch(()=>[]),accountApi('bookmarks')]);
  if(token!==seq)return;
  const articles=bookmarks.map(id=>foods.find(f=>f.food_id===id)).filter(Boolean).map(f=>brief(f)).join('');
  const articlesBlock='<section class="article-section bookmarked-list"><h2>저장한 기사</h2>'+(articles?'<div class="briefs">'+articles+'</div>':note('기사에서 스크랩 버튼을 누르면 여기 보여요.'))+'</section>';
  const clips=data.map(r=>'<article class="clip">'+(PHOTO[r.id]?pic({food_id:r.id},false):'')+'<span class="stamp">검토 메모</span><h2>'+H(foods.find(f=>f.food_id===r.id)?.canonical_name||'제품 비교')+'</h2><p class="note">'+H(r.names.join(' · '))+'</p><blockquote>“'+H(r.reason)+'”</blockquote><a class="story-link" href="#compare/'+H(r.id)+'/'+r.ids.map(H).join('/')+'">비교 다시 보기 →</a><details class="clip-remove"><summary>메모 삭제</summary><button class="btn alt" data-remove-review="'+H(r.id)+'" data-products="'+H(r.ids.join(','))+'">지우기</button></details></article>').join('');
  view(intro+articlesBlock+'<section class="article-section"><h2>비교 메모</h2>'+(clips?'<div class="clip-grid">'+clips+'</div>':note('두 제품을 비교하고 이유를 남기면 여기 모여요.'))+'</section>',token);
 }catch(err){
  if(token!==seq)return;
  view(intro+(err.status===401?'<div class="box"><p>로그인하면 비교와 메모를 저장할 수 있어요.</p><button class="btn dark" data-review-login>로그인</button></div>':fail('스크랩북을 불러오지 못했어요.')),token);
 }
}

let stopNearby=()=>{};
function nearby(token){
 if(!view('<div class="section-head">'+title('근처 가게')+'</div><div id="near-app"></div>',token,true))return;
 const root=q('#near-app');
 if(typeof window.mountMZNearby==='function'){
   stopNearby=window.mountMZNearby({root,escape:H,region:areaDefault})||(()=>{});
 }else root.innerHTML=note('지도를 불러오지 못했어요.');
}
function render(){
 stopLeaderboard();stopLeaderboard=()=>{};stopNearby();stopNearby=()=>{};
 const [screen,id,a,b]=route(),t=++seq;
 main.setAttribute('aria-busy','true');window.scrollTo(0,0);updateProgress();
 document.querySelectorAll('[data-nav]').forEach(link=>link.dataset.nav===(['near','saved','articles'].includes(screen)?screen:screen==='food'||screen==='compare'?'articles':'home')?link.setAttribute('aria-current','page'):link.removeAttribute('aria-current'));
 if(screen==='food')detail(id,t,a==='picks');else if(screen==='compare')compare(id,a,b,t);else if(screen==='saved')saved(t);else if(screen==='articles')articles(t);else if(screen==='near')nearby(t);else if(screen==='account')accountView(t);else if(screen==='login'||screen==='signup'){session().catch(()=>{}).then(()=>{if(t===seq)accountForm(screen,t);});}else if(screen==='forgot'||screen==='reset')recover(screen,id,t);else if(screen==='verify')confirmEmail(id,t);else if(screen==='privacy')privacy(t);else home(t);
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
 const amount=route()[0]==='food'&&height>0?Math.min(100,100*window.scrollY/height):0;
 document.documentElement.style.setProperty('--progress',amount+'%');
}
window.addEventListener('scroll',updateProgress,{passive:true});
window.addEventListener('resize',updateProgress);
document.querySelectorAll('.app-tabs a').forEach(link=>link.addEventListener('click',()=>{if(link.dataset.nav==='articles')term='';if(location.hash===link.hash)render();}));
window.addEventListener('hashchange',render);session().catch(()=>{});render();
