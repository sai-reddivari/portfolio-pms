// Usage: node hedges_test.js <generated site directory>
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const {resolve}=require('node:path');
(async()=>{
  const b=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']});
  try {
    const p=await b.newPage({offline:true});
    p.setDefaultTimeout(3000);
    const errs=[];
    p.on('pageerror',e=>errs.push(e.message));
    const one=s=>p.locator(s);
    const test=(s,r)=>one(s).innerText().then(text=>assert.match(text,r));
    const go=async file=>{
      await p.goto(pathToFileURL(resolve(process.argv[2],file+'.html')).href);
      for(const width of [390,1280]){
        await p.setViewportSize({width,height:850});
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),file+' exceeds viewport '+width);
      }
    };
    await go('retail');
    assert.equal(await one('.related-selection').inputValue(),'nd-field');
    assert.equal(await one('.related-qty').inputValue(),'63');
    await test('#protection-result',/43\.17.*22\.98/s);
    await test('.related-states',/31\.74.*94\.74.*243\.26/s);
    await one('#protection-preview').click();
    assert.equal(await one('.related-qty').inputValue(),'73');
    await test('#protection-limit',/Over budget/);
    await one('#protection-ten').click();
    await test('.related-cost',/3\.15/);
    await test('.related-states',/6\.85/);
    await one('#protection-budget').fill('22.98');
    assert.equal(await one('.related-qty').inputValue(),'73');
    await test('#protection-result',/Target met/);
    await one('#protection-budget').fill('0');
    assert.equal(await one('.related-qty').inputValue(),'0');
    await one('#protection-goal').fill('100000');
    await test('#protection-result',/out of reach/);
    await one('#protection-goal').fill('-1');
    assert.equal(await one('.related-qty').inputValue(),'');
    await one('#protection-reset').click();
    for(const id of ['wake-opponent','departure','wake-field','nd-opponent']){
      await one('.related-selection').selectOption(id);
      assert(await one('#protection').isHidden());
      assert(await one('.related-states tr').count()>0);
    }
    await go('hedge-research');
    await test('.combined',/45,964\.68/);
    await one('#fed-result').selectOption('misses');
    await test('.combined',/95,964\.68/);
    await one('#booked-preset').click();
    for(const [fed,gdp,loss] of [['pays','misses','92,920.84'],['misses','misses','93,920.84'],['misses','pays','93,420.84'],['pays','pays','92,420.84']]){
      await one('#fed-result').selectOption(fed);
      await one('#gdp-result').selectOption(gdp);
      assert.equal(await one('.combined').innerText(),'−$'+loss);
    }
    await one('#stress-date').selectOption({index:1});
    await one('#bare-preset').click();
    await test('.combined',/85,699\.29/);
    await one('#fed-units').fill('1.5');
    await test('#stress-result',/whole number/);
    assert.deepEqual(errs,[]);
    console.log('Hedge sizing, quote limits, paper outcomes and stress calculations passed');
  }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
