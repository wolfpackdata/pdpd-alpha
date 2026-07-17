/*
 * engine.test.js — run with:  node engine.test.js
 * No framework. Prints PASS/FAIL and exits non-zero on any failure.
 *
 * Asserts (PLAN §6, Phase 1 "done when"):
 *   (a) populations conserve — nobody created/destroyed by accident;
 *   (b) a zero-growth scenario stays flat;
 *   (c) a hand-computed month matches the engine.
 * Plus the stress library as regression guards (PLAN §3.8): whale-75-rebate must
 * never look profitable.
 */
var Engine = require('./engine.js');
var fs = require('fs');
var path = require('path');

var failures = 0;
var checks = 0;
function ok(cond, msg) {
  checks++;
  if (cond) { console.log('  PASS  ' + msg); }
  else { console.log('  FAIL  ' + msg); failures++; }
}
function near(a, b, tol, msg) {
  ok(Math.abs(a - b) <= (tol || 1e-6), msg + '  (got ' + a + ', want ' + b + ')');
}

function loadJson(p) { return JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8')); }

// ---------------------------------------------------------------------------
console.log('\n(a) POPULATION CONSERVATION — no accidental creation/destruction');
// Use a lively scenario so every flow (churn, downgrade, trial, convert) fires.
var conserveA = {
  start_free: 5000, start_t1: 200, start_t2: 100, start_t3: 40,
  signups_m1: 800, growth_by_year: [0.05, 0.03, 0.0, -0.02, -0.05],
  conv_rate: 0.04, tier_mix: [0.5, 0.3, 0.2],
  trial_start_rate: 0.06, trial_conv: 0.3,
  churn_t1: 0.05, churn_t2: 0.04, churn_t3: 0.03, churn_free: 0.02,
  downgrade_share: 0.4
};
(function () {
  var res = Engine.runModel(conserveA);
  var prevTotal = conserveA.start_free + conserveA.start_t1 + conserveA.start_t2 + conserveA.start_t3;
  var worst = 0;
  res.months.forEach(function (r) {
    var endTotal = r.free_never + r.free_spent + r.trial + r.t1 + r.t2 + r.t3;
    // end = start + created(signups) - destroyed(exits + free dormancy)
    var expected = prevTotal + r.newFreeSignups - r.exits - r.freeDormancy;
    worst = Math.max(worst, Math.abs(endTotal - expected));
    prevTotal = endTotal;
  });
  ok(worst < 1e-6, 'every month: end population = prev + signups - exits - dormancy (max drift ' + worst.toExponential(2) + ')');
  // sanity: no negative populations anywhere
  var neg = false;
  res.months.forEach(function (r) {
    ['free_never', 'free_spent', 'trial', 't1', 't2', 't3'].forEach(function (k) {
      if (r[k] < -1e-9) neg = true;
    });
  });
  ok(!neg, 'no population state ever goes negative');
})();

// ---------------------------------------------------------------------------
console.log('\n(b) ZERO-GROWTH STAYS FLAT');
(function () {
  var flatA = {
    start_free: 1000, start_t1: 100, start_t2: 50, start_t3: 10,
    signups_m1: 0, growth_by_year: [0, 0, 0, 0, 0],
    conv_rate: 0, tier_mix: [0.5, 0.3, 0.2],
    trial_start_rate: 0, trial_conv: 0,
    churn_t1: 0, churn_t2: 0, churn_t3: 0, churn_free: 0, downgrade_share: 0,
    price_t1: 10, price_t2: 25, price_t3: 150,
    rate_t1: 0.01, rate_t2: 0.01, rate_t3: 0.005, t3_allotment: 0,
    prebuy_share: 0,
    bulk_runs: { t1: 1, t2: 1, t3: 1 }, avg_pdps_per_run: { t1: 50, t2: 50, t3: 50 },
    skip_rate: 0.1, edits_per_free_store: 1, edits_per_paid_store: 2,
    cost_per_edit: 0.001, cost_per_bulk_pdp: 0.001, judge_model_cost: 0.005, escalation_rate: 0.2
  };
  var res = Engine.runModel(flatA);
  var m1 = res.months[0], m60 = res.months[59];
  ['free', 't1', 't2', 't3', 'paid'].forEach(function (k) {
    near(m60[k], m1[k], 1e-9, 'subscribers "' + k + '" identical month 1 vs 60');
  });
  near(m60.subRevenue, m1.subRevenue, 1e-9, 'subscription revenue flat');
  near(m60.meteredRevenue, m1.meteredRevenue, 1e-9, 'metered revenue flat');
})();

// ---------------------------------------------------------------------------
console.log('\n(c) HAND-COMPUTED MONTH 1 MATCHES');
(function () {
  var handA = {
    start_free: 1000, start_t1: 100, start_t2: 0, start_t3: 0,
    signups_m1: 0, growth_by_year: [0, 0, 0, 0, 0],
    conv_rate: 0, tier_mix: [1, 0, 0], trial_start_rate: 0, trial_conv: 0,
    churn_t1: 0, churn_t2: 0, churn_t3: 0, churn_free: 0, downgrade_share: 0,
    price_t1: 10, price_t2: 25, price_t3: 150,
    rate_t1: 0.01, rate_t2: 0.01, rate_t3: 0.005, t3_allotment: 0,
    prebuy_share: 0, prebuy_discount: 0.25, breakage_rate: 0,
    rebate_table: [{ credits: 10000, pct: 0.10 }, { credits: 100000, pct: 0.15 },
                   { credits: 500000, pct: 0.25 }, { credits: 1000000, pct: 0.75 }],
    bulk_runs: { t1: 1, t2: 0, t3: 0 }, avg_pdps_per_run: { t1: 100, t2: 0, t3: 0 },
    skip_rate: 0.2, edits_per_free_store: 2, edits_per_paid_store: 5,
    cost_per_edit: 0.001, cost_per_bulk_pdp: 0.001,
    judge_tier1_cost: 0, judge_model_cost: 0.005, escalation_rate: 0.2,
    hosting_base: 100, hosting_per_sub: 0.10, storage_per_version: 0.001,
    app_store_on: true, app_store_pct: 0.15, app_store_threshold: 1000000,
    processing_pct: 0.029, processing_per_invoice: 0.30,
    payroll_milestones: [{ threshold: 0, role: 'Founder', salary: 120000 }],
    loading_factor: 1.25, sm_by_year: [1000, 1000, 1000, 1000, 1000], ga_pct: 0.10
  };
  var r = Engine.runModel(handA).months[0];
  // populations unchanged
  near(r.free, 1000, 1e-9, 'free = 1000');
  near(r.t1, 100, 1e-9, 't1 = 100');
  // revenue
  near(r.subRevenue, 1000, 1e-9, 'subscription = 100 * $10 = $1000');
  near(r.attempted, 10000, 1e-9, 'attempted = 100 stores * 1 run * 100 pdps = 10000');
  near(r.published, 8000, 1e-9, 'published = 10000 * (1 - 0.2) = 8000');
  near(r.meteredRevenue, 80, 1e-9, 'metered = 8000 * $0.01 = $80');
  near(r.grossRevenue, 1080, 1e-9, 'gross revenue = 1080');
  // deductions: invoices = 100 subs + 100 metered = 200; proc = .029*1080 + .30*200
  near(r.processing, 0.029 * 1080 + 0.30 * 200, 1e-9, 'processing = 2.9%*1080 + $0.30*200 = 91.32');
  near(r.appStoreFee, 0, 1e-9, 'app-store fee = 0 (under $1M/yr)');
  near(r.netRevenue, 1080 - 91.32, 1e-6, 'net revenue = 988.68');
  // COGS
  near(r.aiFree, 1000 * 2 * 0.001, 1e-9, 'AI free = 1000*2*$0.001 = $2.00');
  near(r.aiPaidEdits, 100 * 5 * 0.001, 1e-9, 'AI paid edits = 100*5*$0.001 = $0.50');
  near(r.aiBulkBillable, 8000 * 0.001, 1e-9, 'AI bulk billable = 8000*$0.001 = $8.00');
  near(r.aiBulkSkipped, 2000 * (0 + 0.2 * 0.005), 1e-9, 'AI bulk skipped = 2000*$0.001 = $2.00');
  near(r.hosting, 100 + 0.10 * 1100, 1e-9, 'hosting = 100 + 0.10*1100 = $210');
  near(r.cumVersions, 8000 + 2000 + 500, 1e-9, 'stored versions = 8000 + 2000 + 500 = 10500');
  near(r.storage, 10500 * 0.001, 1e-9, 'storage = 10500*$0.001 = $10.50');
  // opex + EBITDA
  near(r.payroll, 120000 / 12 * 1.25, 1e-9, 'payroll = 120000/12*1.25 = $12500');
  near(r.ga, 0.10 * (12500 + 1000), 1e-9, 'G&A = 10%*(12500+1000) = $1350');
  var expectedEbitda = (1080 - 91.32) - (2 + 0.5 + 8 + 2 + 210 + 10.5) - 12500 - 1000 - 1350;
  near(r.ebitda, expectedEbitda, 1e-6, 'EBITDA = ' + expectedEbitda.toFixed(2));
})();

// ---------------------------------------------------------------------------
console.log('\n(d) STRESS REGRESSION — whale-75-rebate must NOT look profitable');
(function () {
  try {
    var base = loadJson('scenarios/base.json');
    var whale = loadJson('scenarios/whale-75-rebate.json');
    var res = Engine.runModel(Engine.deepMerge(base, whale));
    var s = Engine.summarize(res);
    ok(s.findings.negativeGrossMargin || s.findings.priceBelowCost,
      'whale scenario fires a red-flag finding (neg margin or price<cost)');
    ok(s.grossMargin < 0.5, 'whale exit gross margin is not healthy (' + (s.grossMargin * 100).toFixed(1) + '%)');
  } catch (e) {
    ok(false, 'could not run whale regression: ' + e.message);
  }
})();

// ---------------------------------------------------------------------------
console.log('\n' + (failures === 0 ? 'ALL PASS' : failures + ' FAILURE(S)') +
  ' — ' + (checks - failures) + '/' + checks + ' checks passed\n');
process.exit(failures === 0 ? 0 : 1);
