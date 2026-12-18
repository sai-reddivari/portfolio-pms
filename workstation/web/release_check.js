// Run against the decompressed release only. No connections to production or the PMS.
const {chromium}=require('playwright'), assert=require('assert').strict,fs=require('fs');
const {pathToFileURL}=require('url'), path=require('path'), site=path.join(process.argv[2],'site');
(async()=>{
  const b=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']});
  try{
    const p=await b.newPage({viewport:{width:1370,height:900},offline:true});
    p.setDefaultTimeout(4000);
    const errors=[];
    p.on('pageerror',e=>errors.push(p.url()+' '+e.message));
    p.on('request',r=>{if(r.url().startsWith('http'))errors.push('Outbound request from '+p.url())});
    const open=async file=>p.goto(pathToFileURL(path.join(site,file+'.html')).href);
    const one=sel=>p.locator(sel).first(), count=sel=>p.locator(sel).count();
    const all=fs.readdirSync(site).filter(f=>f.endsWith('.html'));
    for(const file of all)await open(file.slice(0,-5));
    await open('chicago');
    for(const val of ['18','19','20','170','171','172','399']){
      await one('#ch-cycle').selectOption(val);
      const cost=+val<19?'0¢':+val<171?'3¢':'$2.36';
      assert((await one('#ch-total').innerText()).includes('Total cost '+cost));
      assert((await one('#ch-checks').textContent()).startsWith('Cycle '+val+' '));
    }
    await one('[data-cycle="171"]').click();
    assert((await one('#ch-cards').textContent()).includes('Bought 10 YES'));
    await one('[data-cycle="170"]').click();
    assert((await one('#ch-cards').textContent()).includes('Skipped'));
    for(const file of ['chicago','operations','positions','trades','institutional','usdjpy','securities','corporate-actions','prices','pricing-rules']){
      await p.setViewportSize({width:390,height:840});await open(file);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),file+' overflows mobile width');
    }
    await p.setViewportSize({width:1340,height:900});
    await open('operations');
    if(await count('#screen details'))await one('#screen details summary').click();
    if(await count('#overlay a')){await one('#overlay a').click();assert.equal(await count('table.grid tbody tr:visible'),1)}
    await open('positions');
    await one('.groupby').selectOption('strategy');
    await one('select[name=strategy]').selectOption({index:1});
    assert(await count('table.grid tbody tr:visible'));
    await one('tr:visible td[data-key=symbol] a').click();
    assert(await count('table.grid tbody tr:visible'));
    await open('institutional');
    const days=await count('#close-date option');
    assert(days>=2);
    await one('#close-date').selectOption({index:1});
    assert.equal(await one('[data-close]:visible').getAttribute('data-close'),await one('#close-date').inputValue());
    await open('usdjpy');
    const trips=await count('main .saved-card tbody tr');
    assert(trips>0);
    await one('main .saved-card tbody a').click();
    assert.equal(await count('table.grid tbody tr:visible'),1);
    await open('securities');
    await one('.saved-tools input').fill('TLT');
    await one('main tr:visible td:last-child a[href^="prices"]').click();
    assert.equal(await one('.saved-card select').inputValue(),'TLT');
    await open('corporate-actions');
    await one('.saved-tools input').fill('zzz-unmatched');
    assert.equal(await count('main .scroll > table > tbody > tr:visible'),0);
    await one('.saved-tools button').click();
    assert(await count('main .scroll > table > tbody > tr:visible'));
    assert.deepEqual(errors,[]);
    console.log('Browser checks passed', {pages:all.length,days,trips});
  }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
