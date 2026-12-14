(() => {
  'use strict';
  const fallback = window.mountMZNearby;
  const key = window.MZ_KAKAO_JS_KEY;
  if (!/^[0-9a-f]{32}$/i.test(key || '')) return;
  const CAMPUS = [35.94595, 126.68288];
  const RADIUS = 1500;
  let pending;
  function sdk() {
    if (window.kakao?.maps?.services) return Promise.resolve(window.kakao.maps);
    if (!pending) {
      pending = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        const timeout = setTimeout(fail, 12000);
        function fail() {clearTimeout(timeout);script.remove();reject(new Error('Kakao Maps unavailable'));}
        script.src='https://dapi.kakao.com/v2/maps/sdk.js?appkey='+encodeURIComponent(key)+'&autoload=false&libraries=services';
        script.onerror=fail;
        script.onload=()=>{
          if(!window.kakao?.maps?.load){fail();return;}
          window.kakao.maps.load(()=>{
            clearTimeout(timeout);
            if(window.kakao.maps.services?.Places)resolve(window.kakao.maps);else fail();
          });
        };
        document.head.append(script);
      }).catch(err=>{pending=null;throw err;});
    }
    return pending;
  }
  const icons = {CE7:'카페', FD6:'음식점'};
  const linkFor = (id,mode) => 'https://map.kakao.com/link/'+mode+'/'+id;
  const searchLink = query => 'https://map.kakao.com/link/search/'+encodeURIComponent(query);
  window.mountMZNearby = options => {
    const {root,escape:H} = options;
    let ended=false, serial=0, disposeFallback, map, observer, maps, places, center, popup, points=[], moveListener, resizeFrame;
    root.innerHTML=`<section class="mz-near mz-kakao" aria-label="카카오맵 가게 찾기">
      <header><div><h2>군산대 주변 가게</h2><p class="note">군산대학교 주변 1.5km</p></div><a class="btn alt" href="${searchLink('군산대학교 카페')}" target="_blank" rel="noopener noreferrer">카카오맵 ↗</a></header>
      <div class="mz-filters" role="group" aria-label="업종"><button type="button" data-kind="CE7" aria-pressed="true">카페</button><button type="button" data-kind="FD6" aria-pressed="false">음식점</button></div>
      <div class="mz-sheet">
        <div class="mz-chart"><div class="mz-geo" role="region" aria-label="군산대 주변 가게 지도"></div><span class="mz-hint" role="status">카카오맵을 불러오는 중…</span></div>
        <div class="mz-index"><p class="mz-result note" role="status">주변 가게를 불러오는 중…</p><div class="mz-live-list"></div></div>
      </div>
      <p>거리 표시는 군산대 기준 직선거리예요. 영업시간과 판매 메뉴는 매장에 확인해 주세요.</p>
    </section>`;
    const $=s=>root.querySelector(s);
    const chart=$('.mz-geo'), status=$('.mz-hint'), list=$('.mz-live-list'), result=$('.mz-result'), external=$('header a');
    const filters=[...root.querySelectorAll('[data-kind]')];
    function clearPins() {
      popup?.close();
      for(const pin of points){maps.event.removeListener(pin.marker,'click',pin.click);pin.marker.setMap(null);}
      points=[];
    }
    function choose(index) {
      const pin=points[index];
      if(!pin)return;
      list.querySelectorAll('[data-place]').forEach((el,i)=>el.setAttribute('aria-pressed',String(i===index)));
      const name=document.createElement('p');
      name.className='mz-popup-name';
      name.textContent=pin.name;
      popup.setContent(name);
      popup.open(map,pin.marker);
      map.panTo(pin.point);
    }
    function getPlaces(kind) {
      const ticket=++serial;
      filters.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.kind===kind)));
      external.href=searchLink('군산대학교 '+icons[kind]);
      clearPins();
      list.innerHTML='';
      result.textContent='주변 가게를 불러오는 중…';
      places.categorySearch(kind,(rows,state)=>{
        if(ended||serial!==ticket)return;
        if(state!==maps.services.Status.OK){
          result.textContent=state===maps.services.Status.ZERO_RESULT?'이 주변에서 찾은 가게가 없어요.':'가게 목록을 불러오지 못했어요. 위 카카오맵 링크로 확인해 주세요.';
          return;
        }
        for(const place of rows){
          const id=String(place.id), lat=Number(place.y), lng=Number(place.x);
          if(!/^\d+$/.test(id)||!Number.isFinite(lat)||!Number.isFinite(lng)||!place.place_name)continue;
          const index=points.length, point=new maps.LatLng(lat,lng);
          const marker=new maps.Marker({map,position:point,title:place.place_name});
          const click=()=>choose(index);
          maps.event.addListener(marker,'click',click);
          points.push({id,point,marker,click,name:place.place_name,address:place.road_address_name||place.address_name||'',distance:place.distance===''?NaN:Number(place.distance)});
        }
        result.textContent=points.length?'가까운 '+icons[kind]+' '+points.length+'곳':'이 주변에서 찾은 가게가 없어요.';
        list.innerHTML=points.map((p,i)=>`<div class="mz-row"><button type="button" aria-pressed="false" data-pin="${i}" data-place="${p.id}"><b>${i+1}</b><span>${H(p.name)}<small>${H(p.address)}${Number.isFinite(p.distance)?' · '+(p.distance>=1000?(p.distance/1000).toFixed(1)+'km':p.distance+'m'):''}</small></span></button><a href="${linkFor(p.id,'to')}" target="_blank" rel="noopener noreferrer" aria-label="${H(p.name)} 길찾기">길찾기 ↗</a></div>`).join('');
        if(points.length){
          const bounds=new maps.LatLngBounds(); bounds.extend(center);
          for(const p of points)bounds.extend(p.point);
          map.setBounds(bounds,36,32,36,32);
        }
      },{location:center,radius:RADIUS,sort:maps.services.SortBy.DISTANCE,size:10});
    }
    list.onclick=e=>{const b=e.target.closest('[data-pin]');if(b)choose(Number(b.dataset.pin));};
    sdk().then(api=>{
      if(ended||!root.isConnected)return;
      maps=api;
      center=new maps.LatLng(...CAMPUS);
      map=new maps.Map(chart,{center,level:5});
      popup=new maps.InfoWindow({removable:true});
      places=new maps.services.Places();
      status.hidden=true;
      for(const b of filters)b.onclick=()=>getPlaces(b.dataset.kind);
      moveListener=()=>{if(!resizeFrame)resizeFrame=requestAnimationFrame(()=>{resizeFrame=0;if(!ended){const before=map.getCenter();map.relayout();map.setCenter(before);}});};
      if(window.ResizeObserver){observer=new ResizeObserver(moveListener);observer.observe(chart);}
      getPlaces('CE7');
    }).catch(()=>{
      if(ended||!root.isConnected)return;
      if(fallback)disposeFallback=fallback(options);
      else{status.textContent='지도를 불러오지 못했어요.';result.textContent='위 링크로 카카오맵에서 찾아봐 주세요.';}
    });
    return ()=>{ended=true;serial++;if(resizeFrame)cancelAnimationFrame(resizeFrame);observer?.disconnect();clearPins();disposeFallback?.();};
  };
})();
