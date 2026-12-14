from pathlib import Path
import shutil
src = Path('../public')
assets = Path('build/assets')
shutil.copytree(src, assets, ignore=shutil.ignore_patterns("kakao-local-config.js"))
(assets / "kakao-local-config.js").write_text("window.MZ_KAKAO_JS_KEY = '';\n")
(assets/"studio.html").rename(assets/"index.html")
js = assets/'studio.js'
text = js.read_text()
assert text.count(" if(screen==='food')detail(") == 1
text = text.replace(" if(screen==='food')detail(", """
 if(['account','saved','login','signup','forgot','reset','verify'].includes(screen)){
   view('<section class="simple">'+title('내 계정')+note('스크랩과 비교 메모는 수업용 서버에 연결해야 저장할 수 있어요.')+'<a class="btn dark" href="mzfood://connect">USB로 연결한 서버 열기</a></section>',t);
   return;
 }
 if(screen==='food')detail(""")
start = text.index("async function accountApi(path, body){")
end = text.index("function accountLabel",start)
text = text[:start]+"""async function accountApi(path, body){
 if(path==='session')return {email:null,mail_enabled:false};
 throw Object.assign(new Error('서버 연결이 필요해요.'),{status:401});
}
"""+text[end:]
text=text.replace("email?'내 계정':'로그인'","email?'내 계정':'서버 연결'")
js.write_text(text)
index=assets/'index.html'
index.write_text(index.read_text().replace('id="account-link">로그인','id="account-link">서버 연결').replace('메뉴 브리핑</span>','공개 자료</span>'))
