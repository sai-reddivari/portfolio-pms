const test = require('node:test');
const assert = require('node:assert/strict');
const ideasDemo = require('./ideas_demo.js');

// Model only the three DOM hooks used by the demo. A redraw replaces the buttons.
function mount() {
  let html, nodes;
  const root = {
    set innerHTML(markup) {
      html = markup;
      nodes = {};
      for (const [, key] of markup.matchAll(/ (data-idea-\w+)>/g)) {
        nodes['[' + key + ']'] = {focus() {}};
      }
    },
    querySelector(key) { return nodes[key]; },
    text() { return html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' '); },
    next(label) {
      assert.ok(html.includes('data-idea-next>' + label + '</button>'));
      nodes['[data-idea-next]'].onclick();
    },
    reset() { nodes['[data-idea-reset]'].onclick(); }
  };
  ideasDemo(root);
  return root;
}

test('interpretation, research, approval and fills occur in order', () => {
  const demo = mount();
  const start = demo.text();
  assert.match(start, /240 shares · \$30,000 \(30%\)/);
  assert.match(start, /20 shares · \$5,000 \(5%\)/);
  assert.doesNotMatch(start, /Sell 40|Simulate fills/);
  demo.next('Interpret idea');
  assert.match(demo.text(), /from 5% to 10% \(\$10,000\)/);
  assert.doesNotMatch(demo.text(), /Sell 40|Approve simulated/);
  const confirm = demo.querySelector('[data-idea-next]').onclick;
  demo.next('Confirm target');
  confirm(); // A duplicate click on the detached confirmation must not approve.
  assert.match(demo.text(), /Sell 40 XLK × \$125 = \$5,000 Buy 20 GLD × \$250 = \$5,000/);
  assert.match(demo.text(), /-\$800 -\$200 .*\$800 \$200/);
  assert.match(demo.text(), /Approval Pending/);
  assert.doesNotMatch(demo.text(), /Simulate fills|After fills/);
  demo.next('Approve simulated trades');
  assert.match(demo.text(), /Approval You \(simulation\)/);
  assert.match(demo.text(), /Execution No fills/);
  assert.doesNotMatch(demo.text(), /After fills/);
  demo.next('Simulate fills');
  assert.match(demo.text(), /Sold 40 XLK .*Bought 20 GLD/);
  assert.match(demo.text(), /240 shares · \$30,000 \(30%\) 200 shares · \$25,000 \(25%\)/);
  assert.match(demo.text(), /20 shares · \$5,000 \(5%\) 40 shares · \$10,000 \(10%\)/);
  assert.match(demo.text(), /(150 shares · \$60,000 \(60%\) ){2}Cash .*\$5,000 \(5%\) \$5,000 \(5%\) Total \$100,000 \$100,000/);
  assert.match(demo.text(), /Execution Local simulator at fixed prices/);
  assert.equal(demo.querySelector('[data-idea-next]'), undefined);
  demo.reset();
  assert.equal(demo.text(), start);
});

test('reset discards approval and every mounted preview stays independent', () => {
  const a = mount(), b = mount();
  const initial = b.text();
  for (const action of ['Interpret idea', 'Confirm target', 'Approve simulated trades']) {
    a.next(action);
    assert.equal(b.text(), initial);
  }
  const fill = a.querySelector('[data-idea-next]').onclick;
  a.reset();
  fill();
  assert.equal(a.text(), initial);
  assert.equal(b.text(), initial);
});
