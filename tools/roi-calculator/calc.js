/*
 * calc.js — the pdpd ROI calculator model.
 *
 * CUSTOMER-FACING. This file is the opposite of tools/financial-simulator/engine.js
 * and shares NO code with it. It answers "does pdpd make YOU (the prospect) money?" —
 * never "does pdpd make money?". It contains none of our costs, margins, churn, or
 * payroll. The only value it shares with the simulator is the published price, which
 * is rendered here as an editable PLACEHOLDER, never as a decided number.
 *
 * PURE. NO DOM. Takes an inputs object, returns the two framings the plan requires
 * (tools/roi-calculator/PLAN.md §2.2 — reproduced here verbatim). Runnable from node
 * (module.exports) and the browser (window.RoiCalc) as a classic <script> — no ES
 * modules (blocked over file://), no dependencies, opens by double-clicking.
 *
 * Honesty rule (D-024, applied to a sales asset): every number this file produces is
 * either the prospect's own input or on-screen arithmetic derived from it. It never
 * states a number nobody measured or supplied. It never claims a revenue lift.
 */
(function (root) {
  'use strict';

  // Stated on-page assumption. 52 weeks / 12 months = 4.333…; the plan rounds to 4.3
  // and the worked case is computed at 4.3, so 4.3 it is (and the page says so).
  var WEEKS_PER_MONTH = 4.3;

  // The plan's defaults (§2.1). pdpsPublished defaults to the worked case's ~15,400 —
  // the value that reproduces Ry's $77 meter and $15,977 total exactly — and is
  // editable: a prospect who knows their real monthly publish volume types it.
  // tierPrice / meterRate are PLACEHOLDER pricing (§5, the M8 rule): configurable,
  // never rendered as decided.
  var DEFAULTS = {
    people: 10,          // people doing PDP work
    hoursPerWeek: 30,    // hours per person per week on PDP work
    hourlyCost: 30,      // fully-loaded hourly cost (not salary)
    stores: 20,          // number of connected stores — drives the subscription line
    pdpsPublished: 15400, // PDPs published per month (editable; worked-case default)
    multiplier: 3,       // the headline productivity multiplier
    tierPrice: 150,      // PLACEHOLDER: subscription per store per month
    meterRate: 0.005,    // PLACEHOLDER: meter charge per published PDP
    framing: 'capacity'  // default framing — capacity gain, NOT cost avoidance (§3)
  };

  function num(v, d) {
    var n = typeof v === 'string' ? parseFloat(v) : v;
    return (typeof n === 'number' && !isNaN(n)) ? n : d;
  }

  // withDefaults(inputs): coerce a partial/typed inputs object to a full numeric one.
  function withDefaults(inputs) {
    inputs = inputs || {};
    var f = inputs.framing === 'cost' ? 'cost' : (inputs.framing === 'capacity' ? 'capacity' : DEFAULTS.framing);
    return {
      people: num(inputs.people, DEFAULTS.people),
      hoursPerWeek: num(inputs.hoursPerWeek, DEFAULTS.hoursPerWeek),
      hourlyCost: num(inputs.hourlyCost, DEFAULTS.hourlyCost),
      stores: num(inputs.stores, DEFAULTS.stores),
      pdpsPublished: num(inputs.pdpsPublished, DEFAULTS.pdpsPublished),
      multiplier: num(inputs.multiplier, DEFAULTS.multiplier),
      tierPrice: num(inputs.tierPrice, DEFAULTS.tierPrice),
      meterRate: num(inputs.meterRate, DEFAULTS.meterRate),
      framing: f
    };
  }

  /*
   * computeRoi(inputs) — PLAN §2.2, verbatim.
   *
   *   current_monthly_wages = people × hours_per_week × 4.3 × hourly_cost
   *   pdpd_subscription     = stores × tier_price
   *   pdpd_meter            = pdps_published × meter_rate
   *
   *   # Framing A — cost avoidance: same output, fewer hours
   *   wages_after           = current_monthly_wages ÷ multiplier
   *   monthly_saving        = current_monthly_wages − (wages_after + pdpd_subscription + pdpd_meter)
   *
   *   # Framing B — capacity gain: same team, same cost, more output
   *   extra_pdps_per_month  = pdps_published × (multiplier − 1)
   *   cost_per_pdp_before   = current_monthly_wages ÷ pdps_published
   *   cost_per_pdp_after    = (current_monthly_wages + pdpd_subscription + pdpd_meter)
   *                           ÷ (pdps_published × multiplier)
   */
  function computeRoi(inputs) {
    var a = withDefaults(inputs);

    var currentMonthlyWages = a.people * a.hoursPerWeek * WEEKS_PER_MONTH * a.hourlyCost;
    var pdpdSubscription = a.stores * a.tierPrice;
    var pdpdMeter = a.pdpsPublished * a.meterRate;
    var pdpdTotalCost = pdpdSubscription + pdpdMeter;

    // Framing A — cost avoidance
    var wagesAfter = a.multiplier !== 0 ? currentMonthlyWages / a.multiplier : currentMonthlyWages;
    var withPdpdMonthly = wagesAfter + pdpdSubscription + pdpdMeter;
    var monthlySaving = currentMonthlyWages - withPdpdMonthly;
    var annualSaving = monthlySaving * 12;

    // Framing B — capacity gain
    var extraPdpsPerMonth = a.pdpsPublished * (a.multiplier - 1);
    var costPerPdpBefore = a.pdpsPublished !== 0 ? currentMonthlyWages / a.pdpsPublished : 0;
    var denomAfter = a.pdpsPublished * a.multiplier;
    var costPerPdpAfter = denomAfter !== 0 ? (currentMonthlyWages + pdpdSubscription + pdpdMeter) / denomAfter : 0;

    // Meter-visibility ratios — the point of showing $77: it is invisible next to the
    // subscription and the wage bill. The honest number is the reassuring one (§2.2 note).
    var meterShareOfPdpdCost = pdpdTotalCost !== 0 ? pdpdMeter / pdpdTotalCost : 0;
    var meterShareOfManualWages = currentMonthlyWages !== 0 ? pdpdMeter / currentMonthlyWages : 0;

    return {
      inputs: a,
      currentMonthlyWages: currentMonthlyWages,
      pdpdSubscription: pdpdSubscription,
      pdpdMeter: pdpdMeter,
      pdpdTotalCost: pdpdTotalCost,
      // Framing A
      wagesAfter: wagesAfter,
      withPdpdMonthly: withPdpdMonthly,
      monthlySaving: monthlySaving,
      annualSaving: annualSaving,
      // Framing B
      extraPdpsPerMonth: extraPdpsPerMonth,
      costPerPdpBefore: costPerPdpBefore,
      costPerPdpAfter: costPerPdpAfter,
      pdpdMonthlyOutput: denomAfter,
      // ratios
      meterShareOfPdpdCost: meterShareOfPdpdCost,
      meterShareOfManualWages: meterShareOfManualWages
    };
  }

  // --- formatting -----------------------------------------------------------
  function money(n) {
    var neg = n < 0;
    var v = Math.round(Math.abs(n));
    var s = v.toLocaleString('en-US');
    return (neg ? '-$' : '$') + s;
  }
  function moneyCents(n) {
    return '$' + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function count(n) {
    return Math.round(n).toLocaleString('en-US');
  }
  function pct(n) {
    return (n * 100).toLocaleString('en-US', { maximumFractionDigits: 1 }) + '%';
  }
  function mult(n) {
    // 3 -> "3×", 1.5 -> "1.5×"
    var s = (Math.round(n * 100) / 100).toString();
    return s + '×';
  }

  /*
   * buildViewModel(inputs) — the single source of truth for the numbers AND the copy
   * that the page renders. The browser (ui.js) and the tests both call this; nothing
   * else authors displayed prose. That is what makes the D-023 vocabulary sweep over
   * the rendered DOM meaningful: sweep this model's strings (plus index.html's static
   * text) and you have swept everything a merchant can see.
   *
   * Every string here is defensible arithmetic or the prospect's own label. There is
   * deliberately NO claim about revenue, conversion, or headcount reduction.
   */
  function buildViewModel(inputs) {
    var r = computeRoi(inputs);
    var a = r.inputs;

    var costAvoidance = {
      key: 'cost',
      label: 'Cost avoidance',
      claim: 'Same PDP output, fewer hours.',
      headlineValue: money(r.annualSaving),
      headlineUnit: 'saved per year',
      secondary: money(r.monthlySaving) + ' / month',
      lines: [
        { label: 'PDP wages today', value: money(r.currentMonthlyWages) + ' / mo' },
        { label: 'Wages at ' + mult(a.multiplier) + ' throughput', value: money(r.wagesAfter) + ' / mo' },
        { label: 'pdpd subscription (' + count(a.stores) + ' stores × ' + money(a.tierPrice) + ')', value: money(r.pdpdSubscription) + ' / mo' },
        { label: 'pdpd meter (' + count(a.pdpsPublished) + ' PDPs × ' + moneyCents(a.meterRate) + ')', value: money(r.pdpdMeter) + ' / mo', meter: true },
        { label: 'Your total with pdpd', value: money(r.withPdpdMonthly) + ' / mo', total: true }
      ]
    };

    var capacityGain = {
      key: 'capacity',
      label: 'Capacity gain',
      claim: 'Same team, same cost, ' + mult(a.multiplier) + ' the pages.',
      headlineValue: count(r.extraPdpsPerMonth),
      headlineUnit: 'more PDPs per month — the pages you were never going to get to',
      secondary: moneyCents(r.costPerPdpBefore) + ' → ' + moneyCents(r.costPerPdpAfter) + ' per PDP',
      lines: [
        { label: 'PDPs today', value: count(a.pdpsPublished) + ' / mo' },
        { label: 'PDPs with pdpd (' + mult(a.multiplier) + ')', value: count(r.pdpdMonthlyOutput) + ' / mo' },
        { label: 'Extra PDPs your team never had time for', value: count(r.extraPdpsPerMonth) + ' / mo', total: true },
        { label: 'Cost per PDP before', value: moneyCents(r.costPerPdpBefore) },
        { label: 'Cost per PDP after', value: moneyCents(r.costPerPdpAfter) }
      ]
    };

    // The meter-is-invisible line — shown on purpose, even at $77 (§2.2 note).
    var meterNote = 'The meter is ' + pct(r.meterShareOfManualWages) + ' of your PDP wage bill — ' +
      money(r.pdpdMeter) + ' a month. Usage-based, and it stays that small.';

    return {
      inputs: a,
      raw: r,
      framing: a.framing, // which framing is the headline
      framings: { cost: costAvoidance, capacity: capacityGain },
      headlineFraming: a.framing === 'cost' ? costAvoidance : capacityGain,
      meterNote: meterNote,
      // Placeholder-pricing disclosure — pricing is configurable, never decided (M8 rule).
      pricingIsPlaceholder: true,
      pricingNote: 'Pricing shown is a placeholder, not final: ' + money(a.tierPrice) +
        ' per store / month and ' + moneyCents(a.meterRate) + ' per published PDP. Edit both to your quote.',
      assumptions: [
        WEEKS_PER_MONTH + ' weeks per month.',
        'Hourly cost is fully-loaded (wages, taxes, benefits, overhead) — not salary.',
        'Productivity multiplier is ' + mult(a.multiplier) + ', your input. pdpd measures its own users’ ' +
          'hours against pages published, so this estimate will be replaced by an observed median.',
        'Every figure above is your own number or arithmetic on it. Nothing here is a projected revenue or conversion gain.'
      ]
    };
  }

  // --- shareable URL state (PLAN §5: "Shareable state in the URL") -----------
  var FIELDS = ['people', 'hoursPerWeek', 'hourlyCost', 'stores', 'pdpsPublished', 'multiplier', 'tierPrice', 'meterRate'];

  function encodeState(inputs) {
    var a = withDefaults(inputs);
    var parts = [];
    FIELDS.forEach(function (k) { parts.push(k + '=' + encodeURIComponent(a[k])); });
    parts.push('framing=' + encodeURIComponent(a.framing));
    return parts.join('&');
  }

  function decodeState(query) {
    var out = {};
    if (!query) return out;
    query = query.replace(/^[?#]/, '');
    query.split('&').forEach(function (pair) {
      if (!pair) return;
      var idx = pair.indexOf('=');
      var k = idx >= 0 ? pair.slice(0, idx) : pair;
      var v = idx >= 0 ? decodeURIComponent(pair.slice(idx + 1)) : '';
      if (k === 'framing') { if (v === 'cost' || v === 'capacity') out.framing = v; return; }
      if (FIELDS.indexOf(k) >= 0) { var n = parseFloat(v); if (!isNaN(n)) out[k] = n; }
    });
    return out;
  }

  var api = {
    DEFAULTS: DEFAULTS,
    WEEKS_PER_MONTH: WEEKS_PER_MONTH,
    FIELDS: FIELDS,
    withDefaults: withDefaults,
    computeRoi: computeRoi,
    buildViewModel: buildViewModel,
    encodeState: encodeState,
    decodeState: decodeState,
    fmt: { money: money, moneyCents: moneyCents, count: count, pct: pct, mult: mult }
  };

  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  root.RoiCalc = api;
})(typeof window !== 'undefined' ? window : this);
