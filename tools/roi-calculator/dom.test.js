/*
 * dom.test.js — run with:  npm install && node dom.test.js
 *
 * Drives the REAL page. It loads index.html into jsdom, executes calc.js + ui.js exactly
 * as the browser would, drives the input elements through DOM events, and reads figures
 * back out of the rendered DOM. This is the D-023-faithful surface: the vocabulary sweep
 * runs over document.body.textContent — everything a merchant can actually see, static
 * template copy and dynamic output alike.
 *
 * jsdom is a TEST-ONLY dependency. The page ships with none; it opens by double-clicking.
 */
var fs = require('fs');
var path = require('path');
var JSDOM;
try {
  JSDOM = require('jsdom').JSDOM;
} catch (e) {
  console.error('\n  dom.test.js needs jsdom. Run:  npm install  (in tools/roi-calculator)\n');
  process.exit(2);
}

var failures = 0, checks = 0;
function ok(cond, msg) {
  checks++;
  if (cond) { console.log('  PASS  ' + msg); }
  else { console.log('  FAIL  ' + msg); failures++; }
}

var dir = __dirname;
var html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
var calcSrc = fs.readFileSync(path.join(dir, 'calc.js'), 'utf8');
var uiSrc = fs.readFileSync(path.join(dir, 'ui.js'), 'utf8');

function boot(search) {
  var dom = new JSDOM(html, {
    url: 'https://example.test/roi/' + (search || ''),
    runScripts: 'outside-only',
    pretendToBeVisual: true
  });
  var win = dom.window;
  // Execute the page's scripts in the window, in order, as the browser would.
  win.eval(calcSrc);
  win.eval(uiSrc);
  return dom;
}

function setInput(win, id, value) {
  var elx = win.document.getElementById(id);
  elx.value = String(value);
  elx.dispatchEvent(new win.Event('input', { bubbles: true }));
}
function txt(win, id) { return win.document.getElementById(id).textContent; }
function has(hay, needle) { return hay.indexOf(needle) >= 0; }

// ---------------------------------------------------------------------------
console.log('\n(A) WORKED CASE IS DRIVEN THROUGH THE RENDERED DOM');
(function () {
  var dom = boot();
  var win = dom.window;

  // The page opens on the worked case, defaulting to the CAPACITY framing.
  ok(has(txt(win, 'hl-big'), '30,800'), 'capacity headline renders "30,800" in the DOM on load');
  ok(has(win.document.getElementById('tab-capacity').className, 'active'), 'the capacity tab is active on load');

  // Toggle to cost avoidance and read the worked-case figures straight off the DOM.
  win.document.getElementById('tab-cost').dispatchEvent(new win.Event('click', { bubbles: true }));
  ok(has(txt(win, 'hl-big'), '$272,676'), 'cost-avoidance headline renders "$272,676" in the DOM');
  ok(has(txt(win, 'hl-secondary'), '$22,723'), 'cost-avoidance secondary renders "$22,723" in the DOM');
  var bd = txt(win, 'bd-body');
  ok(has(bd, '$38,700'), 'breakdown shows PDP wages $38,700');
  ok(has(bd, '$12,900'), 'breakdown shows wages-after $12,900');
  ok(has(bd, '$3,000'), 'breakdown shows subscription $3,000');
  ok(has(bd, '$77'), 'breakdown shows the meter line at $77');
  ok(has(bd, '$15,977'), 'breakdown shows total $15,977');
  dom.window.close();
})();

// ---------------------------------------------------------------------------
console.log('\n(B) BOTH FRAMINGS DRIVEN WITH DISTINCT INPUTS');
(function () {
  var dom = boot();
  var win = dom.window;
  // Drive the multiplier down; both the capacity headline and (after toggle) the
  // cost-avoidance headline must change from their worked-case values.
  setInput(win, 'in-mult', 2);
  ok(has(txt(win, 'mult-val'), '2×'), 'the multiplier control reflects the dragged value (2×)');
  ok(!has(txt(win, 'hl-big'), '30,800'), 'capacity headline changed from 30,800 when the multiplier moved');
  ok(has(txt(win, 'hl-big'), '15,400'), 'capacity headline = 15,400 × (2 − 1) = 15,400 at 2×');

  // Change published volume — a distinct input — and watch capacity move again.
  setInput(win, 'in-pdps', 30000);
  ok(has(txt(win, 'hl-big'), '30,000'), 'capacity headline = 30,000 × (2 − 1) at 30,000 PDPs, 2×');

  win.document.getElementById('tab-cost').dispatchEvent(new win.Event('click', { bubbles: true }));
  ok(!has(txt(win, 'hl-big'), '$272,676'), 'cost-avoidance headline changed from the worked case under new inputs');
  dom.window.close();
})();

// ---------------------------------------------------------------------------
console.log('\n(C) PLACEHOLDER PRICING IS VISIBLE AS PLACEHOLDER IN THE DOM');
(function () {
  var dom = boot();
  var win = dom.window;
  var body = win.document.body.textContent.toLowerCase();
  ok(has(body, 'placeholder'), 'the word "placeholder" is rendered in the DOM');
  ok(has(win.document.getElementById('note-pricing').textContent.toLowerCase(), 'not final'), 'pricing note says "not final"');
  // and it is configurable — editing the tier price changes the breakdown:
  win.document.getElementById('tab-cost').dispatchEvent(new win.Event('click', { bubbles: true }));
  setInput(win, 'in-tier', 100);
  ok(has(txt(win, 'bd-body'), '$2,000'), 'editing the tier price to $100 re-renders subscription as $2,000');
  dom.window.close();
})();

// ---------------------------------------------------------------------------
console.log('\n(D) ASSUMPTIONS ARE STATED IN THE DOM');
(function () {
  var dom = boot();
  var body = dom.window.document.body.textContent;
  ok(has(body, '4.3 weeks'), 'DOM states 4.3 weeks per month');
  ok(has(body.toLowerCase(), 'fully-loaded'), 'DOM states the hourly cost is fully-loaded');
  ok(has(body.toLowerCase(), 'observed median'), 'DOM states the multiplier becomes an observed median');
  dom.window.close();
})();

// ---------------------------------------------------------------------------
console.log('\n(E) SHAREABLE URL STATE HYDRATES THE DOM');
(function () {
  var dom = boot('?people=5&hoursPerWeek=40&hourlyCost=50&stores=3&pdpsPublished=2000&multiplier=4&tierPrice=120&meterRate=0.006&framing=cost');
  var win = dom.window;
  ok(win.document.getElementById('in-people').value === '5', 'people input hydrated from the URL');
  ok(win.document.getElementById('in-mult').value === '4', 'multiplier input hydrated from the URL');
  ok(has(win.document.getElementById('tab-cost').className, 'active'), 'framing=cost hydrated from the URL');
  // 5 × 40 × 4.3 × 50 = $43,000 wages; ÷4 = $10,750; sub 3×120=360; meter 2000×0.006=12
  ok(has(txt(win, 'bd-body'), '$43,000'), 'DOM computes wages $43,000 from the URL inputs');
  dom.window.close();
})();

// ---------------------------------------------------------------------------
console.log('\n(F) VOCABULARY SWEEP OVER THE RENDERED DOM (D-023) — static + dynamic');
(function () {
  // Sweep the whole visible surface across several configurations, both framings.
  var configs = ['', '?framing=cost', '?multiplier=1.5&framing=cost', '?multiplier=6&stores=40&people=30&framing=capacity'];
  var forbidden = [
    'gross margin', 'net revenue', 'profit margin', 'operating margin', 'churn',
    'deferred revenue', 'rebate', 'breakage', 'prebuy', 'downgrade', 'burn rate',
    'runway', 'loading factor', 'our cost', 'our margin', 'payroll', 'headcount',
    'lay off', 'redundant', 'conversion rate', 'conversion lift', 'revenue lift',
    'sales lift', 'increase your revenue', 'increase sales', 'boost conversion'
  ];
  var acronyms = [['ebitda', /\bebitda\b/], ['mrr', /\bmrr\b/], ['arr', /\barr\b/],
    ['cac', /\bcac\b/], ['ltv', /\bltv\b/], ['cogs', /\bcogs\b/], ['opex', /\bopex\b/]];

  configs.forEach(function (cfg) {
    var dom = boot(cfg);
    var win = dom.window;
    // include both framing renders in the swept text
    var body1 = win.document.body.textContent;
    win.document.getElementById('tab-cost').dispatchEvent(new win.Event('click', { bubbles: true }));
    var body2 = win.document.body.textContent;
    win.document.getElementById('tab-capacity').dispatchEvent(new win.Event('click', { bubbles: true }));
    var body3 = win.document.body.textContent;
    var hay = (body1 + ' ' + body2 + ' ' + body3).toLowerCase();
    forbidden.forEach(function (term) {
      ok(hay.indexOf(term) < 0, 'DOM [' + (cfg || 'default') + '] never renders "' + term + '"');
    });
    acronyms.forEach(function (p) {
      ok(!p[1].test(hay), 'DOM [' + (cfg || 'default') + '] never renders "' + p[0] + '"');
    });
    dom.window.close();
  });
})();

// ---------------------------------------------------------------------------
console.log('\n' + (failures === 0 ? 'ALL PASS' : failures + ' FAILURE(S)') +
  ' — ' + (checks - failures) + '/' + checks + ' checks passed\n');
process.exit(failures === 0 ? 0 : 1);
