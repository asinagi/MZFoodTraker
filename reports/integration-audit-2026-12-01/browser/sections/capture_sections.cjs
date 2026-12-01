const {chromium}=require('playwright');const out=process.argv[2], base=process.argv[3], tag=process.argv[4];
(async()=>{const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
for (const [w,h] of [[390,844],[1280,800]]) {
 const p=await (await b.newContext({viewport:{width:w,height:h}})).newPage();
 await p.goto(base+'/#/home'); await p.locator('#phone-home .menu-grid .live-card').first().waitFor({timeout:30000});
 const id=await p.locator('#phone-home .menu-grid .live-card').first().getAttribute('data-open-detail');
 await p.goto(base+'/#/menus/'+id); await p.locator('#live-observations .live-source-card').first().waitFor({timeout:30000});
 await p.locator('#live-supply > *:not(.loading-caption)').first().waitFor({timeout:30000});
 for (const sec of ['interest','products','checks']) { await p.evaluate(s=>{const sc=document.getElementById('detail-scroll'),el=document.getElementById(s);sc.scrollTop=el.offsetTop-sc.offsetTop-54;},sec); await p.waitForTimeout(300); await p.screenshot({path:out+'/'+tag+'-'+w+'-detail-'+sec+'.png'}); }
 await p.locator('#live-period').selectOption('30d'); await p.waitForTimeout(2500); await p.evaluate(()=>{const sc=document.getElementById('detail-scroll'),el=document.getElementById('interest');sc.scrollTop=el.offsetTop-sc.offsetTop-54;}); await p.screenshot({path:out+'/'+tag+'-'+w+'-detail-30d.png'});
 await p.goto(base+'/#/home'); await p.waitForTimeout(1500); await p.evaluate(()=>{const s=document.querySelector('#phone-home .app-content')||document.scrollingElement; s.scrollTop=900;}); await p.screenshot({path:out+'/'+tag+'-'+w+'-home-lower.png'});
 await p.goto(base+'/#/product-evidence'); await p.waitForTimeout(800); await p.screenshot({path:out+'/'+tag+'-'+w+'-product-evidence.png'});
}
await b.close();})().catch(e=>{console.error(e);process.exit(1)});
