// The order simulator and the chart share the same frozen stock and MES exposures.
function drawPayoff(el, choices, limits, move, onMove) {
  const root = el.querySelector('.payoff');
  const money = value => (value < 0 ? '−' : '') + '$' + Math.abs(value).toLocaleString('en-US',{maximumFractionDigits:0});
  const names = ['Stocks only','1 short MES','2 short MES'];
  const colors = ['#505f78','#2658b2','#007568'];
  const winners = choices.filter(row=>!row.failed.length);
  const match = winners.map(x=>['Stocks only','One short contract','Two short contracts'][x.n]);
  const bound = choices[0].rally * 1.22;
  const chart = root.querySelector('.pay-figure');
  const mobile = chart.clientWidth < 470;
  const w=mobile?330:640, h=mobile?244:263;
  const x = pct => 56+(pct+5)*(w-76)/10;
  const y = value => 12+(1-value/bound)*(h-46)/2;
  const line = (x1,y1,x2,y2,stroke,width=1,dash='') =>
    `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" stroke-width="${width}" stroke-dasharray="${dash}"/>`;
  const text = (xx,yy,t,anchor='end')=>`<text x="${xx}" y="${yy}" text-anchor="${anchor}" font-size="12" fill="#425977">${t}</text>`;
  const svg = `<svg role="img" aria-label="Modeled stock and futures profit or loss across market moves from minus five to plus five percent. The table below gives both endpoint values." viewBox="0 0 ${w} ${h}">
    ${[-1,-.5,0,.5,1].map(f=>{
      const v=choices[0].rally*f;
      return line(x(-5),y(v),x(5),y(v),f?'#e0e6f1':'#aebcd0')+text(49,y(v)+4,money(v));
    }).join('')}
    ${[-5,-2.5,0,2.5,5].map(p=>text(x(p),h-10,(p>0?'+':'')+p+'%','middle')).join('')}
    ${choices.map(c=>line(x(-5),y(c.down),x(5),y(c.rally),colors[c.n],c.failed.length?2.4:4,['5 4','','10 3'][c.n])).join('')}
    ${[[-5,-limits.loss],[5,limits.gain]].map(([p,v])=>{
      if(Math.abs(v)>bound)return '';
      const left=p<0?x(p):x(p)-43;
      return line(left,y(v),left+43,y(v),'#ae5018',3)+`<circle cx="${x(p)}" cy="${y(v)}" r="5" fill="white" stroke="#ae5018" stroke-width="2"/>`;
    }).join('')}
    <g data-cursor></g></svg>`;
  chart.innerHTML=svg;
  const input=root.querySelector('#pay-move');
  input.value=move;
  root.querySelector('.pay-decision').textContent=match.length === 0 ? 'No size meets all three limits.' : match.length === 1 ? match[0]+(winners[0].n===1?' meets':' meet')+' all three limits.' : 'Sizes meeting all three limits · '+match.join(' or ').toLowerCase();
  root.querySelector('.pay-conditions').textContent='At −5%, lose at most '+money(limits.loss)+'. At +5%, gain at least '+money(limits.gain)+' and keep '+money(limits.reserve)+' available in the futures account. Orange marks show the two return limits when in range.';
  function paint(){
    const p=Number(input.value);
    onMove(p);
    const label=(p>0?'+':'')+p+'%';
    root.querySelector('output').textContent=label;
    input.setAttribute('aria-valuetext',label);
    const pnl=c=>c.exposure*p/100;
    root.querySelector('[data-cursor]').innerHTML=line(x(p),12,x(p),h-34,'#788ba7',1,'3 3')+
        choices.map(c=>`<circle cx="${x(p)}" cy="${y(pnl(c))}" r="4.5" fill="${colors[c.n]}" stroke="white" stroke-width="1.4"/>`).join('');
    root.querySelector('.pay-sizes').innerHTML=choices.map(c=>{
      const left=c.headroom+c.n*30000*(5-p)/100;
      return `<div class="pay-row" style="--color:${colors[c.n]}">
        <div><b>${names[c.n]}</b><strong>${money(pnl(c))}</strong></div>
        <span>Futures cash left <b>${money(left)}</b></span>
        <small class="${c.failed.length?'miss':'fit'}">${c.failed.length?'Misses '+c.failed.join(' and ').toLowerCase()+' limit':'Meets all limits'}</small></div>`;
    }).join('');
  }
  input.oninput=paint;
  paint();
}
