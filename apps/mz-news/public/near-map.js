(() => {
  'use strict';
  // Building centroids: https://mapcarta.com/ko/W367153975 , https://mapcarta.com/ko/W146198223
  // Campus locations: https://www.kunsan.ac.kr/kuncoop/index.kunsan?menuCd=DOM_000013703001000000
  // Off-campus: https://local.lazyscheme.com/places/ls23c9xsj6xchza2tp/ , https://alf.purpleo.kr/article/38542
  const cafes = [
    ['카페미르','국립군산대 대학본부 1층',[35.94698,126.68145]],
    ['카페아홀','국립군산대 아카데미홀 1층',[35.94235,126.68335]],
    ['메가MGC커피 군산대점','군산시 황룡로 10',[35.9451765655064,126.686332772466]]
  ];
  const kakao = name => 'https://map.kakao.com/?q='+encodeURIComponent(name);
  let loading;
  function library() {
    if (!loading) {
      const base='https://unpkg.com/leaflet@1.9.4/dist/leaflet.';
      const style=Object.assign(document.createElement('link'),{rel:'stylesheet',href:base+'css',integrity:'sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY='});
      const script=Object.assign(document.createElement('script'),{src:base+'js',integrity:'sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo='});
      loading=Promise.all([style,script].map(el=>new Promise((ok,fail)=>{
        el.crossOrigin='anonymous'; el.onload=ok; el.onerror=fail; document.head.append(el);
      }))).then(()=>window.L).catch(err=>{loading=null;style.remove();script.remove();throw err});
    }
    return loading;
  }
  window.mountMZNearby=({root,escape:H,region='군산대학교'})=>{
    let map,observer,stopped=false,timer,selected=-1;
    const pins=[];
    root.innerHTML=`<section class="mz-near" aria-label="군산대학교 주변 카페">
      <header><h2>군산대 주변 카페 <small>예시 3곳 · 실시간 검색 아님</small></h2><button type="button" data-fit>전체 보기</button></header>
      <div class="mz-sheet">
        <div class="mz-chart"><div class="mz-geo" role="region" aria-label="카페 세 곳의 건물 위치"></div><span class="mz-hint" role="status">지도를 불러오는 중…</span></div>
        <div class="mz-index">${cafes.map(([name,address],i)=>`
        <div class="mz-row"><button type="button" aria-pressed="false" data-pin="${i}"><b>${i+1}</b><span>${name}<small>${address}</small></span></button>
          <a href="${kakao('군산 '+name)}" target="_blank" rel="noopener noreferrer" aria-label="${name} 카카오맵에서 열기">카카오맵 ↗</a></div>`).join('')}</div>
      </div>
      <p>핀은 건물 기준이에요. 영업 여부와 판매 메뉴는 매장에 확인해 주세요.</p>
      <details class="evidence-fold"><summary>다른 지역에서 찾기</summary><form id="nearby"><label class="field">기준 지역<input name="area" value="${H(region)}" required maxlength="60"></label>
      <label class="field">업종<select name="kind"><option>카페</option><option>디저트 가게</option><option>베이커리</option></select></label>
      <div id="maps" class="maps"><a class="btn dark" target="_blank" rel="noopener noreferrer">카카오맵에서 검색 ↗</a><a class="btn alt" target="_blank" rel="noopener noreferrer">Google Maps ↗</a></div></form></details>
    </section>`;
    const $=selector=>root.querySelector(selector);
    const chart=$('.mz-geo'), status=$('.mz-hint'), form=$('form'), links=form.querySelectorAll('a'), buttons=root.querySelectorAll('[data-pin]');
    function update(){
      const area=form.elements.area.value.trim(),query=area+' '+form.elements.kind.value;
      links[0].href=kakao(query); links[1].href='https://www.google.com/maps/search/?api=1&query='+encodeURIComponent(query);
      $('#maps').hidden=!area;
    }
    form.oninput=update; form.onchange=update; form.onsubmit=e=>{e.preventDefault();update();if(form.elements.area.value.trim())links[0].click()};update();
    const bounds=cafes.map(c=>c[2]);
    function select(i){
      selected=i;
      buttons.forEach((b,n)=>b.setAttribute('aria-pressed',String(n===i)));
      pins.forEach((pin,n)=>{pin.getElement()?.classList.toggle('mz-active',i===n);pin.setZIndexOffset(i===n?1000:0)});
      if (!map || !pins.length) return;
      if (i<0) {map.closePopup();map.fitBounds(bounds,{padding:[40,44],maxZoom:16,animate:false});return}
      map.setView(bounds[i],17,{animate:false});pins[i].openPopup();
    }
    buttons.forEach((b,i)=>b.onclick=()=>{
      select(i);
      if(chart.getBoundingClientRect().top<60)chart.scrollIntoView({block:'center'});
    });
    $('[data-fit]').onclick=()=>select(-1);
    function warn(){status.hidden=false;status.textContent='지도가 안 보이면 목록에서 카카오맵을 열어 주세요.'}
    timer=setTimeout(warn,9000);
    library().then(L=>{
      if(stopped||!root.isConnected)return;
      map=L.map(chart,{scrollWheelZoom:false}).fitBounds(bounds,{padding:[40,44],maxZoom:16});
      const layer=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'});
      layer.on('tileload',()=>{clearTimeout(timer);status.hidden=true});
      layer.on('tileerror',()=>{if(!chart.querySelector('.leaflet-tile-loaded'))warn()});
      layer.addTo(map);
      cafes.forEach(([name,address,point],i)=>{
        const icon=L.divIcon({className:'mz-pin',html:'<b>'+(i+1)+'</b>',iconSize:[34,34],iconAnchor:[17,34],popupAnchor:[0,-33]});
        const pin=L.marker(point,{title:name,icon}).addTo(map).bindPopup('<strong>'+name+'</strong><br>'+address,{closeButton:false});
        pin.getElement().setAttribute('aria-label',name);
        pin.on('click',()=>select(i));pins.push(pin);
      });
      if(selected>=0)select(selected);
      observer=new ResizeObserver(()=>{map.invalidateSize({pan:false});if(selected<0)select(-1)});observer.observe(chart);
    }).catch(warn);
    return ()=>{stopped=true;clearTimeout(timer);observer?.disconnect();map?.remove()};
  };
})();
