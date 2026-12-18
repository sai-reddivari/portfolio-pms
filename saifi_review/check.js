// Local release integration checks. Browser is offline, including for every linked case.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url'), {chromium}=require('playwright');
const out=path.resolve(__dirname,'../output/saifi-review');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']});
 try{
 const local=process.argv.includes('--http'), base='http://127.0.0.1:8918/';
 const p=await b.newPage({viewport:{width:1440,height:990},offline:!local});
 if(local)await p.route('**/*',r=>r.request().url().startsWith(base)?r.continue():r.abort());
 p.setDefaultTimeout(3000);
 const errors=[];
 p.on('pageerror',e=>{errors.push([p.url(),e.message]);console.error(errors.at(-1))});
 p.on('request',r=>{if(!r.url().startsWith(base)&&!r.url().startsWith('file:')&&!r.url().startsWith('data:'))errors.push(r.url())});
 const url=f=>local?base+f:pathToFileURL(path.join(out,'site',f.split(/[?#]/)[0])).href+f.slice(f.split(/[?#]/)[0].length);
 const go=async s=>{await p.goto(url(s)); await p.waitForLoadState()};
 const shot=async n=>p.screenshot({path:path.join(out,n+'.png')});
 async function checkWidth(label){
  const overflow=await p.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
  if(overflow>1)errors.push(label+' '+overflow+'px overflow');
 }
 const text=s=>p.locator(s).first().innerText(), click=s=>p.locator(s).first().click();
 const step=s=>click('[data-step="'+s+'"]');
 for(const width of [1440,390]){
  const mobile=width<500, suffix=mobile?'-m':'';
  await p.setViewportSize({width,height:mobile?844:990});
  if(local) for(const f of fs.readdirSync(path.join(out,'site')).filter(n=>n.endsWith('.html'))){
    await go(f);await checkWidth(f+suffix);
    if(await p.locator('.nav-book').count()){
      const nav=p.locator('aside nav');
      if(mobile) await click('aside .menu');
      assert.deepEqual(await nav.locator('section > h2').allTextContents(),
        ['Trading Desk','Trading Insights','Portfolio Dashboards','Portfolio Operations','Reference Data'],f);
      assert.equal(await nav.locator('.nav-portfolios .nav-family').count(),4,f);
      assert.equal(await nav.locator('.nav-portfolios .subnav').count(),10,f);
      assert.equal(await nav.locator('.nav-book > a').first().innerText(),'Paper Operations',f);
      await checkWidth(f+' open menu');
      if(mobile) await click('aside .menu');
      assert.equal(await p.locator('.nav-insights>a[href^="insights.html#"]').count(),5,f);
      assert.equal(await p.locator('.nav-book a[href="insights.html"]').count(),0,f);
    }
  }
  await go('index.html');await shot('home'+suffix);
  const links=await p.locator('#explore a').evaluateAll(as=>as.map(a=>a.getAttribute('href')));
  assert.equal(links.length,9);
  for(const link of links){
   await go(link);
   await checkWidth(link+suffix);
   if(link.includes('#related-contracts'))await shot('nd'+suffix);
   if(link.includes('#size-hedge'))await shot('fed'+suffix);
  }
  await go('investment-team.html#mandates'); await checkWidth('mandates');await shot('mandates'+suffix);
  await go('insights.html#research');
  assert.match(await text('[data-review]:visible'),/0.62%/);
  assert.equal(await p.locator('#ti-holdings:visible').count(),0);
  await shot('research'+suffix);
  for(let j=0;j<7;j++){
    await p.selectOption('#ti-review',String(j));
    assert.equal(await p.locator('[data-review]:visible tbody tr').count(),3);
    await checkWidth('research'+j);
  }
  await go('insights.html#ti-budgets');
  assert.equal(await text('#ti-cost'),'$78.37');
  await p.selectOption('#ti-depth','50000');
  assert.equal(await text('#ti-units'),'15,888');
  await p.locator('#ti-size').press('Home');
  assert.equal(await text('#ti-pays'),await text('#ti-misses'));
  await checkWidth('sizing');
  await go('insights.html');await shot('insights'+suffix);
  assert.equal(await p.locator('.ti-overview .ti-grid a').count(),4);
  for(const key of ['usdjpy','events','saix','multi-strategy']){
    if(mobile) await click('aside .menu');
    await click('.nav-insights a[href="insights.html#'+key+'"]');
    await p.locator('article[data-view="'+key+'"]:visible').waitFor();
    await checkWidth('insights '+key);
    assert.equal(await p.locator('.ti h1:visible').count(),1);
    assert.equal(await p.locator('.nav-insights [aria-current=page]').getAttribute('href'),'insights.html#'+key);
    await shot(key+suffix);
    if(key==='usdjpy'){
      assert.match(await text('#ti-net'),/11,967/);
      await p.locator('#ti-costs').press('Home');assert.match(await text('#ti-net'),/6,687/);
      continue;
    }
    if(key==='events'){
      assert.equal(await text('#ti-event-total'),'+$6.87');
      await click('#ti-settled');assert.equal(await text('#ti-event-total'),'+$4.71');
    }
    if(key==='saix'){
      await p.locator('#ti-day').press('Home');assert.match(await text('#ti-gap'),/0.00 pp/);
      await p.locator('#ti-day').press('End');assert.match(await text('#ti-gap'),/−0.14 pp/);
      continue;
    }
    for(const group of ['strategy','source']){
      await p.selectOption('#ti-group',group);
      assert.equal(await p.locator('[data-ti-book]:visible [data-ti-by]:visible').count(),1);
      await checkWidth('insights grouping');
    }
  }
  assert.match(await text('[data-ti-book]:visible'),/Core portfolio/);
  assert.doesNotMatch(await text('.ti'),/Unattributed/);
  assert.equal(await text('#ti-sleeve-total'),'−$378,086.58');
  await click('[data-sleeve="54546.86"]');
  assert.equal(await text('#ti-sleeve-total'),'−$432,633.44');
  await p.locator('.ti-history').evaluate(el=>el.scrollIntoView());
  await shot('timeline'+suffix);
  await click('a[href="#ti-equity-test"]');
  await p.locator('[data-alternative]:visible').filter({hasText:'8 US stocks'}).waitFor();
  await go('insights.html#ti-contributors');
  await shot('roles'+suffix);
  for(let i=0;i<7;i++){
    await p.selectOption('#ti-declined',{index:i});
    assert.equal(await p.locator('[data-alternative]:visible').count(),1);
    assert.match(await text('[data-alternative]:visible'),/A miss adds/);
  }
  await click('a[href="trades.html#booking_id=3201"]:visible');await p.waitForURL(/trades.html#booking_id=3201/);
  assert.equal(await p.locator('table.grid tbody tr:visible').count(),1);
  for(const k of ['volatility','gold','inflation']){
   await go('desk.html?idea='+k+'#ideas');
   assert.equal(await p.getAttribute('[data-case][aria-pressed=true]','data-case'),k);
   for(let i=0;i<4;i++){
    await click('[data-idea-next]');
    if(i===1){
     await p.locator('[data-idea-heading]').scrollIntoViewIfNeeded();
     await shot(k+suffix);
     for(const btn of await p.locator('[data-choice]').all()){
       await btn.click();assert(!(await text('[data-results]')).includes('NaN'));
     }
    }
    await checkWidth(k+i+suffix);
   }
   assert.match(await text('#ideaDemo'),/After fills|Simulated purchase complete/);
   await click('[data-idea-reset]');
  }
  await go('desk.html#friday');
  const summary=()=>text('.pay-decision');
  assert.match(await summary(),/^Two short/);
  await p.locator('[name=gain]').fill('2500');
  await click('#limitsForm button');
  await step('start');await step('sell');assert.match(await summary(),/^One short/);
  await p.locator('.payoff').evaluate(el=>el.scrollIntoView({block:'start'}));
  await shot('chart'+suffix);await checkWidth('chart'+suffix);
  await p.locator('#pay-move').press('Home');
  assert.match(await text('.pay-sizes'),/−\$4,500/);
  assert.match(await text('.pay-sizes'),/\$7,000/);
  await step('cancel');await step('late');
  assert.match(await text('#friday'),/short 2/);
  await step('sync');await step('reset');await step('start');await step('sell');await step('cancel');await step('ack');
  assert.match(await text('#friday'),/short 1/);
  await p.locator('[name=gain]').fill('5000');await click('#limitsForm button');
  assert.match(await summary(),/^No size/);
  await click('[data-do="ideas"]');await click('[data-case="inflation"]');
  await click('[data-do="friday"]');await checkWidth('desk');
 }
 assert.deepEqual(errors,[]);
 console.log('Desktop + phone passed. 9 discovery links, attribution, 3 scripted ideas, hedge graph, no match and both cancel outcomes.');
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
