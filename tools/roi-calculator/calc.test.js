/*
 * calc.test.js — run with:  node calc.test.js
 * No framework. Prints PASS/FAIL and exits non-zero on any failure.
 *
 * Every advertised behaviour of the ROI calculator is pinned here so that mutating that
 * behaviour ALONE makes a check fail (D-025). The counterfactuals are named in each block.
 *
 * Asserts:
 *   (a) Ry's worked case (PLAN §2.2 / summary 01 §10.9) reproduces EXACTLY — the regression.
 *   (b) Both framings are computed, distinct, and both move with the inputs.
 *   (c) The multiplier is the whole argument — at 1.5× the number is still compelling.
 *   (d) The meter is shown and is invisibly small — the honest number is the reassuring one.
 *   (e) Placeholder pricing renders as placeholder, never as decided (M8 rule).
 *   (f) No revenue / conversion / headcount claim, and no financial-simulator vocabulary,
 *       reaches the rendered copy (D-023 / D-024). (index.html static text is swept in dom.test.js.)
 *   (g) Assumptions are stated; shareable URL state round-trips.
 */
var C = require('./calc.js');

var failures = 0, checks = 0;
function ok(cond, msg) {
  checks++;
  if (cond) { console.log('  PASS  ' + msg); }
  else { console.log('  FAIL  ' + msg); failures++; }
}
function eq(a, b, msg) { ok(a === b, msg + '  (got ' + a + ', want ' + b + ')'); }
function near(a, b, tol, msg) { ok(Math.abs(a - b) <= (tol || 1e-9), msg + '  (got ' + a + ', want ' + b + ')'); }

// ---------------------------------------------------------------------------
console.log('\n(a) RY\'S WORKED CASE REPRODUCES EXACTLY — the regression (PLAN §2.2)');
(function () {
  // The defaults ARE the worked case, so the page opens on Ry's numbers.
  var r = C.computeRoi({});
  near(r.currentMonthlyWages, 38700, 1e-9, 'PDP wages = 10 × 30 × 4.3 × $30 = $38,700 / mo');
  near(r.wagesAfter, 12900, 1e-9, 'wages at 3× throughput = $38,700 ÷ 3 = $12,900 / mo');
  near(r.pdpdSubscription, 3000, 1e-9, 'subscription = 20 stores × $150 = $3,000 / mo');
  near(r.pdpdMeter, 77, 1e-9, 'meter = 15,400 × $0.005 = $77 / mo');
  near(r.withPdpdMonthly, 15977, 1e-9, 'total with pdpd = 12,900 + 3,000 + 77 = $15,977 / mo');
  near(r.monthlySaving, 22723, 1e-9, 'monthly saving = 38,700 − 15,977 = $22,723 / mo');
  near(r.annualSaving, 272676, 1e-9, 'annual saving = 22,723 × 12 = $272,676 / yr');
  // and the exact rendered strings a prospect screenshots:
  var vm = C.buildViewModel({});
  eq(vm.framings.cost.headlineValue, '$272,676', 'cost-avoidance headline renders "$272,676"');
  eq(vm.framings.cost.secondary, '$22,723 / month', 'cost-avoidance secondary renders "$22,723 / month"');
  // counterfactual: change any coefficient (4.3, ÷multiplier, ×tier, ×meter) and these break.
})();

// ---------------------------------------------------------------------------
console.log('\n(b) BOTH FRAMINGS — computed, distinct, and both move with the inputs');
(function () {
  var vm = C.buildViewModel({});
  ok(!!vm.framings.cost && !!vm.framings.capacity, 'both framings present');
  ok(vm.framings.cost.headlineValue !== vm.framings.capacity.headlineValue, 'the two headlines are different numbers');
  eq(vm.framing, 'capacity', 'default framing is CAPACITY GAIN, not cost avoidance (PLAN §3)');
  eq(vm.headlineFraming.key, 'capacity', 'the headline framing on load is capacity gain');
  eq(vm.framings.capacity.headlineValue, '30,800', 'capacity headline = 15,400 × (3 − 1) = 30,800 extra PDPs');

  // distinct inputs drive each framing independently:
  var base = C.computeRoi({});
  var moreStores = C.computeRoi({ stores: 40 });     // touches cost side (subscription) hard
  var morePeople = C.computeRoi({ people: 20 });      // touches both wage-driven sides
  ok(moreStores.monthlySaving !== base.monthlySaving, 'cost-avoidance saving moves when stores change');
  ok(morePeople.extraPdpsPerMonth === base.extraPdpsPerMonth, 'capacity extra-PDPs is independent of headcount input');
  var morePdps = C.computeRoi({ pdpsPublished: 30000 });
  ok(morePdps.extraPdpsPerMonth !== base.extraPdpsPerMonth, 'capacity extra-PDPs moves when published volume changes');
  // counterfactual: hard-code the default framing to 'cost' and the (b) framing checks fail.
})();

// ---------------------------------------------------------------------------
console.log('\n(c) THE MULTIPLIER IS THE WHOLE ARGUMENT (PLAN §4)');
(function () {
  var conservative = C.computeRoi({ multiplier: 1.5 });
  ok(conservative.monthlySaving > 0, 'even at 1.5× the monthly saving is still positive ($' +
    Math.round(conservative.monthlySaving).toLocaleString('en-US') + ')');
  var m3 = C.computeRoi({ multiplier: 3 });
  var m4 = C.computeRoi({ multiplier: 4 });
  ok(m4.monthlySaving > m3.monthlySaving, 'a higher multiplier yields a larger cost-avoidance saving');
  ok(m4.extraPdpsPerMonth > m3.extraPdpsPerMonth, 'a higher multiplier yields more capacity');
  ok(m4.costPerPdpAfter < m3.costPerPdpAfter, 'a higher multiplier lowers cost-per-PDP');
  // counterfactual: drop (multiplier − 1) to a constant and the monotonicity checks fail.
})();

// ---------------------------------------------------------------------------
console.log('\n(d) THE METER IS SHOWN, AND IT IS INVISIBLY SMALL (PLAN §2.2 note)');
(function () {
  var r = C.computeRoi({});
  ok(r.meterShareOfManualWages < 0.01, 'meter is < 1% of the PDP wage bill (' +
    (r.meterShareOfManualWages * 100).toFixed(2) + '%)');
  var vm = C.buildViewModel({});
  var meterLine = vm.framings.cost.lines.filter(function (l) { return l.meter; });
  eq(meterLine.length, 1, 'the cost-avoidance breakdown shows the meter line explicitly');
  ok(meterLine[0].value.indexOf('$77') >= 0, 'the meter line renders "$77" even though it rounds to nothing');
  ok(vm.meterNote.indexOf('$77') >= 0 && /stays that small/i.test(vm.meterNote), 'the meter note states the number and that it stays small');
  // counterfactual: drop the meter line from the breakdown and (d) fails.
})();

// ---------------------------------------------------------------------------
console.log('\n(e) PLACEHOLDER PRICING RENDERS AS PLACEHOLDER, NEVER AS DECIDED (M8 rule)');
(function () {
  var vm = C.buildViewModel({});
  ok(vm.pricingIsPlaceholder === true, 'the model flags pricing as placeholder');
  ok(/placeholder/i.test(vm.pricingNote) && /not final/i.test(vm.pricingNote), 'the pricing note says "placeholder" and "not final"');
  // pricing is configurable — changing it changes the arithmetic:
  var cheaper = C.computeRoi({ tierPrice: 100 });
  ok(cheaper.pdpdSubscription === 2000, 'subscription follows the configurable tier price (100 × 20 = 2000)');
  var dearer = C.computeRoi({ meterRate: 0.01 });
  ok(dearer.pdpdMeter === 154, 'meter follows the configurable meter rate (15,400 × 0.01 = 154)');
  // counterfactual: set pricingIsPlaceholder=false or strip "not final" and (e) fails.
})();

// ---------------------------------------------------------------------------
console.log('\n(f) NO REVENUE/CONVERSION/HEADCOUNT CLAIM, NO SIMULATOR VOCABULARY (D-023/D-024)');
(function () {
  // Every string this page renders dynamically, gathered from the single source of copy.
  var texts = [];
  [{}, { framing: 'cost' }, { multiplier: 1.5 }, { multiplier: 6, stores: 40, people: 25 }].forEach(function (inp) {
    var vm = C.buildViewModel(inp);
    ['cost', 'capacity'].forEach(function (k) {
      var fr = vm.framings[k];
      texts.push(fr.claim, fr.headlineValue, fr.headlineUnit, fr.secondary, fr.label);
      fr.lines.forEach(function (l) { texts.push(l.label, l.value); });
    });
    texts.push(vm.meterNote, vm.pricingNote);
    vm.assumptions.forEach(function (a) { texts.push(a); });
  });
  var hay = texts.join(' \n ').toLowerCase();

  // Financial-simulator vocabulary and overpromising language that must NEVER appear.
  var forbidden = [
    'gross margin', 'net revenue', 'profit margin', 'operating margin', 'churn',
    'deferred revenue', 'rebate', 'breakage', 'prebuy', 'downgrade', 'burn rate',
    'runway', 'loading factor', 'our cost', 'our margin', 'payroll', 'headcount',
    'lay off', 'redundant', 'conversion rate', 'conversion lift', 'revenue lift',
    'sales lift', 'increase your revenue', 'increase sales', 'boost conversion'
  ];
  forbidden.forEach(function (term) {
    ok(hay.indexOf(term) < 0, 'rendered copy never says "' + term + '"');
  });
  // acronyms with word boundaries so we don't false-match ("arrive", "narrow", …)
  [['ebitda', /\bebitda\b/], ['mrr', /\bmrr\b/], ['arr', /\barr\b/], ['cac', /\bcac\b/],
   ['ltv', /\bltv\b/], ['cogs', /\bcogs\b/], ['opex', /\bopex\b/]].forEach(function (p) {
    ok(!p[1].test(hay), 'rendered copy never says "' + p[0] + '"');
  });
  // counterfactual: put any forbidden term into a view-model string and (f) fails.
})();

// ---------------------------------------------------------------------------
console.log('\n(g) ASSUMPTIONS STATED; SHAREABLE URL STATE ROUND-TRIPS (PLAN §5)');
(function () {
  var vm = C.buildViewModel({});
  var asm = vm.assumptions.join(' ').toLowerCase();
  ok(asm.indexOf('4.3 weeks') >= 0, 'assumptions state 4.3 weeks per month');
  ok(asm.indexOf('fully-loaded') >= 0, 'assumptions state the hourly cost is fully-loaded');
  ok(asm.indexOf('multiplier') >= 0, 'assumptions state the multiplier is an input');
  ok(/observed median/.test(asm), 'assumptions promise the multiplier will be replaced by an observed median');

  var original = { people: 12, hoursPerWeek: 25, hourlyCost: 45, stores: 8, pdpsPublished: 9000, multiplier: 2.5, tierPrice: 200, meterRate: 0.004, framing: 'cost' };
  var round = C.decodeState(C.encodeState(original));
  C.FIELDS.forEach(function (k) { near(round[k], original[k], 1e-9, 'URL round-trips ' + k); });
  eq(round.framing, 'cost', 'URL round-trips the framing');
  // counterfactual: drop a field from FIELDS and its round-trip check fails.
})();

// ---------------------------------------------------------------------------
console.log('\n' + (failures === 0 ? 'ALL PASS' : failures + ' FAILURE(S)') +
  ' — ' + (checks - failures) + '/' + checks + ' checks passed\n');
process.exit(failures === 0 ? 0 : 1);
