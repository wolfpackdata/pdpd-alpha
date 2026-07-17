/*
 * run-scenarios.js — run with:  node run-scenarios.js
 * Zero dependencies. Loads base.json + every scenario JSON, runs the engine
 * headless, and prints for each scenario:
 *   - the headline strip (PLAN §5)
 *   - key annual P&L lines for years 1 / 3 / 5
 *   - any red-flag findings (PLAN §3.8): negative gross margin, rebate liability
 *     exceeding cumulative revenue, effective per-PDP price below cost.
 *
 * This is how the pricing numbers get produced. Keep the output readable.
 */
var Engine = require('./engine.js');
var fs = require('fs');
var path = require('path');

var SCEN_DIR = path.join(__dirname, 'scenarios');
function loadJson(p) { return JSON.parse(fs.readFileSync(p, 'utf8')); }

var base = loadJson(path.join(SCEN_DIR, 'base.json'));

// Ordered so the output reads sensibly: realistic first, then adversarial.
var ORDER = [
  'base.json', 'conservative.json', 'aggressive.json',
  'content-team.json', 'million-sku-catalog.json',
  'whale-75-rebate.json', 'judge-escalates-always.json', 'free-tier-runaway.json',
  'all-prebuy.json', 't3-allotment-eats-everything.json', 'high-churn.json',
  'burst-then-collapse.json', 'all-of-it.json'
];
var present = fs.readdirSync(SCEN_DIR).filter(function (f) { return f.endsWith('.json'); });
// keep known order, then append any extras not in ORDER
var files = ORDER.filter(function (f) { return present.indexOf(f) >= 0; })
  .concat(present.filter(function (f) { return ORDER.indexOf(f) < 0; }));

// ---- formatting ----
function money(n) {
  if (n === null || n === undefined) return '     n/a';
  var neg = n < 0; n = Math.abs(n);
  var s = n >= 1000 ? Math.round(n).toLocaleString('en-US') : n.toFixed(2);
  return (neg ? '-$' : '$') + s;
}
function pct(n) { return (n === null || n === undefined) ? 'n/a' : (n * 100).toFixed(1) + '%'; }
function pad(s, w) { s = String(s); return s.length >= w ? s : s + ' '.repeat(w - s.length); }
function padL(s, w) { s = String(s); return s.length >= w ? s : ' '.repeat(w - s.length) + s; }

function annual(months, year) {
  var rows = months.filter(function (m) { return m.year === year; });
  function sum(k) { return rows.reduce(function (a, m) { return a + m[k]; }, 0); }
  var gp = sum('grossProfit'), nr = sum('netRevenue');
  return {
    netRevenue: nr,
    aiFree: sum('aiFree'), aiPaidEdits: sum('aiPaidEdits'),
    aiBulkBillable: sum('aiBulkBillable'), aiBulkSkipped: sum('aiBulkSkipped'),
    aiRebateRedeemed: sum('aiRebateRedeemed'),
    grossProfit: gp, grossMargin: nr !== 0 ? gp / nr : 0,
    ebitda: sum('ebitda'),
    endPaid: rows.length ? rows[rows.length - 1].paid : 0
  };
}

function redFlags(res) {
  var flags = [];
  var negMonths = [], priceMonths = [];
  var cumRev = 0, maxLiab = 0, liabAtMax = null;
  res.months.forEach(function (m) {
    cumRev += m.grossRevenue;
    if (m.grossMargin < 0 && m.netRevenue !== 0) negMonths.push(m.month);
    if (m.findings.indexOf('price_below_cost') >= 0) priceMonths.push(m.month);
    if (m.creditLiability > maxLiab) { maxLiab = m.creditLiability; }
  });
  if (negMonths.length) {
    flags.push('NEGATIVE GROSS MARGIN in ' + negMonths.length + ' month(s), first = m' + negMonths[0]);
  }
  if (priceMonths.length) {
    flags.push('EFFECTIVE PRICE/PDP BELOW COST in ' + priceMonths.length + ' month(s), first = m' + priceMonths[0]);
  }
  if (maxLiab > cumRev && maxLiab > 0) {
    flags.push('REBATE LIABILITY (' + money(maxLiab) + ') EXCEEDS CUMULATIVE REVENUE (' + money(cumRev) + ')');
  }
  return flags;
}

function printScenario(name, res) {
  var s = Engine.summarize(res);
  var bar = '='.repeat(78);
  console.log('\n' + bar);
  console.log(name.replace('.json', '').toUpperCase());
  console.log(bar);

  console.log('HEADLINE');
  console.log('  Exit ARR (mo 60, net-rev run-rate) : ' + money(s.exitArr));
  console.log('  Paid subscribers at exit           : ' + Math.round(s.paidExit).toLocaleString('en-US'));
  console.log('  Gross margin % (month 60)          : ' + pct(s.grossMargin));
  console.log('  EBITDA breakeven month             : ' + (s.breakevenMonth === null ? 'never' : 'month ' + s.breakevenMonth));
  console.log('  Peak cumulative loss               : ' + money(s.peakCumulativeLoss));

  console.log('ANNUAL P&L  (Year 1 / Year 3 / Year 5)');
  var y1 = annual(res.months, 1), y3 = annual(res.months, 3), y5 = annual(res.months, 5);
  function row(label, k, isPct) {
    var f = isPct ? pct : money;
    console.log('  ' + pad(label, 28) + padL(f(y1[k]), 14) + padL(f(y3[k]), 14) + padL(f(y5[k]), 14));
  }
  console.log('  ' + pad('', 28) + padL('Year 1', 14) + padL('Year 3', 14) + padL('Year 5', 14));
  row('Net revenue', 'netRevenue');
  row('AI - free tier', 'aiFree');
  row('AI - paid single edits', 'aiPaidEdits');
  row('AI - bulk billable', 'aiBulkBillable');
  row('AI - bulk skipped (Q37)', 'aiBulkSkipped');
  row('AI - rebate credits redeemed', 'aiRebateRedeemed');
  row('Gross profit', 'grossProfit');
  row('Gross margin %', 'grossMargin', true);
  row('EBITDA', 'ebitda');

  var flags = redFlags(res);
  console.log('RED FLAGS');
  if (!flags.length) { console.log('  (none)'); }
  else { flags.forEach(function (f) { console.log('  ** ' + f); }); }
}

console.log('pdpd financial simulator — scenario run  (' + files.length + ' scenarios, 60 months each)');
files.forEach(function (f) {
  var override = f === 'base.json' ? {} : loadJson(path.join(SCEN_DIR, f));
  var assumptions = Engine.deepMerge(base, override);
  var res = Engine.runModel(assumptions);
  printScenario(f, res);
});
console.log('\n' + '='.repeat(78));
console.log('Done. These are DIRECTIONAL numbers (PLAN §8) — not a financial statement.');
console.log('='.repeat(78) + '\n');
