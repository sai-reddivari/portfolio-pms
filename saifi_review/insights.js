(()=>{
  const id = key=>document.getElementById('ti-'+key);
  const all = selector=>Array.from(document.querySelectorAll(selector));
  const dollars = n=>(n<0?'−':n>0?'+':'')+'$'+Math.abs(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  const bind=(key,event,fn)=>{
    id(key).addEventListener(event,fn);
    fn();
  };
  function compareSize(){
    const qty=Number(id('size').value);
    const cents=qty*30+Math.ceil(qty*147/100);
    id('units').textContent=qty.toLocaleString('en-US');
    id('cost').textContent=dollars(cents/100).replace('+','');
    id('pays').textContent=dollars((-3192179+qty*100-cents)/100);
    id('misses').textContent=dollars((-3192179-cents)/100);
  }
  bind('depth','change',()=>{
    all('[data-depth]').forEach(row=>{
      row.hidden=row.dataset.depth!==id('depth').value;
      if(!row.hidden) id('size').value=id('size').max=row.dataset.max;
    });
    compareSize();
  });
  bind('size','input',compareSize);
  bind('review','change',()=>all('[data-review]').forEach(x=>x.hidden=x.dataset.review!==id('review').value));
  bind('declined','change',()=>all('[data-alternative]').forEach(x=>x.hidden=x.dataset.alternative!==id('declined').value));
  bind('costs','input',()=>{
    const pct=Number(id('costs').value);
    id('percent').textContent=pct+'%';
    const show=(key,n)=>id(key).textContent=(n?'−':'')+'¥'+n.toLocaleString('en-US');
    show('fees',1760*pct/100);show('spread',3520*pct/100);show('net',6687+5280*pct/100);
  });
  bind('group','change',()=>all('[data-ti-by]').forEach(x=>x.hidden=x.dataset.tiBy!==id('group').value));
  const days=all('.ti [data-close]');
  bind('day','input',()=>{
    const point=days[id('day').value].dataset;
    const date=new Date(point.close+'T00:00:00Z').toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
    id('date').textContent=date;
    id('day').setAttribute('aria-valuetext',date);
    for(const key of ['fund','index','gap']) id(key).textContent=point[key].replace('-','−');
  });
  bind('settled','change',()=>{
    const box=id('settled');
    id('scope').textContent=box.checked?'Full book':'Open positions';
    id('event-total').textContent=dollars(Number(box.checked?box.dataset.total:box.dataset.open));
  });
  const sum=()=>id('sleeve-total').textContent=dollars(all('.ti [data-sleeve]:checked').reduce((total,x)=>total+Number(x.dataset.sleeve),0));
  all('.ti [data-sleeve]').forEach(x=>x.addEventListener('change',sum));
  sum();
  const links=all('.nav-insights a');
  function route(){
    const anchor=location.hash.slice(1);
    if(anchor==='main') return;
    const target=['ti-budgets','ti-contributors','ti-overlays','ti-equity-test'].includes(anchor)?document.getElementById(anchor):null;
    const current=links.find(x=>x.hash===(anchor==='ti-budgets'?'#research':target?'#multi-strategy':location.hash))||links[0];
    const book=current.hash.slice(1);
    links.forEach(x=>x===current?x.setAttribute('aria-current','page'):x.removeAttribute('aria-current'));
    document.title=(book?current.textContent+' · ':'')+'Trading Insights · SaiFi Investment Lab';
    document.querySelector('.ti-overview').hidden=!!book;
    id('back').hidden=!book;
    all('[data-view]').forEach(x=>x.hidden=x.dataset.view!==book);
    id('holdings').hidden=!book||book==='usdjpy'||book==='research';
    all('[data-ti-book]').forEach(x=>x.hidden=x.dataset.tiBook!==book);
    id('group').parentElement.hidden=book==='saix';
    if(anchor==='ti-equity-test'){
      id('declined').value=Array.from(id('declined').options).find(x=>x.textContent.includes('KXINXU-')).value;
      id('declined').dispatchEvent(new Event('change'));
    }
    document.querySelector('aside .menu')?.setAttribute('aria-expanded','false');
    if(target) target.scrollIntoView();
    else if(anchor!=='main') window.scrollTo(0,0);
  }
  window.addEventListener('hashchange',route);
  links.forEach(x=>x.addEventListener('click',()=>{if(x.hash===location.hash)route()}));
  route();
})();
