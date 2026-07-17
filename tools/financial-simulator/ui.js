/*
 * ui.js — inputs, grid, charts, headline, scenario I/O for the pdpd simulator.
 * Holds NO model logic: it reads window.Engine (engine.js) and renders results.
 *
 * Over file:// the browser cannot fetch scenarios/*.json (blocked), so DEFAULTS
 * below MIRROR scenarios/base.json and are the working default. Keep them in sync
 * with base.json (node uses base.json; the browser uses DEFAULTS). Any scenario
 * JSON can still be loaded via the "Load scenario" file picker, and "Save
 * scenario" downloads a JSON you drop into scenarios/.
 */
(function () {
  'use strict';
  var Engine = window.Engine;
  var LS_KEY = 'pdpd_sim_assumptions_v1';

  // --- DEFAULTS: mirror of scenarios/base.json ------------------------------
  var DEFAULTS = {
    start_free: 500, start_t1: 20, start_t2: 10, start_t3: 2,
    signups_m1: 300, growth_by_year: [0.06, 0.04, 0.03, 0.02, 0.01],
    conv_rate: 0.05, tier_mix: [0.5, 0.3, 0.2], trial_start_rate: 0.08, trial_conv: 0.30,
    churn_t1: 0.05, churn_t2: 0.04, churn_t3: 0.03, churn_free: 0.03, downgrade_share: 0.40,
    price_t1: 10, price_t2: 25, price_t3: 150,
    rate_t1: 0.01, rate_t2: 0.01, rate_t3: 0.005, t3_allotment: 5000,
    prebuy_discount: 0.25, prebuy_share: 0.25,
    bundle_discount_curve: null,
    rebate_table: [
      { credits: 10000, pct: 0.10 }, { credits: 100000, pct: 0.15 },
      { credits: 500000, pct: 0.25 }, { credits: 1000000, pct: 0.75 }
    ],
    breakage_rate: 0,
    bulk_runs: { t1: 2, t2: 3, t3: 4 }, avg_pdps_per_run: { t1: 200, t2: 800, t3: 3000 },
    skip_rate: 0.20, edits_per_free_store: 20, edits_per_paid_store: 50,
    cost_per_edit: 0.002, cost_per_bulk_pdp: 0.001,
    judge_tier1_cost: 0.0, judge_model_cost: 0.004, escalation_rate: 0.20,
    hosting_base: 500, hosting_per_sub: 0.05, storage_per_version: 0.000002,
    app_store_on: true, app_store_pct: 0.15, app_store_threshold: 1000000,
    processing_pct: 0.029, processing_per_invoice: 0.30,
    payroll_milestones: [
      { threshold: 0, role: 'Founder', salary: 120000 },
      { threshold: 100, role: 'Engineer', salary: 160000 },
      { threshold: 300, role: 'Support', salary: 70000 },
      { threshold: 750, role: 'Second Engineer', salary: 160000 },
      { threshold: 1500, role: 'Growth/Marketing', salary: 120000 }
    ],
    loading_factor: 1.25, sm_by_year: [5000, 10000, 20000, 30000, 40000], ga_pct: 0.10
  };

  var BLEND = 'Blended average — folds the remediation burst into steady state (PLAN §3.5). Not a steady-state rate.';

  // --- input schema ---------------------------------------------------------
  // kind: pct (0-1 shown as %), money, int, num.  prov: ruled | guessed.
  var SCHEMA = [
    { group: 'Starting position', open: true, fields: [
      { key: 'start_free', label: 'Free subs @ month 0', kind: 'int', prov: 'guessed' },
      { key: 'start_t1', label: 'T1 subs @ month 0', kind: 'int', prov: 'guessed' },
      { key: 'start_t2', label: 'T2 subs @ month 0', kind: 'int', prov: 'guessed' },
      { key: 'start_t3', label: 'T3 subs @ month 0', kind: 'int', prov: 'guessed' }
    ]},
    { group: 'Growth', open: true, fields: [
      { key: 'signups_m1', label: 'New free signups, month 1', kind: 'int', prov: 'guessed' },
      { key: 'growth_by_year', label: 'Monthly growth %, per year (Y1–Y5)', kind: 'pctarray', prov: 'guessed',
        note: 'Overridable per year so growth can decay instead of compounding to absurdity.' }
    ]},
    { group: 'Funnel', open: true, fields: [
      { key: 'conv_rate', label: 'Free→paid monthly conversion', kind: 'pct', prov: 'guessed' },
      { key: 'tier_mix', label: 'Tier mix (T1/T2/T3, sums to 100%)', kind: 'mix', prov: 'guessed',
        note: 'The one knob to ground in research (§7). Per-tier conversion = this × the rate above.' },
      { key: 'trial_start_rate', label: 'Trial start rate (% of NEVER-TRIALED free/mo)', kind: 'pct', prov: 'guessed',
        note: 'Trial is once per account forever — only the never-trialed pool is eligible.' },
      { key: 'trial_conv', label: 'Trial→paid conversion', kind: 'pct', prov: 'guessed' }
    ]},
    { group: 'Retention', fields: [
      { key: 'churn_t1', label: 'Monthly churn — T1', kind: 'pct', prov: 'guessed' },
      { key: 'churn_t2', label: 'Monthly churn — T2', kind: 'pct', prov: 'guessed' },
      { key: 'churn_t3', label: 'Monthly churn — T3', kind: 'pct', prov: 'guessed' },
      { key: 'churn_free', label: 'Free dormancy %/mo', kind: 'pct', prov: 'guessed' },
      { key: 'downgrade_share', label: 'Downgrade share (paid churn → free vs. exit)', kind: 'pct', prov: 'ruled',
        note: 'Downgraders keep everything, keep costing inference, stay a re-conversion candidate.' }
    ]},
    { group: 'Pricing', fields: [
      { key: 'price_t1', label: 'Price T1 $/store/mo', kind: 'money', prov: 'ruled',
        note: 'PLACEHOLDER ($10) — most likely to get quoted as decided. This tool exists to replace it.' },
      { key: 'price_t2', label: 'Price T2 $/store/mo', kind: 'money', prov: 'ruled', note: 'PLACEHOLDER ($25).' },
      { key: 'price_t3', label: 'Price T3 $/store/mo', kind: 'money', prov: 'ruled', note: 'PLACEHOLDER ($150).' },
      { key: 'rate_t1', label: 'Meter rate T1 $/PDP', kind: 'money4', prov: 'ruled' },
      { key: 'rate_t2', label: 'Meter rate T2 $/PDP', kind: 'money4', prov: 'ruled' },
      { key: 'rate_t3', label: 'Meter rate T3 $/PDP', kind: 'money4', prov: 'ruled' },
      { key: 't3_allotment', label: 'T3 credit allotment (PDPs/mo included)', kind: 'int', prov: 'guessed',
        note: 'Volume inside earns nothing incremental and still costs AI — a revenue suppressor.' },
      { key: 'prebuy_discount', label: 'Pre-buy discount (bundle floor)', kind: 'pct', prov: 'ruled' },
      { key: 'prebuy_share', label: 'Pre-buy share of volume', kind: 'pct', prov: 'guessed' }
    ]},
    { group: 'Volume & rebates [R4/R5]', fields: [
      { key: 'rebate_table', label: 'Usage rebate table (credits/mo → % back)', kind: 'rebate', prov: 'guessed',
        note: 'A liability, not a deduction: returned credits are future volume that bills at $0. The 75% tier is a deliberate stress test.' },
      { key: 'breakage_rate', label: 'Breakage %/mo (credits that evaporate)', kind: 'pct', prov: 'ruled',
        note: 'Credits never expire — RULED 0. Any positive value assumes customers forget money we owe them.' }
    ]},
    { group: 'Usage (blended averages)', fields: [
      { key: 'bulk_runs', label: 'Bulk runs per store/mo (T1/T2/T3)', kind: 'tiertriple', prov: 'guessed', note: BLEND },
      { key: 'avg_pdps_per_run', label: 'Avg PDPs per run (T1/T2/T3)', kind: 'tiertriple', prov: 'guessed', note: BLEND },
      { key: 'skip_rate', label: 'Skip rate % (attempted but not published)', kind: 'pct', prov: 'guessed',
        note: 'The gap between attempted (we pay AI) and published (we bill) — this is Q37.' },
      { key: 'edits_per_free_store', label: 'Single edits / free store / mo', kind: 'num', prov: 'guessed' },
      { key: 'edits_per_paid_store', label: 'Single edits / paid store / mo', kind: 'num', prov: 'guessed' }
    ]},
    { group: 'AI cost', fields: [
      { key: 'cost_per_edit', label: '$ per single edit (incl. judge)', kind: 'money4', prov: 'guessed' },
      { key: 'cost_per_bulk_pdp', label: '$ per bulk PDP published', kind: 'money4', prov: 'guessed',
        note: 'The number that decides whether the whale survives the 75% rebate.' },
      { key: 'judge_tier1_cost', label: '$ judge tier-1 (deterministic, ≈0)', kind: 'money4', prov: 'ruled' },
      { key: 'judge_model_cost', label: '$ judge model call (on escalation)', kind: 'money4', prov: 'guessed' },
      { key: 'escalation_rate', label: 'Escalation rate (share tier-1 hands up)', kind: 'pct', prov: 'guessed',
        note: 'Default 0.2 and one of the model\'s biggest guesses — decides if Q37 is a rounding error or a real expense.' }
    ]},
    { group: 'Infrastructure', fields: [
      { key: 'hosting_base', label: 'Hosting base $/mo', kind: 'money', prov: 'guessed' },
      { key: 'hosting_per_sub', label: 'Hosting $/subscriber/mo (free incl.)', kind: 'money4', prov: 'guessed' },
      { key: 'storage_per_version', label: 'Storage $/stored version/mo', kind: 'money6', prov: 'guessed',
        note: 'The only expense that never decreases — every published version kept forever, churned or not.' }
    ]},
    { group: 'Deductions', fields: [
      { key: 'app_store_on', label: 'App-store revenue share ON', kind: 'bool', prov: 'guessed' },
      { key: 'app_store_pct', label: 'App-store rev share %', kind: 'pct', prov: 'guessed' },
      { key: 'app_store_threshold', label: 'Rev-share threshold ($/yr — cliff)', kind: 'money', prov: 'guessed',
        note: 'Shopify: 0% on first $1M/yr, then 15%. A cliff at $1M.' },
      { key: 'processing_pct', label: 'Payment processing %', kind: 'pct', prov: 'guessed' },
      { key: 'processing_per_invoice', label: 'Processing $/invoice', kind: 'money', prov: 'guessed' }
    ]},
    { group: 'Opex', fields: [
      { key: 'payroll_milestones', label: 'Payroll milestones (paid-subs ≥ → role → salary)', kind: 'payroll', prov: 'ruled',
        note: 'Keyed to paid-subscriber count; ratchets (never un-hires when subs dip).' },
      { key: 'loading_factor', label: 'Payroll loading factor', kind: 'num', prov: 'guessed' },
      { key: 'sm_by_year', label: 'S&M $/mo, per year (Y1–Y5)', kind: 'moneyarray', prov: 'guessed',
        note: 'Does NOT drive signups (entered directly). Drives the CAC sanity checks in the grid memo.' },
      { key: 'ga_pct', label: 'G&A % of (payroll + S&M)', kind: 'pct', prov: 'guessed' }
    ]}
  ];

  // --- state ----------------------------------------------------------------
  var state = load();
  var openGroups = {}; // group->collapsed state for the grid

  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function load() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      if (raw) return Engine.deepMerge(DEFAULTS, JSON.parse(raw));
    } catch (e) {}
    return clone(DEFAULTS);
  }
  function persist() { try { localStorage.setItem(LS_KEY, JSON.stringify(state)); } catch (e) {} }

  // --- formatting -----------------------------------------------------------
  function fMoney(n, dp) {
    if (n === null || n === undefined || isNaN(n)) return '—';
    var neg = n < 0, a = Math.abs(n);
    var s;
    if (a >= 1000) s = Math.round(a).toLocaleString('en-US');
    else s = a.toFixed(dp === undefined ? 0 : dp);
    return (neg ? '-$' : '$') + s;
  }
  function fInt(n) { return (n === null || isNaN(n)) ? '—' : Math.round(n).toLocaleString('en-US'); }
  function fPct(n) { return (n === null || n === undefined || isNaN(n)) ? '—' : (n * 100).toFixed(1) + '%'; }

  // ==========================================================================
  // INPUTS
  // ==========================================================================
  function provChip(p) {
    return '<span class="prov ' + p + '">' + p + '</span>';
  }
  function num(v) { var x = parseFloat(v); return isNaN(x) ? 0 : x; }

  function buildInputs() {
    var host = document.getElementById('inputs');
    host.innerHTML = '';
    SCHEMA.forEach(function (g) {
      var det = document.createElement('details');
      det.className = 'group';
      if (g.open) det.open = true;
      var sum = document.createElement('summary');
      sum.textContent = g.group;
      det.appendChild(sum);
      g.fields.forEach(function (f) { det.appendChild(renderField(f)); });
      host.appendChild(det);
    });
  }

  function fieldShell(f, controlHtml) {
    var wrap = document.createElement('div');
    wrap.className = 'field';
    var lab = document.createElement('label');
    lab.innerHTML = f.label + ' ' + provChip(f.prov) +
      (f.note ? '<span class="note">' + f.note + '</span>' : '');
    wrap.appendChild(lab);
    var ctrl = document.createElement('div');
    ctrl.innerHTML = controlHtml;
    wrap.appendChild(ctrl);
    return { wrap: wrap, ctrl: ctrl };
  }

  function stepFor(kind) {
    return kind === 'pct' ? '0.001' : kind === 'money4' ? '0.0001' :
      kind === 'money6' ? '0.000001' : kind === 'int' ? '1' : 'any';
  }
  function toDisplay(kind, v) { return kind === 'pct' ? (v * 100) : v; }
  function fromDisplay(kind, v) { return kind === 'pct' ? (num(v) / 100) : num(v); }

  function renderField(f) {
    var v = state[f.key];
    // simple scalar
    if (['int', 'num', 'money', 'money4', 'money6', 'pct'].indexOf(f.kind) >= 0) {
      var s = fieldShell(f, '<input type="number" step="' + stepFor(f.kind) + '" value="' + toDisplay(f.kind, v) + '">');
      var inp = s.ctrl.querySelector('input');
      inp.addEventListener('input', function () { state[f.key] = fromDisplay(f.kind, inp.value); recompute(); });
      return s.wrap;
    }
    if (f.kind === 'bool') {
      var sb = fieldShell(f, '<input type="checkbox" ' + (v ? 'checked' : '') + '>');
      var cb = sb.ctrl.querySelector('input');
      cb.addEventListener('change', function () { state[f.key] = cb.checked; recompute(); });
      return sb.wrap;
    }
    // arrays / composites take the full width
    var wrap = document.createElement('div');
    wrap.className = 'field';
    wrap.style.gridTemplateColumns = '1fr';
    var lab = document.createElement('label');
    lab.innerHTML = f.label + ' ' + provChip(f.prov) + (f.note ? '<span class="note">' + f.note + '</span>' : '');
    wrap.appendChild(lab);
    var box = document.createElement('div');
    wrap.appendChild(box);

    if (f.kind === 'pctarray' || f.kind === 'moneyarray') {
      var arr = v; var isPct = f.kind === 'pctarray';
      var grid = document.createElement('div'); grid.className = 'subgrid';
      grid.style.gridTemplateColumns = 'repeat(5,1fr)';
      arr.forEach(function (x, i) {
        var inp = document.createElement('input');
        inp.type = 'number'; inp.step = isPct ? '0.001' : '100';
        inp.value = isPct ? x * 100 : x;
        inp.addEventListener('input', function () { arr[i] = isPct ? num(inp.value) / 100 : num(inp.value); recompute(); });
        grid.appendChild(inp);
      });
      box.appendChild(grid);
      return wrap;
    }
    if (f.kind === 'mix') {
      var mix = v;
      var grid2 = document.createElement('div'); grid2.className = 'subgrid';
      ['T1', 'T2', 'T3'].forEach(function (h, i) {
        var col = document.createElement('div');
        col.innerHTML = '<div class="col-h">' + h + '</div>';
        var inp = document.createElement('input');
        inp.type = 'number'; inp.step = '0.01'; inp.value = mix[i] * 100;
        inp.addEventListener('input', function () { mix[i] = num(inp.value) / 100; updateMixSum(); recompute(); });
        col.appendChild(inp); grid2.appendChild(col);
      });
      box.appendChild(grid2);
      var sumEl = document.createElement('div'); sumEl.id = 'mix-sum'; box.appendChild(sumEl);
      wrap._updateSum = function () {
        var t = (mix[0] + mix[1] + mix[2]) * 100;
        sumEl.className = Math.abs(t - 100) < 0.01 ? 'sum-ok' : 'sum-bad';
        sumEl.textContent = 'sum = ' + t.toFixed(1) + '%' + (Math.abs(t - 100) < 0.01 ? '' : '  (should be 100)');
      };
      window._mixWrap = wrap; wrap._updateSum();
      return wrap;
    }
    if (f.kind === 'tiertriple') {
      var obj = v;
      var grid3 = document.createElement('div'); grid3.className = 'subgrid';
      ['t1', 't2', 't3'].forEach(function (k) {
        var col = document.createElement('div');
        col.innerHTML = '<div class="col-h">' + k.toUpperCase() + '</div>';
        var inp = document.createElement('input');
        inp.type = 'number'; inp.step = 'any'; inp.value = obj[k];
        inp.addEventListener('input', function () { obj[k] = num(inp.value); recompute(); });
        col.appendChild(inp); grid3.appendChild(col);
      });
      box.appendChild(grid3);
      return wrap;
    }
    if (f.kind === 'rebate') {
      box.appendChild(rebateTable(v));
      return wrap;
    }
    if (f.kind === 'payroll') {
      box.appendChild(payrollTable(v));
      return wrap;
    }
    return wrap;
  }

  function updateMixSum() { if (window._mixWrap && window._mixWrap._updateSum) window._mixWrap._updateSum(); }

  function rebateTable(rows) {
    var t = document.createElement('table'); t.className = 'minitable';
    t.innerHTML = '<thead><tr><th>Credits/mo ≥</th><th>Rebate %</th><th></th></tr></thead>';
    var tb = document.createElement('tbody');
    function draw() {
      tb.innerHTML = '';
      rows.forEach(function (r, i) {
        var tr = document.createElement('tr');
        tr.innerHTML = '<td><input type="number" step="1000" value="' + r.credits + '"></td>' +
          '<td><input type="number" step="0.01" value="' + (r.pct * 100) + '"></td>' +
          '<td><button class="rowbtn">✕</button></td>';
        var ins = tr.querySelectorAll('input');
        ins[0].addEventListener('input', function () { r.credits = num(ins[0].value); recompute(); });
        ins[1].addEventListener('input', function () { r.pct = num(ins[1].value) / 100; recompute(); });
        tr.querySelector('button').addEventListener('click', function () { rows.splice(i, 1); draw(); recompute(); });
        tb.appendChild(tr);
      });
      var addtr = document.createElement('tr');
      addtr.innerHTML = '<td colspan="3"><button class="rowbtn">+ row</button></td>';
      addtr.querySelector('button').addEventListener('click', function () { rows.push({ credits: 0, pct: 0 }); draw(); recompute(); });
      tb.appendChild(addtr);
    }
    draw(); t.appendChild(tb); return t;
  }

  function payrollTable(rows) {
    var t = document.createElement('table'); t.className = 'minitable';
    t.innerHTML = '<thead><tr><th>Subs ≥</th><th>Role</th><th>Salary</th><th></th></tr></thead>';
    var tb = document.createElement('tbody');
    function draw() {
      tb.innerHTML = '';
      rows.forEach(function (r, i) {
        var tr = document.createElement('tr');
        tr.innerHTML = '<td><input type="number" step="1" value="' + r.threshold + '"></td>' +
          '<td><input class="role" type="text" value="' + (r.role || '') + '"></td>' +
          '<td><input type="number" step="1000" value="' + r.salary + '"></td>' +
          '<td><button class="rowbtn">✕</button></td>';
        var ins = tr.querySelectorAll('input');
        ins[0].addEventListener('input', function () { r.threshold = num(ins[0].value); recompute(); });
        ins[1].addEventListener('input', function () { r.role = ins[1].value; });
        ins[2].addEventListener('input', function () { r.salary = num(ins[2].value); recompute(); });
        tr.querySelector('button').addEventListener('click', function () { rows.splice(i, 1); draw(); recompute(); });
        tb.appendChild(tr);
      });
      var addtr = document.createElement('tr');
      addtr.innerHTML = '<td colspan="4"><button class="rowbtn">+ role</button></td>';
      addtr.querySelector('button').addEventListener('click', function () { rows.push({ threshold: 0, role: 'New role', salary: 0 }); draw(); recompute(); });
      tb.appendChild(addtr);
    }
    draw(); t.appendChild(tb); return t;
  }

  // ==========================================================================
  // AGGREGATION for grid annual columns
  // ==========================================================================
  var STOCK = ['free_never', 'free_spent', 'free', 'trial', 't1', 't2', 't3', 'paid', 'allSubs',
    'creditBalance', 'creditLiability', 'cumVersions', 'cumEbitda'];
  function buildAnnual(months, year) {
    var rows = months.filter(function (m) { return m.year === year; });
    var out = { year: year, _annual: true };
    if (!rows.length) return out;
    var last = rows[rows.length - 1];
    function sum(k) { return rows.reduce(function (a, m) { return a + m[k]; }, 0); }
    // sums for flows
    ['subRevenue', 'meteredRevenue', 'grossRevenue', 'appStoreFee', 'processing', 'netRevenue',
     'aiFree', 'aiPaidEdits', 'aiBulkBillable', 'aiBulkSkipped', 'aiRebateRedeemed', 'hosting', 'storage',
     'cogs', 'grossProfit', 'payroll', 'sm', 'ga', 'ebitda', 'attempted', 'published', 'skipped',
     'billableVolume', 'creditsEarned', 'creditsRedeemed', 'newFreeSignups', 'newPaid'].forEach(function (k) {
      out[k] = sum(k);
    });
    STOCK.forEach(function (k) { out[k] = last[k]; });
    out.grossMargin = out.netRevenue ? out.grossProfit / out.netRevenue : 0;
    out.ebitdaMargin = out.netRevenue ? out.ebitda / out.netRevenue : 0;
    out.impliedSignupCac = out.newFreeSignups > 0 ? out.sm / out.newFreeSignups : null;
    out.impliedPaidCac = out.newPaid > 0 ? out.sm / out.newPaid : null;
    out.effPerPdp = out.billableVolume > 0 ? out.meteredRevenue / out.billableVolume : 0;
    out.findings = last.findings;
    return out;
  }

  // ==========================================================================
  // GRID
  // ==========================================================================
  var GROUPS = [
    { name: 'Subscribers', rows: [
      { l: 'Free', k: 'free', f: 'int' },
      { l: 'Trial', k: 'trial', f: 'int' },
      { l: 'Tier 1', k: 't1', f: 'int' },
      { l: 'Tier 2', k: 't2', f: 'int' },
      { l: 'Tier 3', k: 't3', f: 'int' },
      { l: 'Total paid', k: 'paid', f: 'int', emph: 1 }
    ]},
    { name: 'Revenue', rows: [
      { l: 'Subscription', k: 'subRevenue', f: 'money' },
      { l: 'Metered', k: 'meteredRevenue', f: 'money' },
      { l: 'Gross revenue', k: 'grossRevenue', f: 'money' },
      { l: '(App-store share)', k: 'appStoreFee', f: 'moneyneg', ind: 1 },
      { l: '(Processing)', k: 'processing', f: 'moneyneg', ind: 1 },
      { l: 'NET REVENUE', k: 'netRevenue', f: 'money', emph: 1 }
    ]},
    { name: 'COGS', rows: [
      { l: 'AI — free tier', k: 'aiFree', f: 'money' },
      { l: 'AI — paid single edits', k: 'aiPaidEdits', f: 'money' },
      { l: 'AI — bulk billable', k: 'aiBulkBillable', f: 'money' },
      { l: 'AI — bulk skipped (Q37)', k: 'aiBulkSkipped', f: 'money' },
      { l: 'AI — rebate redeemed', k: 'aiRebateRedeemed', f: 'money' },
      { l: 'Hosting', k: 'hosting', f: 'money' },
      { l: 'Storage (never decreases)', k: 'storage', f: 'money' },
      { l: 'GROSS PROFIT', k: 'grossProfit', f: 'money', emph: 1 },
      { l: 'Gross margin %', k: 'grossMargin', f: 'pct', emph: 1, flagNeg: 1 }
    ]},
    { name: 'Opex', rows: [
      { l: 'Payroll (loaded)', k: 'payroll', f: 'money' },
      { l: 'S&M', k: 'sm', f: 'money' },
      { l: 'G&A', k: 'ga', f: 'money' },
      { l: 'EBITDA', k: 'ebitda', f: 'money', emph: 1 },
      { l: 'EBITDA margin %', k: 'ebitdaMargin', f: 'pct', emph: 1 }
    ]},
    { name: 'Memo', rows: [
      { l: 'Implied signup CAC', k: 'impliedSignupCac', f: 'money2' },
      { l: 'Implied paid CAC', k: 'impliedPaidCac', f: 'money2' },
      { l: 'PDPs published', k: 'published', f: 'int' },
      { l: 'PDPs skipped', k: 'skipped', f: 'int' },
      { l: 'Effective $/PDP (billable)', k: 'effPerPdp', f: 'money4', flagPriceCost: 1 },
      { l: 'Credit liability ($)', k: 'creditLiability', f: 'money' },
      { l: 'Cumulative EBITDA', k: 'cumEbitda', f: 'money' }
    ]}
  ];

  function fmtCell(f, v) {
    switch (f) {
      case 'int': return fInt(v);
      case 'money': return fMoney(v);
      case 'money2': return fMoney(v, 2);
      case 'money4': return v == null ? '—' : '$' + v.toFixed(4);
      case 'moneyneg': return v ? '(' + fMoney(v) + ')' : fMoney(0);
      case 'pct': return fPct(v);
      default: return v;
    }
  }

  function renderGrid(result) {
    var months = result.months;
    var monthly = months.slice(0, 24);
    var annuals = [1, 2, 3, 4, 5].map(function (y) { return buildAnnual(months, y); });
    var costBulk = state.cost_per_bulk_pdp;

    var t = document.getElementById('grid');
    var html = '';
    // header
    html += '<thead><tr><th class="rowhdr">Month → (M1 = Jul 2026)</th>';
    for (var m = 1; m <= 24; m++) html += '<th>M' + m + '</th>';
    ['Y1', 'Y2', 'Y3', 'Y4', 'Y5'].forEach(function (y, i) {
      html += '<th class="' + (i === 0 ? 'colgroup-annual' : '') + '">' + y + '</th>';
    });
    html += '</tr></thead><tbody>';

    GROUPS.forEach(function (g) {
      var collapsed = openGroups[g.name];
      html += '<tr class="grouphdr" data-group="' + g.name + '"><td class="rowhdr">' +
        (collapsed ? '▸ ' : '▾ ') + g.name + '</td><td colspan="29"></td></tr>';
      if (collapsed) return;
      g.rows.forEach(function (r) {
        html += '<tr class="' + (r.emph ? 'emphasis' : '') + '">';
        html += '<td class="rowhdr ' + (r.ind ? 'indent' : '') + '">' + r.l + '</td>';
        for (var mm = 0; mm < 24; mm++) {
          html += cellHtml(r, monthly[mm], costBulk, false);
        }
        annuals.forEach(function (a, i) {
          html += cellHtml(r, a, costBulk, true, i === 0);
        });
        html += '</tr>';
      });
    });
    html += '</tbody>';
    t.innerHTML = html;

    Array.prototype.forEach.call(t.querySelectorAll('tr.grouphdr'), function (tr) {
      tr.addEventListener('click', function () {
        var g = tr.getAttribute('data-group');
        openGroups[g] = !openGroups[g];
        renderGrid(result);
      });
    });
  }

  function cellHtml(r, rec, costBulk, annual, firstAnnual) {
    if (!rec) return '<td></td>';
    var v = rec[r.k];
    var cls = [];
    if (annual) cls.push('annual');
    if (firstAnnual) cls.push('colgroup-annual');
    var negable = (r.f === 'money' || r.f === 'pct' || r.f === 'money2');
    if (negable && typeof v === 'number' && v < 0) cls.push('neg');
    // findings flags
    if (r.flagNeg && typeof v === 'number' && v < 0 && rec.netRevenue !== 0) cls.push('flag');
    if (r.flagPriceCost && rec.billableVolume > 0 && v < costBulk) cls.push('flag');
    return '<td class="' + cls.join(' ') + '">' + fmtCell(r.f, v) + '</td>';
  }

  // ==========================================================================
  // HEADLINE + FINDINGS
  // ==========================================================================
  function renderHeadline(result) {
    var s = Engine.summarize(result);
    var items = [
      { label: 'Exit ARR (mo 60)', v: fMoney(s.exitArr) },
      { label: 'Paid subs @ exit', v: fInt(s.paidExit) },
      { label: 'Gross margin % (mo 60)', v: fPct(s.grossMargin), neg: s.grossMargin < 0 },
      { label: 'EBITDA breakeven', v: s.breakevenMonth === null ? 'never' : 'month ' + s.breakevenMonth, neg: s.breakevenMonth === null },
      { label: 'Peak cumulative loss', v: fMoney(s.peakCumulativeLoss), neg: s.peakCumulativeLoss > 0 }
    ];
    document.getElementById('headline').innerHTML = items.map(function (it) {
      return '<div class="stat"><div class="label">' + it.label + '</div>' +
        '<div class="value ' + (it.neg ? 'neg' : '') + '">' + it.v + '</div></div>';
    }).join('');

    var f = s.findings;
    var host = document.getElementById('findings');
    var list = [];
    if (f.negativeGrossMargin) list.push('Negative gross margin in at least one month — this scenario loses money on delivery.');
    if (f.priceBelowCost) list.push('Effective price per billable PDP falls below cost_per_bulk_pdp — the meter sells volume below what it costs to produce.');
    if (f.liabilityExceedsRevenue) list.push('Rebate credit liability (' + fMoney(s.maxCreditLiability) + ') exceeds cumulative gross revenue (' + fMoney(s.cumulativeRevenue) + ') — the rebate schedule owes more than the business has ever billed.');
    if (!list.length) {
      host.innerHTML = '<div class="finding ok"><span class="dot"></span>No red-flag findings fired across 60 months.</div>';
    } else {
      host.innerHTML = list.map(function (x) {
        return '<div class="finding"><span class="dot"></span>' + x + '</div>';
      }).join('');
    }
  }

  // ==========================================================================
  // CHARTS (hand-rolled inline SVG)
  // ==========================================================================
  var W = 520, H = 190, PAD = { l: 46, r: 12, t: 10, b: 20 };
  function px(v, min, max, lo, hi) { if (max === min) return (lo + hi) / 2; return lo + (v - min) / (max - min) * (hi - lo); }
  function svgOpen(w, h) { return '<svg viewBox="0 0 ' + w + ' ' + h + '" width="100%" preserveAspectRatio="xMidYMid meet" role="img">'; }
  function niceMax(v) { if (v <= 0) return 1; var p = Math.pow(10, Math.floor(Math.log10(v))); var n = v / p; var m = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10; return m * p; }
  function moneyShort(v) {
    var a = Math.abs(v);
    if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e7 ? 0 : 1) + 'M';
    if (a >= 1e3) return (v / 1e3).toFixed(0) + 'k';
    return '' + Math.round(v);
  }

  function axesY(min, max, x0, x1, y0, y1, fmt) {
    var s = '';
    for (var i = 0; i <= 4; i++) {
      var val = min + (max - min) * i / 4;
      var y = px(val, min, max, y1, y0);
      s += '<line class="grid-line" x1="' + x0 + '" y1="' + y + '" x2="' + x1 + '" y2="' + y + '"/>';
      s += '<text class="tick" x="' + (x0 - 4) + '" y="' + (y + 3) + '" text-anchor="end">' + fmt(val) + '</text>';
    }
    return s;
  }
  function axisX(x0, x1, y1) {
    var s = '<line class="axis-line" x1="' + x0 + '" y1="' + y1 + '" x2="' + x1 + '" y2="' + y1 + '"/>';
    [1, 12, 24, 36, 48, 60].forEach(function (mo) {
      var x = px(mo, 1, 60, x0, x1);
      s += '<text class="tick" x="' + x + '" y="' + (y1 + 13) + '" text-anchor="middle">M' + mo + '</text>';
    });
    return s;
  }

  function chartSubs(months) {
    var keys = [['free', 'Free', 's1'], ['trial', 'Trial', 's2'], ['t1', 'T1', 's3'], ['t2', 'T2', 's4'], ['t3', 'T3', 's5']];
    var x0 = PAD.l, x1 = W - PAD.r, y0 = PAD.t, y1 = H - PAD.b;
    var totals = months.map(function (m) { return m.free + m.trial + m.t1 + m.t2 + m.t3; });
    var max = niceMax(Math.max.apply(null, totals) || 1);
    var cum = months.map(function () { return 0; });
    var s = svgOpen(W, H);
    s += axesY(0, max, x0, x1, y0, y1, function (v) { return moneyShort(v); });
    keys.forEach(function (kk) {
      var pts = [], back = [];
      months.forEach(function (m, i) {
        var lo = cum[i], hi = cum[i] + m[kk[0]];
        var x = px(i + 1, 1, 60, x0, x1);
        pts.push(x + ',' + px(hi, 0, max, y1, y0));
        back.push(x + ',' + px(lo, 0, max, y1, y0));
        cum[i] = hi;
      });
      back.reverse();
      s += '<polygon points="' + pts.concat(back).join(' ') + '" fill="var(--' + kk[2] + ')" fill-opacity="0.85" stroke="var(--surface)" stroke-width="0.5"/>';
    });
    s += axisX(x0, x1, y1) + '</svg>';
    document.getElementById('chart-subs').innerHTML = s;
    document.getElementById('legend-subs').innerHTML = keys.map(function (kk) {
      return '<span class="k"><span class="sw" style="background:var(--' + kk[2] + ')"></span>' + kk[1] + '</span>';
    }).join('');
  }

  function chartRevExp(months) {
    var x0 = PAD.l, x1 = W - PAD.r, y0 = PAD.t, y1 = H - PAD.b;
    var rev = months.map(function (m) { return m.netRevenue; });
    var exp = months.map(function (m) { return m.netRevenue - m.ebitda; }); // COGS + opex
    var max = niceMax(Math.max(Math.max.apply(null, rev), Math.max.apply(null, exp)) || 1);
    var s = svgOpen(W, H);
    s += axesY(0, max, x0, x1, y0, y1, function (v) { return '$' + moneyShort(v); });
    function line(arr, color) {
      var d = arr.map(function (v, i) { return (i ? 'L' : 'M') + px(i + 1, 1, 60, x0, x1) + ' ' + px(v, 0, max, y1, y0); }).join(' ');
      return '<path d="' + d + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
    }
    s += line(exp, 'var(--s-exp)') + line(rev, 'var(--s-rev)');
    s += axisX(x0, x1, y1) + '</svg>';
    document.getElementById('chart-rev').innerHTML = s;
    document.getElementById('legend-rev').innerHTML =
      '<span class="k"><span class="sw" style="background:var(--s-rev)"></span>Net revenue</span>' +
      '<span class="k"><span class="sw" style="background:var(--s-exp)"></span>Total expense (COGS + opex)</span>';
  }

  function chartMargin(months) {
    var x0 = PAD.l, x1 = W - PAD.r, y0 = PAD.t, y1 = H - PAD.b;
    var gm = months.map(function (m) { return m.netRevenue !== 0 ? m.grossMargin : 0; });
    var lo = Math.min(0, Math.min.apply(null, gm));
    var hi = Math.max.apply(null, gm);
    lo = Math.floor(lo * 10) / 10; hi = Math.ceil(hi * 10) / 10; if (hi === lo) hi = lo + 0.1;
    var s = svgOpen(W, H);
    s += axesY(lo, hi, x0, x1, y0, y1, function (v) { return (v * 100).toFixed(0) + '%'; });
    if (lo < 0) { var yz = px(0, lo, hi, y1, y0); s += '<line class="zero-line" x1="' + x0 + '" y1="' + yz + '" x2="' + x1 + '" y2="' + yz + '"/>'; }
    var d = gm.map(function (v, i) { return (i ? 'L' : 'M') + px(i + 1, 1, 60, x0, x1) + ' ' + px(v, lo, hi, y1, y0); }).join(' ');
    s += '<path d="' + d + '" fill="none" stroke="var(--s1)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
    s += axisX(x0, x1, y1) + '</svg>';
    document.getElementById('chart-margin').innerHTML = s;
  }

  // ==========================================================================
  // RECOMPUTE
  // ==========================================================================
  var last;
  function recompute() {
    persist();
    last = Engine.runModel(state);
    renderHeadline(last);
    renderGrid(last);
    chartSubs(last.months);
    chartRevExp(last.months);
    chartMargin(last.months);
  }

  // ==========================================================================
  // SCENARIO I/O + toolbar
  // ==========================================================================
  function download(name, text, type) {
    var blob = new Blob([text], { type: type || 'application/json' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 500);
  }

  function exportCsv() {
    var months = last.months;
    var annuals = [1, 2, 3, 4, 5].map(function (y) { return buildAnnual(months, y); });
    var cols = months.slice(0, 24).concat(annuals);
    var head = ['Line'].concat(months.slice(0, 24).map(function (m) { return 'M' + m.month; }))
      .concat(['Y1', 'Y2', 'Y3', 'Y4', 'Y5']);
    var lines = [head.join(',')];
    GROUPS.forEach(function (g) {
      lines.push('"' + g.name.toUpperCase() + '"');
      g.rows.forEach(function (r) {
        var cells = ['"' + r.l.replace(/"/g, '') + '"'];
        cols.forEach(function (rec) {
          var v = rec[r.k];
          cells.push(v == null ? '' : (typeof v === 'number' ? v : v));
        });
        lines.push(cells.join(','));
      });
    });
    download('pdpd-grid.csv', lines.join('\n'), 'text/csv');
  }

  function wireToolbar() {
    document.getElementById('btn-reset').addEventListener('click', function () {
      if (!confirm('Reset all inputs to base placeholder defaults?')) return;
      state = clone(DEFAULTS); persist(); buildInputs(); recompute();
      document.getElementById('scenario-name').textContent = 'base (placeholders)';
    });
    document.getElementById('btn-save').addEventListener('click', function () {
      download('scenario.json', JSON.stringify(state, null, 2));
    });
    document.getElementById('btn-csv').addEventListener('click', exportCsv);
    document.getElementById('btn-print').addEventListener('click', function () { window.print(); });
    document.getElementById('file-load').addEventListener('change', function (e) {
      var file = e.target.files[0]; if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        try {
          var loaded = JSON.parse(reader.result);
          state = Engine.deepMerge(DEFAULTS, loaded);
          persist(); buildInputs(); recompute();
          document.getElementById('scenario-name').textContent = file.name;
        } catch (err) { alert('Could not parse scenario JSON: ' + err.message); }
      };
      reader.readAsText(file);
      e.target.value = '';
    });
    document.getElementById('btn-theme').addEventListener('click', function () {
      var cur = document.documentElement.getAttribute('data-theme');
      var next = cur === 'dark' ? 'light' : cur === 'light' ? 'dark' :
        (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'light' : 'dark');
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('pdpd_sim_theme', next); } catch (e) {}
    });
    var savedTheme = null; try { savedTheme = localStorage.getItem('pdpd_sim_theme'); } catch (e) {}
    if (savedTheme) document.documentElement.setAttribute('data-theme', savedTheme);
  }

  // --- boot ---
  buildInputs();
  wireToolbar();
  recompute();
})();
