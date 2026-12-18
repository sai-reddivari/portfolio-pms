const test = require('node:test');
const assert = require('node:assert/strict');
const compare = require('./friday.js');
const limits = {
  loss: 3500,
  gain: 2500,
  reserve: 500
};

test('a stock sale changes the qualifying size, while both sizes clear cash', () => {
  assert.deepEqual(compare(120000, limits).filter(x => !x.failed.length).map(x => x.n), [2]);
  const [none, one, two] = compare(90000, limits);
  assert.deepEqual(none.failed, ['Downside']);
  assert.deepEqual(one.failed, []);
  assert.deepEqual(two.failed, ['Upside']);
  assert.deepEqual([one.rally, two.rally, one.headroom, two.headroom], [3000, 1500, 5500, 1000]);
});

test('no feasible size is a valid outcome and boundary values are inclusive', () => {
  assert.ok(compare(90000, {
    ...limits,
    gain: 4000
  }).every(x => x.failed.length));
  assert.deepEqual(compare(90000, {
    loss: 3000,
    gain: 3000,
    reserve: 5500
  })[1].failed, []);
});
