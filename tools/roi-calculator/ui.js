/*
 * ui.js — DOM wiring for the pdpd ROI calculator. No dependencies.
 *
 * It reads the input elements, calls RoiCalc.buildViewModel (the single source of the
 * numbers AND the displayed copy), paints the DOM from that model, and keeps the URL in
 * sync so a configured page is a shareable leave-behind (PLAN §5). It authors no prose
 * of its own — every merchant-facing string comes from calc.js or the static index.html.
 */
(function () {
  'use strict';
  var RoiCalc = window.RoiCalc;

  var el = {
    people: document.getElementById('in-people'),
    hours: document.getElementById('in-hours'),
    cost: document.getElementById('in-cost'),
    stores: document.getElementById('in-stores'),
    pdps: document.getElementById('in-pdps'),
    mult: document.getElementById('in-mult'),
    multVal: document.getElementById('mult-val'),
    tier: document.getElementById('in-tier'),
    meter: document.getElementById('in-meter'),
    tabCapacity: document.getElementById('tab-capacity'),
    tabCost: document.getElementById('tab-cost'),
    hlClaim: document.getElementById('hl-claim'),
    hlBig: document.getElementById('hl-big'),
    hlUnit: document.getElementById('hl-unit'),
    hlSecondary: document.getElementById('hl-secondary'),
    bdTitle: document.getElementById('bd-title'),
    bdBody: document.getElementById('bd-body'),
    noteMeter: document.getElementById('note-meter'),
    notePricing: document.getElementById('note-pricing'),
    assumptions: document.getElementById('assumptions'),
    share: document.getElementById('btn-share'),
    print: document.getElementById('btn-print'),
    reset: document.getElementById('btn-reset'),
    copied: document.getElementById('copied')
  };

  var framing = RoiCalc.DEFAULTS.framing;

  function readInputs() {
    return {
      people: el.people.value,
      hoursPerWeek: el.hours.value,
      hourlyCost: el.cost.value,
      stores: el.stores.value,
      pdpsPublished: el.pdps.value,
      multiplier: el.mult.value,
      tierPrice: el.tier.value,
      meterRate: el.meter.value,
      framing: framing
    };
  }

  function writeInputs(inputs) {
    var a = RoiCalc.withDefaults(inputs);
    el.people.value = a.people;
    el.hours.value = a.hoursPerWeek;
    el.cost.value = a.hourlyCost;
    el.stores.value = a.stores;
    el.pdps.value = a.pdpsPublished;
    el.mult.value = a.multiplier;
    el.tier.value = a.tierPrice;
    el.meter.value = a.meterRate;
    framing = a.framing;
  }

  function paint() {
    var inputs = readInputs();
    var vm = RoiCalc.buildViewModel(inputs);
    var hl = vm.headlineFraming;

    el.multVal.textContent = RoiCalc.fmt.mult(vm.inputs.multiplier);

    el.tabCapacity.classList.toggle('active', framing === 'capacity');
    el.tabCost.classList.toggle('active', framing === 'cost');
    el.tabCapacity.setAttribute('aria-selected', framing === 'capacity');
    el.tabCost.setAttribute('aria-selected', framing === 'cost');

    el.hlClaim.textContent = hl.claim;
    el.hlBig.textContent = hl.headlineValue;
    el.hlUnit.textContent = hl.headlineUnit;
    el.hlSecondary.textContent = hl.secondary;

    el.bdTitle.textContent = hl.label;
    el.bdBody.innerHTML = '';
    hl.lines.forEach(function (line) {
      var tr = document.createElement('tr');
      if (line.total) tr.className = 'total';
      if (line.meter) tr.className = (tr.className ? tr.className + ' ' : '') + 'meter';
      var td1 = document.createElement('td');
      td1.textContent = line.label;
      var td2 = document.createElement('td');
      td2.className = 'value';
      td2.textContent = line.value;
      tr.appendChild(td1);
      tr.appendChild(td2);
      el.bdBody.appendChild(tr);
    });

    el.noteMeter.textContent = vm.meterNote;
    el.notePricing.textContent = vm.pricingNote;

    el.assumptions.innerHTML = '';
    vm.assumptions.forEach(function (a) {
      var li = document.createElement('li');
      li.textContent = a;
      el.assumptions.appendChild(li);
    });

    syncUrl(inputs);
  }

  function syncUrl(inputs) {
    if (typeof history === 'undefined' || !history.replaceState) return;
    var q = RoiCalc.encodeState(inputs);
    try { history.replaceState(null, '', '?' + q); } catch (e) { /* file:// may reject */ }
  }

  // wire inputs
  ['people', 'hours', 'cost', 'stores', 'pdps', 'mult', 'tier', 'meter'].forEach(function (k) {
    el[k].addEventListener('input', paint);
  });
  el.tabCapacity.addEventListener('click', function () { framing = 'capacity'; paint(); });
  el.tabCost.addEventListener('click', function () { framing = 'cost'; paint(); });

  el.share.addEventListener('click', function () {
    var url = location.href;
    var done = function () { el.copied.hidden = false; setTimeout(function () { el.copied.hidden = true; }, 2000); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(done, done);
    } else { done(); }
  });
  el.print.addEventListener('click', function () { window.print(); });
  el.reset.addEventListener('click', function () {
    framing = RoiCalc.DEFAULTS.framing;
    writeInputs({});
    paint();
  });

  // initial state — from the URL if present, else the worked-case defaults.
  var fromUrl = RoiCalc.decodeState(location.search || location.hash);
  writeInputs(fromUrl);
  if (fromUrl.framing) framing = fromUrl.framing;
  paint();
})();
