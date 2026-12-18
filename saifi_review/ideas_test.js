const test = require('node:test');
const assert = require('node:assert/strict');
const {ideaCases} = require('./ideas.js');

test('Volatility instruments reward different moves, even with identical end prices', () => {
  const {scenarios,selected} = ideaCases('volatility');
  assert.equal(selected,1);
  const [rise,drop,roundTrip,flat] = scenarios;
  assert.equal(rise.values[selected],500);
  assert.equal(drop.values[selected],500);
  assert.deepEqual(roundTrip.values,[0,-500,100,-200,608]);
  assert.deepEqual(flat.values,[0,-500,-400,-200,-400]);
  assert.equal(drop.values[3],800);
  for (const {path,values} of scenarios) {
    assert.equal(path.length,21);
    assert.equal(path[0],100);
    const end = Math.round(path.at(-1));
    assert.equal(values[1],Math.max(end-100,100-end)*100-500);
    const sq=path.slice(1).reduce((sum,p,i)=>sum+(100*Math.log(p/path[i]))**2,0);
    assert.equal(values[4],Math.round(252*sq/20-400));
  }
});

test('CPI hedge offsets 1600 when triggered, loses 400 on miss or exact threshold', () => {
  const {scenarios, selected} = ideaCases('inflation');
  assert.equal(selected,3);
  assert.deepEqual(scenarios.map(row=>row.values),[
    [-4000,-2000,-2400,-2400],
    [-4000,-2000,-2400,-4400],
    [4000,2000,3200,5600],
    [-2400,-2000,-2400,-2800]
  ]);
});
