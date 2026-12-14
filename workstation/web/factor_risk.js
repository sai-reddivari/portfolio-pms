(() => {
  const controls = document.getElementById('factor-controls');
  const dates = JSON.parse(controls.dataset.dates);
  const preferred = JSON.parse(controls.dataset.preferred);
  const series = document.getElementById('factor-series');
  const day = document.getElementById('factor-day');
  const result = document.getElementById('factor-result');
  const dollars = new Intl.NumberFormat('en-US', {style:'currency',currency:'USD',maximumFractionDigits:0});
  function wireShock() {
    const shock = result.querySelector('[data-shock]');
    if (!shock) return;
    const {fund, active, nav} = JSON.parse(shock.dataset.shock);
    const factor = shock.querySelector('.shock-factor'), move = shock.querySelector('.shock-size');
    const out = shock.querySelector('output');
    function update() {
      if (!move.validity.valid || !Number.isFinite(move.valueAsNumber)) {
        out.textContent = 'Enter a factor move from −100% to 100%.';
        return;
      }
      const scale = nav * move.valueAsNumber / 100;
      out.textContent = 'Estimated fund impact ' + dollars.format(fund[factor.value] * scale) +
                        ' · Relative to benchmark ' + dollars.format(active[factor.value] * scale);
    }
    factor.addEventListener('change', update); move.addEventListener('input', update); update();
  }
  function show() {
    const template = document.getElementById('factor-' + series.value + '-' + day.value);
    result.replaceChildren(template.content.cloneNode(true)); wireShock();
  }
  function populate(requestedDay) {
    const values = dates[series.value];
    day.replaceChildren(...values.map(v => new Option(v, v)));
    day.value = values.includes(requestedDay) ? requestedDay : preferred[series.value];
    show();
  }
  function openLinkedView() {
    const link = new URLSearchParams(location.hash.slice(1));
    if (Object.hasOwn(dates, link.get('model'))) series.value = link.get('model');
    populate(link.get('day'));
  }
  series.addEventListener('change', () => populate());
  day.addEventListener('change', show);
  window.addEventListener('hashchange', openLinkedView);
  openLinkedView();
})();
