/*
 * engine.js — the pdpd pricing financial simulator model.
 *
 * PURE. NO DOM. Takes an assumptions object, returns 60 months of results.
 * Runnable from node (module.exports) and the browser (window.Engine) as a
 * classic <script> — no ES modules (blocked over file://), no dependencies.
 *
 * Every formula here is documented in README.md, and each README formula names
 * the function below that implements it. Keep the two from drifting.
 *
 * Model boundary: stops at EBITDA. No cash, balance sheet, deferred revenue, or
 * taxes. It is a DIRECTIONAL simulator (see PLAN.md §8).
 */
(function (root) {
  'use strict';

  var MONTHS = 60; // PLAN §3.1 — five years, month 1 = July 2026.

  // ---------------------------------------------------------------------------
  // Small helpers
  // ---------------------------------------------------------------------------

  // yearIndex(m): month 1..12 -> 0, 13..24 -> 1, ... 49..60 -> 4.  PLAN §3.1
  function yearIndex(m) { return Math.floor((m - 1) / 12); }

  // Deep-merge override onto a clone of base (scenarios are partial overrides).
  function deepMerge(base, override) {
    var out = Array.isArray(base) ? base.slice() : Object.assign({}, base);
    if (!override) return out;
    Object.keys(override).forEach(function (k) {
      var ov = override[k];
      if (ov && typeof ov === 'object' && !Array.isArray(ov) &&
          base && typeof base[k] === 'object' && !Array.isArray(base[k])) {
        out[k] = deepMerge(base[k], ov);
      } else {
        out[k] = ov;
      }
    });
    return out;
  }

  function num(v, d) { return (typeof v === 'number' && !isNaN(v)) ? v : d; }

  // computeSignups(a): PLAN §3.4 step 3.  signups[1] = signups_m1;
  // signups[m] = signups[m-1] * (1 + growth_by_year[yearIndex(m)]).
  // Per-year growth so it can decay instead of compounding to absurdity.
  function computeSignups(a) {
    var g = a.growth_by_year || [0, 0, 0, 0, 0];
    var out = new Array(MONTHS + 1).fill(0);
    out[1] = num(a.signups_m1, 0);
    for (var m = 2; m <= MONTHS; m++) {
      var rate = num(g[yearIndex(m)], 0);
      out[m] = out[m - 1] * (1 + rate);
    }
    return out;
  }

  // rebatePct(used, table): PLAN §3.5 — step function. Highest threshold whose
  // credit level is <= credits used in the month. Below the smallest -> 0.
  function rebatePct(used, table) {
    if (!table || !table.length) return 0;
    var sorted = table.slice().sort(function (x, y) { return x.credits - y.credits; });
    var pct = 0;
    for (var i = 0; i < sorted.length; i++) {
      if (used >= sorted[i].credits) pct = sorted[i].pct; else break;
    }
    return pct;
  }

  // bundleDiscount(volume, a): PLAN §3.5 — the volume bundle curve. The 25%
  // pre-buy is the floor; larger bundles discount further. Flat prebuy_discount
  // until a curve is set. Step function keyed to per-store billable volume.
  function bundleDiscount(volume, a) {
    var curve = a.bundle_discount_curve;
    if (curve && curve.length) {
      var sorted = curve.slice().sort(function (x, y) { return x.volume - y.volume; });
      var d = 0;
      for (var i = 0; i < sorted.length; i++) {
        if (volume >= sorted[i].volume) d = sorted[i].discount; else break;
      }
      return d;
    }
    return num(a.prebuy_discount, 0.25);
  }

  // appStoreFee(before, monthRev, a): PLAN §3.5 — Shopify rev share. 0% on the
  // first app_store_threshold of ANNUAL revenue, app_store_pct thereafter. The
  // $1M cliff is applied within the model year (before = cumulative year rev
  // through last month). Only the portion above threshold is charged.
  function appStoreFee(before, monthRev, a) {
    if (!a.app_store_on) return 0;
    var thr = num(a.app_store_threshold, 1000000);
    var pct = num(a.app_store_pct, 0.15);
    var after = before + monthRev;
    var taxable = Math.max(0, after - thr) - Math.max(0, before - thr);
    return pct * taxable;
  }

  // payroll(paidPeak, a): PLAN §3.7 — milestone table keyed to paid-subscriber
  // count, ratcheted (never un-hires when subs dip, hence paidPeak). Monthly =
  // sum of triggered salaries / 12 * loading_factor.
  function payroll(paidPeak, a) {
    var loading = num(a.loading_factor, 1.25);
    var annual = 0;
    (a.payroll_milestones || []).forEach(function (row) {
      if (paidPeak >= row.threshold) annual += num(row.salary, 0);
    });
    return (annual / 12) * loading;
  }

  // ---------------------------------------------------------------------------
  // advancePopulation(prev, a, signups_m): PLAN §3.4 — the monthly population
  // flow, run in the EXACT numbered order. Two free pools (never-trialed vs
  // trial-spent) tracked separately (§3.4): trial_start_rate may only draw from
  // never-trialed; trial-spent can convert directly only.
  //
  // Returns the new population plus the flows the conservation test needs.
  // ---------------------------------------------------------------------------
  function advancePopulation(prev, a, signups_m) {
    var free_never = prev.free_never;
    var free_spent = prev.free_spent;
    var trial = prev.trial;      // trials started last month, resolving now
    var t1 = prev.t1, t2 = prev.t2, t3 = prev.t3;

    var mix = a.tier_mix || [0.5, 0.3, 0.2];

    // 1. CHURN. Each paid tier loses churn_i. downgrade_share of churners return
    //    to free (as trial-spent — they keep everything and keep costing us
    //    inference); the rest exit entirely. Free loses churn_free (dormancy) to
    //    nothing.
    var ch1 = t1 * num(a.churn_t1, 0);
    var ch2 = t2 * num(a.churn_t2, 0);
    var ch3 = t3 * num(a.churn_t3, 0);
    t1 -= ch1; t2 -= ch2; t3 -= ch3;
    var paidChurn = ch1 + ch2 + ch3;
    var downgradeShare = num(a.downgrade_share, 0);
    var returnsToFree = downgradeShare * paidChurn;   // -> free_spent
    var paidExits = paidChurn - returnsToFree;        // leave the model entirely

    var dormNever = free_never * num(a.churn_free, 0);
    var dormSpent = free_spent * num(a.churn_free, 0);
    free_never -= dormNever;
    free_spent -= dormSpent;
    var freeDormancy = dormNever + dormSpent;         // leave the model entirely
    free_spent += returnsToFree;

    // 2. TRIAL RESOLUTION. Trials started last month resolve: trial_conv convert
    //    (split by tier mix), the remainder fall back to free (now trial-spent).
    var trialConv = trial * num(a.trial_conv, 0);
    var trialFallback = trial - trialConv;
    t1 += trialConv * mix[0];
    t2 += trialConv * mix[1];
    t3 += trialConv * mix[2];
    free_spent += trialFallback;
    trial = 0;

    // 3. NEW FREE SIGNUPS. All new users are never-trialed.
    free_never += signups_m;

    // 4. TRIAL STARTS. trial_start_rate of the NEVER-TRIALED pool only.
    var newTrials = num(a.trial_start_rate, 0) * free_never;
    free_never -= newTrials;
    trial = newTrials;

    // 5. DIRECT CONVERSION. conv_rate of the free base NET of this month's trial
    //    starts (a user cannot both start a trial and convert this month). Both
    //    pools may convert directly; removed proportionally. Split by tier mix.
    var convBase = free_never + free_spent;
    var direct = num(a.conv_rate, 0) * convBase;
    if (convBase > 0) {
      var fracNever = free_never / convBase;
      free_never -= direct * fracNever;
      free_spent -= direct * (1 - fracNever);
    }
    t1 += direct * mix[0];
    t2 += direct * mix[1];
    t3 += direct * mix[2];

    var newPaid = trialConv + direct; // for CAC memo

    return {
      free_never: free_never, free_spent: free_spent, trial: trial,
      t1: t1, t2: t2, t3: t3,
      // flows (for conservation + memo)
      signups: signups_m,
      exits: paidExits,
      freeDormancy: freeDormancy,
      newPaid: newPaid
    };
  }

  // ---------------------------------------------------------------------------
  // meterVolumes(pop, a): PLAN §3.5 — the attempted -> published -> billable
  // chain, per tier, plus the T3 allotment cutoff. Trials use T3 usage/behavior
  // with NO allotment. Free contributes no bulk metered volume.
  // ---------------------------------------------------------------------------
  function meterVolumes(pop, a) {
    var skip = num(a.skip_rate, 0);
    var runs = a.bulk_runs || {};
    var pdps = a.avg_pdps_per_run || {};

    function perStore(tier) {
      var attempted = num(runs[tier], 0) * num(pdps[tier], 0);
      var published = attempted * (1 - skip);
      return { attempted: attempted, published: published };
    }
    var s1 = perStore('t1'), s2 = perStore('t2'), s3 = perStore('t3');
    var allot = num(a.t3_allotment, 0);

    var billable_ps_t1 = s1.published;                       // every published PDP bills
    var billable_ps_t2 = s2.published;
    var billable_ps_t3 = Math.max(0, s3.published - allot);  // T3 allotment cutoff
    var billable_ps_trial = s3.published;                    // trial: T3 behavior, no allotment

    return {
      perStore: { t1: s1, t2: s2, t3: s3 },
      // aggregate attempted / published (ALL published cost AI, incl. allotment)
      attempted: pop.t1 * s1.attempted + pop.t2 * s2.attempted +
                 pop.t3 * s3.attempted + pop.trial * s3.attempted,
      published: pop.t1 * s1.published + pop.t2 * s2.published +
                 pop.t3 * s3.published + pop.trial * s3.published,
      // billable volume in credits (PDPs), aggregate per tier
      bv: {
        t1: pop.t1 * billable_ps_t1,
        t2: pop.t2 * billable_ps_t2,
        t3: pop.t3 * billable_ps_t3,
        trial: pop.trial * billable_ps_trial
      },
      billable_ps: {
        t1: billable_ps_t1, t2: billable_ps_t2,
        t3: billable_ps_t3, trial: billable_ps_trial
      }
    };
  }

  // ---------------------------------------------------------------------------
  // runModel(a): PLAN §3 — the whole model. 60 monthly steps, pure.
  // ---------------------------------------------------------------------------
  function runModel(assumptions) {
    var a = assumptions;
    var signups = computeSignups(a);

    // month 0 starting position -> all starting free are never-trialed.
    var pop = {
      free_never: num(a.start_free, 0), free_spent: 0, trial: 0,
      t1: num(a.start_t1, 0), t2: num(a.start_t2, 0), t3: num(a.start_t3, 0)
    };

    var creditBalance = 0;             // liability, in credits (PDPs). PLAN §3.5
    var cumVersions = 0;               // storage never decreases. PLAN §3.6
    var paidPeak = pop.t1 + pop.t2 + pop.t3;
    var cumEbitda = 0;
    var cumYearRev = 0;                // for the app-store $1M annual cliff
    var lastYear = 0;

    var months = [];

    for (var m = 1; m <= MONTHS; m++) {
      var yi = yearIndex(m);
      if (yi !== lastYear) { cumYearRev = 0; lastYear = yi; } // reset annual bucket

      // ---- populations ----
      var np = advancePopulation(pop, a, signups[m]);
      pop = {
        free_never: np.free_never, free_spent: np.free_spent, trial: np.trial,
        t1: np.t1, t2: np.t2, t3: np.t3
      };
      var free = pop.free_never + pop.free_spent;
      var paid = pop.t1 + pop.t2 + pop.t3;
      var allSubs = free + pop.trial + paid;
      paidPeak = Math.max(paidPeak, paid);

      // ---- revenue: subscription (trials contribute zero) ----
      var subRev = pop.t1 * num(a.price_t1, 0) + pop.t2 * num(a.price_t2, 0) +
                   pop.t3 * num(a.price_t3, 0);

      // ---- revenue: metered ----
      var vol = meterVolumes(pop, a);
      var prebuyShare = num(a.prebuy_share, 0);
      function effRate(rate, perStoreVol) {
        return rate * (1 - bundleDiscount(perStoreVol, a) * prebuyShare);
      }
      var er1 = effRate(num(a.rate_t1, 0.01), vol.billable_ps.t1);
      var er2 = effRate(num(a.rate_t2, 0.01), vol.billable_ps.t2);
      var er3 = effRate(num(a.rate_t3, 0.005), vol.billable_ps.t3);
      var erTrial = effRate(num(a.rate_t3, 0.005), vol.billable_ps.trial);

      var grossMetered = vol.bv.t1 * er1 + vol.bv.t2 * er2 +
                         vol.bv.t3 * er3 + vol.bv.trial * erTrial;
      var billableVolume = vol.bv.t1 + vol.bv.t2 + vol.bv.t3 + vol.bv.trial;
      var blendedRate = billableVolume > 0 ? grossMetered / billableVolume : 0;

      // usage rebate — per store, aggregated. PLAN §3.5 [R4]
      var creditsEarned =
        pop.t1 * rebatePct(vol.billable_ps.t1, a.rebate_table) * vol.billable_ps.t1 +
        pop.t2 * rebatePct(vol.billable_ps.t2, a.rebate_table) * vol.billable_ps.t2 +
        pop.t3 * rebatePct(vol.billable_ps.t3, a.rebate_table) * vol.billable_ps.t3 +
        pop.trial * rebatePct(vol.billable_ps.trial, a.rebate_table) * vol.billable_ps.trial;

      // redemption BEFORE cash bills; redeemed credits bill zero.
      var creditsRedeemed = Math.min(creditBalance, billableVolume);
      var meteredRevenue = grossMetered - creditsRedeemed * blendedRate;
      creditBalance = creditBalance - creditsRedeemed + creditsEarned;
      creditBalance = creditBalance * (1 - num(a.breakage_rate, 0)); // breakage default 0

      var grossRevenue = subRev + meteredRevenue;

      // ---- deductions ----
      var appFee = appStoreFee(cumYearRev, grossRevenue, a);
      cumYearRev += grossRevenue;
      // invoice count = paying subs + one per metered bill (stores billing metered)
      var meteredStores =
        (vol.billable_ps.t1 > 0 ? pop.t1 : 0) +
        (vol.billable_ps.t2 > 0 ? pop.t2 : 0) +
        (vol.billable_ps.t3 > 0 ? pop.t3 : 0) +
        (vol.billable_ps.trial > 0 ? pop.trial : 0);
      var invoices = paid + meteredStores;
      var processing = num(a.processing_pct, 0.029) * grossRevenue +
                       num(a.processing_per_invoice, 0.30) * invoices;
      var netRevenue = grossRevenue - appFee - processing;

      // ---- COGS: AI (four lines + rebate-redeemed) ----
      var costPerEdit = num(a.cost_per_edit, 0);
      var freeEdits = free * num(a.edits_per_free_store, 0);
      var paidEdits = (paid + pop.trial) * num(a.edits_per_paid_store, 0);
      var aiFree = freeEdits * costPerEdit;
      var aiPaidEdits = paidEdits * costPerEdit;
      var aiBulkBillable = vol.published * num(a.cost_per_bulk_pdp, 0);
      var costPerSkipped = num(a.judge_tier1_cost, 0) +
                           num(a.escalation_rate, 0.2) * num(a.judge_model_cost, 0);
      var skipped = vol.attempted - vol.published;
      var aiBulkSkipped = skipped * costPerSkipped;         // Q37
      var aiRebateRedeemed = creditsRedeemed * num(a.cost_per_bulk_pdp, 0);

      // ---- COGS: infrastructure ----
      var hosting = num(a.hosting_base, 0) + num(a.hosting_per_sub, 0) * allSubs;
      cumVersions += vol.published + freeEdits + paidEdits; // never decreases
      var storage = cumVersions * num(a.storage_per_version, 0);

      var cogs = aiFree + aiPaidEdits + aiBulkBillable + aiBulkSkipped +
                 aiRebateRedeemed + hosting + storage;
      var grossProfit = netRevenue - cogs;
      var grossMargin = netRevenue !== 0 ? grossProfit / netRevenue : 0;

      // ---- opex ----
      var pay = payroll(paidPeak, a);
      var sm = num((a.sm_by_year || [])[yi], 0);
      var ga = num(a.ga_pct, 0.10) * (pay + sm);
      var ebitda = grossProfit - pay - sm - ga;
      var ebitdaMargin = netRevenue !== 0 ? ebitda / netRevenue : 0;
      cumEbitda += ebitda;

      // ---- memo ----
      var impliedSignupCac = np.signups > 0 ? sm / np.signups : null;
      var impliedPaidCac = np.newPaid > 0 ? sm / np.newPaid : null;
      var effPerPdp = billableVolume > 0 ? meteredRevenue / billableVolume : 0;
      var creditLiability = creditBalance * blendedRate;

      var rec = {
        month: m, year: yi + 1,
        // subscribers
        free_never: pop.free_never, free_spent: pop.free_spent, free: free,
        trial: pop.trial, t1: pop.t1, t2: pop.t2, t3: pop.t3,
        paid: paid, allSubs: allSubs,
        newFreeSignups: np.signups, newPaid: np.newPaid,
        exits: np.exits, freeDormancy: np.freeDormancy,
        // revenue
        subRevenue: subRev, meteredRevenue: meteredRevenue, grossRevenue: grossRevenue,
        appStoreFee: appFee, processing: processing, netRevenue: netRevenue,
        grossMetered: grossMetered, blendedRate: blendedRate,
        // credits
        creditsEarned: creditsEarned, creditsRedeemed: creditsRedeemed,
        creditBalance: creditBalance, creditLiability: creditLiability,
        // volumes
        attempted: vol.attempted, published: vol.published, skipped: skipped,
        billableVolume: billableVolume, effPerPdp: effPerPdp,
        // COGS
        aiFree: aiFree, aiPaidEdits: aiPaidEdits, aiBulkBillable: aiBulkBillable,
        aiBulkSkipped: aiBulkSkipped, aiRebateRedeemed: aiRebateRedeemed,
        hosting: hosting, storage: storage, cumVersions: cumVersions,
        cogs: cogs, grossProfit: grossProfit, grossMargin: grossMargin,
        // opex
        payroll: pay, sm: sm, ga: ga, ebitda: ebitda, ebitdaMargin: ebitdaMargin,
        cumEbitda: cumEbitda,
        // memo
        impliedSignupCac: impliedSignupCac, impliedPaidCac: impliedPaidCac,
        cumYearRev: cumYearRev
      };
      rec.findings = evaluateFindings(rec, a);
      months.push(rec);
    }

    return { months: months, assumptions: a };
  }

  // evaluateFindings(rec, a): PLAN §3.8 — the model must not silently produce
  // nonsense. Returns the named findings that fire for this month.
  function evaluateFindings(rec, a) {
    var f = [];
    if (rec.netRevenue !== 0 && rec.grossMargin < 0) {
      f.push('negative_gross_margin');
    }
    if (rec.creditLiability > rec.cumYearRev && rec.creditLiability > 0) {
      // liability exceeds revenue booked this year (a conservative within-year read)
    }
    if (rec.billableVolume > 0 && rec.effPerPdp < num(a.cost_per_bulk_pdp, 0)) {
      f.push('price_below_cost');
    }
    return f;
  }

  // summarize(result): PLAN §5 — the headline strip + scenario-level findings.
  function summarize(result) {
    var ms = result.months;
    var last = ms[ms.length - 1];
    var exitArr = last.netRevenue * 12;
    var paidExit = last.paid;
    var grossMargin = last.grossMargin;

    var breakeven = null;
    var peakLoss = 0;      // most-negative cumulative EBITDA, reported positive
    var cumRev = 0;
    var maxCreditLiab = 0, maxCumRev = 0;
    var anyNegMargin = false, anyPriceBelowCost = false;
    for (var i = 0; i < ms.length; i++) {
      var r = ms[i];
      if (breakeven === null && r.ebitda >= 0) breakeven = r.month;
      if (r.cumEbitda < peakLoss) peakLoss = r.cumEbitda;
      cumRev += r.grossRevenue;
      if (r.creditLiability > maxCreditLiab) maxCreditLiab = r.creditLiability;
      maxCumRev = cumRev;
      if (r.grossMargin < 0 && r.netRevenue !== 0) anyNegMargin = true;
      if (r.findings.indexOf('price_below_cost') >= 0) anyPriceBelowCost = true;
    }
    var liabilityExceedsRevenue = maxCreditLiab > cumRev && maxCreditLiab > 0;

    return {
      exitArr: exitArr,
      paidExit: paidExit,
      grossMargin: grossMargin,
      breakevenMonth: breakeven,
      peakCumulativeLoss: -peakLoss,
      cumulativeRevenue: cumRev,
      maxCreditLiability: maxCreditLiab,
      findings: {
        negativeGrossMargin: anyNegMargin,
        priceBelowCost: anyPriceBelowCost,
        liabilityExceedsRevenue: liabilityExceedsRevenue
      }
    };
  }

  var api = {
    MONTHS: MONTHS,
    runModel: runModel,
    summarize: summarize,
    deepMerge: deepMerge,
    // exposed for tests / README traceability
    computeSignups: computeSignups,
    rebatePct: rebatePct,
    bundleDiscount: bundleDiscount,
    appStoreFee: appStoreFee,
    payroll: payroll,
    advancePopulation: advancePopulation,
    meterVolumes: meterVolumes,
    yearIndex: yearIndex
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  } else {
    root.Engine = api;
  }
})(typeof self !== 'undefined' ? self : this);
