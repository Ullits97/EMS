// Browser port of the besscalc Python engine (bess-calc/engine/src/besscalc).
// Mirrors simulate.py, economics.py, sensitivity.py, degradation.py, prices.py,
// provenance.py (data-quality line), texts.py, components/ and dispatch/ step for
// step, including the float32 planner of the price-optimized strategy and numpy's
// pairwise summation, so results match to the last bits in practice.
// Parity with the Python engine is enforced by engine/tests/test_standalone_parity.py.
(function (root) {
  "use strict";

  class EnergyBalanceError extends Error {}

  const fround = Math.fround;

  // ---- Python/numpy float semantics ------------------------------------------------

  // Python's format(x, ".Nf"): like toFixed, but exact binary ties round half to even.
  function pyFixed(x, digits) {
    if (Object.is(x, -0)) return "-" + (0).toFixed(digits);
    const j = x * 2 ** (digits + 1);
    if (!Number.isInteger(j) || j % 2 === 0 || !Number.isSafeInteger(j)) {
      const s = x.toFixed(digits);
      // toFixed drops the sign of results that round to zero; Python keeps it.
      return x < 0 && !s.startsWith("-") ? "-" + s : s;
    }
    const twice = BigInt(Math.abs(j)) * 5n ** BigInt(digits);
    let q = (twice - 1n) / 2n;
    if (q % 2n === 1n) q += 1n;
    const s = q.toString().padStart(digits + 1, "0");
    const body = digits ? s.slice(0, -digits) + "." + s.slice(-digits) : s;
    return (x < 0 ? "-" : "") + body;
  }

  // Python round(x, digits) for digits >= 0 (correctly rounded, ties to even).
  const pyRound = (x, digits) => Number(pyFixed(x, digits));

  // Python round(x, -1): nearest multiple of ten, exact ties to the even multiple.
  function pyRoundTens(x) {
    let k = Math.floor(x / 10);
    let rem = x - 10 * k;
    if (rem < 0) { k -= 1; rem += 10; } else if (rem >= 10) { k += 1; rem -= 10; }
    if (rem > 5 || (rem === 5 && k % 2 !== 0)) k += 1;
    return 10 * k;
  }

  // Python's builtin sum() over floats (3.12+: Neumaier compensated summation).
  function pySum(values) {
    let s = 0, c = 0;
    for (const x of values) {
      const t = s + x;
      if (Math.abs(s) >= Math.abs(x)) c += (s - t) + x; else c += (x - t) + s;
      s = t;
    }
    return c && Number.isFinite(c) ? s + c : s;
  }

  // numpy's float64 add.reduce (pairwise summation, blocks of 8, leaf size 128).
  function npSum(a, lo = 0, n = a.length) {
    if (n < 8) {
      let r = -0;
      for (let i = 0; i < n; i++) r += a[lo + i];
      return r;
    }
    if (n <= 128) {
      const r = [a[lo], a[lo + 1], a[lo + 2], a[lo + 3], a[lo + 4], a[lo + 5], a[lo + 6], a[lo + 7]];
      let i = 8;
      for (; i < n - (n % 8); i += 8) for (let j = 0; j < 8; j++) r[j] += a[lo + i + j];
      let res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
      for (; i < n; i++) res += a[lo + i];
      return res;
    }
    let n2 = Math.trunc(n / 2);
    n2 -= n2 % 8;
    return npSum(a, lo, n2) + npSum(a, lo + n2, n - n2);
  }

  // Correctly rounded b ** k for a positive double b and integer k >= 0 (Python's
  // float ** int calls libm pow, which is correctly rounded in all but rare cases;
  // Math.pow is not).
  const f64 = new DataView(new ArrayBuffer(8));
  function powInt(b, k) {
    if (k === 0) return 1;
    if (b === 1) return 1;
    if (!(b > 0) || !Number.isFinite(b)) return Math.pow(b, k);
    f64.setFloat64(0, b);
    const hi = f64.getUint32(0), lo = f64.getUint32(4);
    const exp = (hi >>> 20) & 0x7ff;
    let m = (BigInt(hi & 0xfffff) << 32n) | BigInt(lo);
    let e;
    if (exp === 0) e = -1074; else { m |= 1n << 52n; e = exp - 1075; }
    const p = m ** BigInt(k);
    let pe = e * k;
    const shift = p.toString(2).length - 53;
    if (shift <= 0) return Number(p) * 2 ** pe;
    let q = p >> BigInt(shift);
    const rem = p - (q << BigInt(shift));
    const half = 1n << BigInt(shift - 1);
    if (rem > half || (rem === half && (q & 1n))) q += 1n;
    pe += shift;
    // Split the scaling so 2 ** pe never under/overflows on its own.
    const h = Math.trunc(pe / 2);
    return Number(q) * 2 ** h * 2 ** (pe - h);
  }

  // str() of a value passed to a text placeholder without format spec. Numbers
  // reaching such placeholders are Python ints (years, counts, tilt).
  function pyStr(v) {
    if (v === null || v === undefined) return "None";
    if (typeof v === "boolean") return v ? "True" : "False";
    return String(v);
  }
  // Python str(float): integral floats keep ".0".
  const pyFloatStr = (v) => (Number.isInteger(v) && Math.abs(v) < 1e16 ? v.toFixed(1) : String(v));

  function createEngine(manifest, buffer) {
    const n = manifest.n;
    const cols = {};
    manifest.columns.forEach((name, i) => {
      cols[name] = new Float64Array(buffer, i * n * 8, n);
    });
    const hour = cols.hour;
    const winter = cols.winter;
    const dayStarts = manifest.day_starts;
    const nDays = dayStarts.length;
    const dayEnd = (i) => (i + 1 < nDays ? dayStarts[i + 1] : n);
    const vat = 1 + manifest.vat_rate;
    const defaults = manifest.defaults;
    const consCfg = defaults.consumption || {};
    const tol = defaults.energy_balance_tolerance_kwh;
    const startYear = defaults.start_year;
    const C = manifest.constants;
    const STEP_HOURS = C.step_hours;

    // ---- texts.py ---------------------------------------------------------------------
    const LANGS = Object.keys(manifest.texts);
    const normalizeLanguage = (lang) => (LANGS.includes(lang) ? lang : "da");

    function formatSpec(value, spec) {
      const m = /^(\+)?\.(\d+)f$/.exec(spec);
      if (!m) throw new Error(`unsupported format spec ${spec}`);
      const s = pyFixed(value, Number(m[2]));
      return m[1] && !s.startsWith("-") ? "+" + s : s;
    }

    function text(lang, key, values) {
      const template = manifest.texts[normalizeLanguage(lang)][key];
      if (!values) return template;
      return template.replace(/\{(\w+)(?::([^}]*))?\}/g, (_, name, spec) => {
        const v = values[name];
        if (spec) return formatSpec(v, spec);
        return typeof v === "string" ? v : pyStr(v);
      });
    }

    function formatNumber(lang, value, decimals = 0) {
      const s = pyFixed(value, decimals);
      const neg = s.startsWith("-");
      const [int, frac] = (neg ? s.slice(1) : s).split(".");
      const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
      const plain = (neg ? "-" : "") + grouped + (frac !== undefined ? "." + frac : "");
      if (normalizeLanguage(lang) === "da") {
        return plain.replace(/,/g, "X").replace(/\./g, ",").replace(/X/g, ".");
      }
      return plain;
    }

    function formatDecimal(lang, value) {
      const plain = pyFloatStr(value);
      return normalizeLanguage(lang) === "da" ? plain.replace(".", ",") : plain;
    }

    // ---- prices.py ------------------------------------------------------------------
    function elafgiftForYear(scenario, year) {
      const tl = manifest.elafgift[scenario];
      return Object.prototype.hasOwnProperty.call(tl, String(year)) ? tl[String(year)] : tl["default"];
    }

    function buildPrices(area, dsoName, markup, scenario, year, spotFactor, tariffFactor) {
      const spot = cols["spot_" + area];
      const rates = manifest.dso_rates[dsoName];
      const gridFlat = manifest.energinet_flat * tariffFactor + elafgiftForYear(scenario, year);
      const fee = manifest.feed_in_fees;
      const buy = new Float64Array(n), sell = new Float64Array(n);
      const spotC = new Float64Array(n), ttc = new Float64Array(n);
      for (let t = 0; t < n; t++) {
        const s = spot[t] * spotFactor;
        const dso = (winter[t] ? rates.winter[hour[t]] : rates.summer[hour[t]]) * tariffFactor;
        spotC[t] = (s + markup) * vat;
        ttc[t] = (dso + gridFlat) * vat;
        buy[t] = spotC[t] + ttc[t];
        sell[t] = s - fee;
      }
      return { buy, sell, spotC, ttc };
    }

    function shiftPrices(base, delta) {
      if (delta === 0) return base;
      return {
        buy: base.buy.map((v) => v + delta), sell: base.sell, spotC: base.spotC,
        ttc: base.ttc.map((v) => v + delta),
      };
    }

    // Small LRU-ish caches (the widget's sweep and the sensitivity cases reuse them).
    function cache(limit) {
      const map = new Map();
      return (key, make) => {
        if (map.has(key)) {
          const v = map.get(key);
          map.delete(key); map.set(key, v);
          return v;
        }
        const v = make();
        map.set(key, v);
        if (map.size > limit) map.delete(map.keys().next().value);
        return v;
      };
    }
    const yearPriceCache = cache(48);
    const planCache = cache(24);
    const loadCache = cache(16);

    function yearPrices(siteKey, scenario, year, mult) {
      const [area, dso, markup] = siteKey;
      const key = JSON.stringify([siteKey, scenario, year, mult]);
      return yearPriceCache(key, () => buildPrices(area, dso, markup, scenario, year, mult[0], mult[1]));
    }

    // ---- components/ ----------------------------------------------------------------
    const components = {};
    function component(name) {
      if (!components[name]) {
        const raw = cols["cons_" + name];
        const total = npSum(raw);
        const out = new Float64Array(n);
        for (let t = 0; t < n; t++) out[t] = raw[t] / total;
        components[name] = out;
      }
      return components[name];
    }

    const hasEv = (spec) => spec.profile.split("_").includes("ev");
    const hasHp = (spec) => spec.profile.split("_").includes("hp");

    function loadSplit(spec) {
      const perKm = consCfg.ev_kwh_per_km ?? 0.18;
      const annual = spec.annual_kwh;
      let ev = hasEv(spec) ? spec.ev_km_per_year * perKm : 0;
      let hp = hasHp(spec) ? (consCfg.hp_nominal_kwh ?? 4500) : 0;
      const maxExtra = annual * (1 - (consCfg.min_base_share ?? 0.3));
      let scaled = false;
      if (ev + hp > maxExtra) {
        const factor = maxExtra / (ev + hp);
        ev = ev * factor; hp = hp * factor;
        scaled = true;
      }
      const km = hasEv(spec) ? ev / perKm : 0;
      return { base: annual - ev - hp, ev, hp, km, scaled };
    }

    function consumptionSeries(spec) {
      const key = JSON.stringify([spec.annual_kwh, spec.profile, spec.ev_charging, spec.ev_km_per_year]);
      return loadCache(key, () => {
        const split = loadSplit(spec);
        const base = component("base");
        let load = new Float64Array(n);
        for (let t = 0; t < n; t++) load[t] = split.base * base[t];
        if (split.ev > 0) {
          const ev = component("ev_" + spec.ev_charging);
          for (let t = 0; t < n; t++) load[t] = load[t] + split.ev * ev[t];
        }
        if (split.hp > 0) {
          const hp = component("hp");
          for (let t = 0; t < n; t++) load[t] = load[t] + split.hp * hp[t];
        }
        const scale = spec.annual_kwh / npSum(load);
        for (let t = 0; t < n; t++) load[t] = load[t] * scale;
        return load;
      });
    }

    function pvGeneration(pv) {
      const out = new Float64Array(n);
      if (pv) {
        const prof = cols["pv_" + pv.orientation];
        for (let t = 0; t < n; t++) out[t] = prof[t] * pv.kwp;
      }
      return out;
    }

    // components/consumption.py evening_peak_kw: per day, the highest hourly mean
    // power within the evening hours, then a quantile across days (pandas groupby
    // mean = Kahan summation; quantile = numpy's linear interpolation).
    function eveningPeakKw(load) {
      const [start, end] = consCfg.evening_peak_hours || [17, 22];
      const q = consCfg.evening_peak_quantile ?? 0.9;
      const daily = [];
      for (let d = 0; d < nDays; d++) {
        let best = -Infinity, any = false;
        for (let h = start; h < end; h++) {
          let s = 0, c = 0, cnt = 0;
          for (let t = dayStarts[d]; t < dayEnd(d); t++) {
            if (hour[t] !== h) continue;
            const y = load[t] / STEP_HOURS - c;
            const tt = s + y;
            c = tt - s - y;
            s = tt;
            cnt++;
          }
          if (cnt) { any = true; const mean = s / cnt; if (mean > best) best = mean; }
        }
        if (any) daily.push(best);
      }
      if (!daily.length) return 0;
      daily.sort((a, b) => a - b);
      const idx = q * (daily.length - 1);
      const lo = Math.floor(idx), hi = Math.min(lo + 1, daily.length - 1);
      const frac = idx - lo;
      const a = daily[lo], b = daily[hi], diff = b - a;
      return frac >= 0.5 ? b - diff * (1 - frac) : a + diff * frac;
    }

    // ---- dispatch/ ------------------------------------------------------------------
    function emptyPlan() {
      return {
        pvOk: new Uint8Array(n), gridOk: new Uint8Array(n), disOk: new Uint8Array(n),
        budgets: new Float64Array(nDays), reserve: new Float64Array(n),
        target: new Float64Array(n).fill(Infinity), hasReserve: false,
      };
    }

    function planSelfConsumption() {
      const plan = emptyPlan();
      plan.pvOk.fill(1);
      plan.disOk.fill(1);
      return plan;
    }

    // dispatch/price_optimized.py; the threshold walk runs in float32 like numpy.
    function planPriceOptimized(buy, pv, load, battery) {
      const cfg = defaults.strategy_b || {};
      const nq = cfg.no_charge_quantile ?? 0.75;
      const rte = battery.roundtrip_efficiency;
      const eff = Math.sqrt(rte);
      const step = battery.power_kw * STEP_HOURS * 1.0;
      const usable = battery.capacity_kwh * battery.depth_of_discharge;
      const k = Math.round((cfg.lookahead_hours ?? 12) / STEP_HOURS);
      const slotCap = Math.min(step, usable / eff);
      const cap32 = fround(usable * eff);
      const rte32 = fround(rte);
      const plan = emptyPlan();
      plan.budgets.fill(Infinity);

      const chargeAllowed = (lo, hi) => {
        const m = hi - lo;
        const thr = Float64Array.from(buy.subarray(lo, hi)).sort()[Math.min(Math.trunc(m * nq), m - 1)];
        const ok = new Uint8Array(m);
        for (let i = 0; i < m; i++) ok[i] = buy[lo + i] < thr ? 1 : 0;
        return ok;
      };

      let okToday = chargeAllowed(dayStarts[0], dayEnd(0));
      for (let d = 0; d < nDays; d++) {
        const lo = dayStarts[d], hi = dayEnd(d), dn = hi - lo;
        const okNext = d + 1 < nDays ? chargeAllowed(hi, dayEnd(d + 1)) : null;
        const extra = okNext && k > 0 ? Math.min(k, okNext.length) : 0;
        const m = dn + extra;
        const p = new Float64Array(m), net = new Float64Array(m), okH = new Uint8Array(m);
        for (let i = 0; i < m; i++) {
          const t = lo + i;
          p[i] = buy[t];
          net[i] = load[t] - pv[t];
          okH[i] = i < dn ? okToday[i] : okNext[i - dn];
        }
        const need = new Float64Array(m), pvIn = new Float64Array(m);
        for (let i = 0; i < m; i++) {
          need[i] = Math.min(Math.max(net[i], 0), step);
          pvIn[i] = Math.min(Math.max(-net[i], 0), slotCap) * okH[i];
        }
        // Profitability gate: most expensive strictly-later residual load.
        const gridable = new Uint8Array(m);
        let laterMax = -Infinity;
        for (let i = m - 1; i >= 0; i--) {
          gridable[i] = okH[i] && laterMax * rte > p[i] ? 1 : 0;
          const sink = need[i] > 0 ? p[i] : -Infinity;
          if (sink > laterMax) laterMax = sink;
        }
        const p32 = new Float32Array(m), need32 = new Float32Array(m);
        const pvr32 = new Float32Array(m), gr32 = new Float32Array(m);
        for (let i = 0; i < m; i++) {
          p32[i] = p[i];
          need32[i] = need[i];
          pvr32[i] = pvIn[i] * rte;
          gr32[i] = (gridable[i] ? Math.max(slotCap - pvIn[i], 0) : 0) * rte;
        }
        for (let t = 0; t < dn; t++) {
          const pt = p32[t];
          // Discharge reserve: sinks dearer than t, grid refills profitable vs t.
          if (need[t] > 0) {
            const refillThr = fround(pt * rte32);
            let req = 0;
            for (let u = m - 1; u > t; u--) {
              const pu = p32[u];
              let f = pu > pt ? need32[u] : 0;
              f = fround(f - (pu < refillThr ? gr32[u] : 0));
              f = fround(f - pvr32[u]);
              req = fround(req + f);
              if (req > cap32) req = cap32;
              if (req < 0) req = 0;
            }
            plan.reserve[lo + t] = req / eff;
            if (req / eff > 0) plan.hasReserve = true;
          }
          // Grid-charge target: sinks profitable vs charging at t, cheaper grid refills.
          if (gridable[t]) {
            const sinkThr = fround(pt / rte32);
            let req = 0;
            for (let u = m - 1; u > t; u--) {
              const pu = p32[u];
              let f = pu > sinkThr ? need32[u] : 0;
              f = fround(f - (pu < pt ? gr32[u] : 0));
              f = fround(f - pvr32[u]);
              req = fround(req + f);
              if (req > cap32) req = cap32;
              if (req < 0) req = 0;
            }
            plan.target[lo + t] = req / eff;
          } else {
            plan.target[lo + t] = 0;
          }
          plan.pvOk[lo + t] = okToday[t];
          plan.gridOk[lo + t] = gridable[t];
          plan.disOk[lo + t] = 1;
        }
        okToday = okNext;
      }
      return plan;
    }

    // ---- simulate.py ----------------------------------------------------------------
    function makeBattery(spec, capacityFactor) {
      if (!(capacityFactor > 0 && capacityFactor <= 1)) throw new Error("capacity_factor must be in (0, 1]");
      const capacity = spec.capacity_kwh * capacityFactor;
      return {
        socMin: (1 - spec.depth_of_discharge) * capacity,
        socMax: capacity,
        eff: Math.sqrt(spec.roundtrip_efficiency),
        powerStep: spec.power_kw * STEP_HOURS,
      };
    }

    function dot(a, b) {
      let s = 0;
      for (let t = 0; t < n; t++) s += a[t] * b[t];
      return s;
    }

    function baselineCost(pv, load, prices) {
      const imp = new Float64Array(n), exp = new Float64Array(n);
      for (let t = 0; t < n; t++) {
        const net = load[t] - pv[t];
        imp[t] = Math.max(net, 0);
        exp[t] = Math.max(-net, 0);
      }
      return dot(imp, prices.buy) - dot(exp, prices.sell);
    }

    // dispatch_year + account_year: the SoC recursion with the cash-flow accounting.
    function runYear(pv, load, prices, plan, bat, baseline) {
      const { buy, sell, spotC, ttc } = prices;
      const { pvOk, gridOk, disOk, budgets, reserve, target, hasReserve } = plan;
      const { socMin, socMax, eff, powerStep: ps } = bat;
      const lossC = 1 - eff, lossD = 1 / eff - 1;
      let soc = socMin, spv = 0, sgr = 0;
      let cost = 0, sc = 0, arb = 0, tar = 0;
      let impTot = 0, expTot = 0, chargeTot = 0, dischargeTot = 0, lossesTot = 0;
      let day = -1, nextDayAt = 0, gb = 0;
      for (let t = 0; t < n; t++) {
        if (t === nextDayAt) {
          day += 1;
          gb = budgets[day];
          nextDayAt = dayEnd(day);
        }
        const lo = load[t], p = pv[t];
        const diff = p - lo;
        let pvs, res;
        if (diff > 0) { pvs = diff; res = 0; } else { pvs = 0; res = -diff; }
        let cPv = 0, cG = 0, d = 0, frac = 0;
        if (pvs > 0 && pvOk[t]) {
          let drawn = Math.min(pvs, ps);
          const headroom = (socMax - soc) / eff;
          if (headroom < drawn) drawn = headroom;
          if (drawn > 0) {
            const stored = drawn * eff;
            soc += stored; spv += stored; cPv = drawn;
          }
        }
        if (gb > 0 && gridOk[t]) {
          let want = (target[t] - (soc - socMin)) / eff;
          if (gb < want) want = gb;
          if (want > 0) {
            const drawn = Math.min(want, ps - cPv, (socMax - soc) / eff);
            if (drawn > 0) {
              const stored = drawn * eff;
              soc += stored; sgr += stored; cG = drawn; gb -= drawn;
            }
          }
        }
        if (cPv === 0 && cG === 0 && res > 0 && disOk[t]) {
          const usable = soc - socMin;
          let delivered = Math.min(res, ps);
          if (hasReserve) {
            const spare = (usable - reserve[t]) * eff;
            if (spare < delivered) delivered = spare;
          }
          const avail = usable * eff;
          if (avail < delivered) delivered = avail;
          if (delivered > 0) {
            const drawn = delivered / eff;
            frac = spv / usable;
            soc -= drawn;
            spv -= drawn * frac;
            sgr -= drawn * (1 - frac);
            if (spv < 0) spv = 0;
            if (sgr < 0) sgr = 0;
            d = delivered;
          }
        }
        const imp = res + cG - d;
        const exp = pvs - cPv;
        cost += imp * buy[t] - exp * sell[t];
        impTot += imp; expTot += exp;
        if (cPv > 0 || cG > 0 || d > 0) {
          if (d > 0) {
            const spotValue = d * spotC[t];
            sc += spotValue * frac;
            arb += spotValue * (1 - frac);
            tar += d * ttc[t];
          } else {
            sc += -(cPv * sell[t]);
            arb += -(cG * spotC[t]);
            tar += -(cG * ttc[t]);
          }
          const c = cPv + cG;
          const stepLoss = c * lossC + d * lossD;
          chargeTot += c; dischargeTot += d; lossesTot += stepLoss;
          if (soc < socMin - tol || soc > socMax + tol) {
            throw new EnergyBalanceError(`SoC ${soc} outside window at step ${t}`);
          }
          const err = p + imp - lo - exp - stepLoss - (c * eff - d / eff);
          if (err > tol || err < -tol) throw new EnergyBalanceError(`Energy balance violated at step ${t}`);
        }
      }
      if (Math.abs(socMin + chargeTot * eff - dischargeTot / eff - soc) > tol * n) {
        throw new EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state");
      }
      if (Math.abs(spv + sgr - (soc - socMin)) > tol * n) {
        throw new EnergyBalanceError("Battery origin buckets diverged from SoC");
      }
      return {
        cost, baseline, sc, arb, tar,
        imp: impTot, exp: expTot, charge: chargeTot, discharge: dischargeTot, losses: lossesTot,
      };
    }

    const NO_ADJUSTMENT = { spot: 1, tariff: 1, tax: null };

    // simulate.py LifetimeContext: per-request inputs and memoised per-year runs.
    class LifetimeContext {
      constructor(req, adjust = NO_ADJUSTMENT) {
        this.req = req;
        this.adjust = adjust;
        this.tax = adjust.tax || req.scenario.tax_scenario;
        this.siteKey = [req.site.price_area, req.site.dso, req.site.supplier_markup_dkk_kwh];
        this.multY1 = this.multipliers(0);
        this.elafY1 = this.elafgift(0);
        this.pv = pvGeneration(req.pv);
        this.load = consumptionSeries(req.consumption);
        this.zeros = new Float64Array(n);
        this.calendarRate = req.battery.calendar_degradation_pct_yr / 100;
        this.cycleLife = req.battery.cycle_life;
        this.costs = new Map();
      }

      multipliers(off) {
        const sc = this.req.scenario;
        return [
          this.adjust.spot * powInt(1 + sc.spot_escalation_rate, off),
          this.adjust.tariff * powInt(1 + sc.tariff_escalation_rate, off),
        ];
      }

      elafgift(off) { return elafgiftForYear(this.tax, startYear + off); }

      priceId(off) {
        const mult = this.multipliers(off);
        if (mult[0] !== this.multY1[0] || mult[1] !== this.multY1[1]) {
          return { key: JSON.stringify(["full", this.siteKey, this.tax, startYear + off, mult]), full: [startYear + off, mult] };
        }
        const delta = (this.elafgift(off) - this.elafY1) * vat;
        return { key: JSON.stringify(["shift", this.siteKey, this.tax, this.multY1, delta]), delta };
      }

      prices(id) {
        if (id.full) return yearPrices(this.siteKey, this.tax, id.full[0], id.full[1]);
        return yearPriceCache(id.key, () =>
          shiftPrices(yearPrices(this.siteKey, this.tax, startYear, this.multY1), id.delta));
      }

      yearCosts(id, prices) {
        if (!this.costs.has(id.key)) {
          this.costs.set(id.key, [baselineCost(this.zeros, this.load, prices), baselineCost(this.pv, this.load, prices)]);
        }
        return this.costs.get(id.key);
      }

      plan(name, id, prices) {
        const c = this.req.consumption, b = this.req.battery;
        const inputs = [this.req.pv && [this.req.pv.kwp, this.req.pv.orientation],
          [c.annual_kwh, c.profile, c.ev_charging, c.ev_km_per_year]];
        if (name === "self_consumption") {
          return planCache(JSON.stringify(["A"]), planSelfConsumption);
        }
        const key = JSON.stringify(["B", id.key, inputs,
          [b.roundtrip_efficiency, b.power_kw, b.capacity_kwh, b.depth_of_discharge]]);
        return planCache(key, () => planPriceOptimized(prices.buy, this.pv, this.load, b));
      }

      runYear(off, soh) {
        const id = this.priceId(off);
        const prices = this.prices(id);
        const [noPv, base] = this.yearCosts(id, prices);
        const runs = {};
        for (const name of STRATEGIES) {
          const plan = this.plan(name, id, prices);
          runs[name] = runYear(this.pv, this.load, prices, plan, makeBattery(this.req.battery, soh[name]), base);
        }
        return { runs, noPv };
      }

      cycles(run, soh) {
        const bat = makeBattery(this.req.battery, soh);
        const usable = bat.socMax - bat.socMin;
        return equivalentFullCycles(run.discharge / bat.eff, usable);
      }
    }

    const STRATEGIES = ["self_consumption", "price_optimized"];

    // ---- degradation.py -------------------------------------------------------------
    function equivalentFullCycles(discharged, usable) {
      if (usable <= 0) return 0;
      return Math.max(discharged, 0) / usable;
    }

    function agingPath() {
      return {
        soh: [1], efc: [], calendarLoss: 0, cycleLoss: 0,
        advance(efc, calendarRate, cycleLife) {
          const soh = this.soh[this.soh.length - 1];
          const cyc = Math.max(efc, 0) * (1 - C.eol_soh) / cycleLife;
          const room = Math.max(soh - C.soh_floor, 0);
          const calApplied = Math.min(calendarRate, room);
          const cycApplied = Math.min(cyc, room - calApplied);
          this.efc.push(efc);
          this.soh.push(soh - calApplied - cycApplied);
          this.calendarLoss += calApplied;
          this.cycleLoss += cycApplied;
        },
      };
    }

    function endOfLifeYear(soh) {
      for (let i = 1; i < soh.length; i++) if (soh[i] <= C.eol_soh + 1e-12) return i;
      return null;
    }

    function simulateLifetime(req, adjust = NO_ADJUSTMENT) {
      const ctx = new LifetimeContext(req, adjust);
      const years = { self_consumption: [], price_optimized: [] };
      const aging = { self_consumption: agingPath(), price_optimized: agingPath() };
      const noPvYears = [];
      for (let off = 0; off < req.battery.lifetime_years; off++) {
        const soh = {};
        for (const name of STRATEGIES) soh[name] = aging[name].soh[aging[name].soh.length - 1];
        const { runs, noPv } = ctx.runYear(off, soh);
        noPvYears.push(noPv);
        for (const name of STRATEGIES) {
          years[name].push(runs[name]);
          aging[name].advance(ctx.cycles(runs[name], soh[name]), ctx.calendarRate, ctx.cycleLife);
        }
      }
      return { years, noPvYears, aging, eveningPeak: eveningPeakKw(ctx.load) };
    }

    // ---- economics.py ---------------------------------------------------------------
    const KEYS = ["cost", "sc", "arb", "tar", "imp", "exp", "charge", "discharge", "losses"];
    const total = (r) => r.baseline - r.cost;
    function blend(b, a, realism) {
      const f = total(b) < total(a) ? 1 : realism;
      const out = { baseline: b.baseline };
      for (const k of KEYS) out[k] = a[k] + f * (b[k] - a[k]);
      return out;
    }
    function aggregate(runs) {
      const out = { baseline: pySum(runs.map((r) => r.baseline)) };
      for (const k of KEYS) out[k] = pySum(runs.map((r) => r[k]));
      return out;
    }
    function breakdown(r) {
      return {
        savings_self_consumption_dkk: r.sc, savings_arbitrage_dkk: r.arb,
        savings_tariff_avoidance_dkk: r.tar, savings_total_dkk: total(r),
        baseline_cost_dkk: r.baseline, cost_with_battery_dkk: r.cost,
      };
    }
    function payback(price, avg, horizon) {
      if (avg <= 0) return null;
      const y = price / avg;
      return y <= horizon ? pyRound(y, 1) : null;
    }
    function npv(price, savings, rate) {
      return -price + pySum(savings.map((s, y) => s / powInt(1 + rate, y + 1)));
    }
    const sorted2 = (a, b) => (b < a ? [b, a] : [a, b]);

    function degradationSummary(path, cycleLife) {
      const eol = endOfLifeYear(path.soh);
      const totalEfc = pySum(path.efc);
      return {
        soh_by_year_pct: path.soh.slice(0, -1).map((v) => pyRound(v * 100, 3)),
        soh_end_of_life_pct: path.soh[path.soh.length - 1] * 100,
        equivalent_full_cycles_year1: path.efc[0],
        equivalent_full_cycles_avg: totalEfc / path.efc.length,
        equivalent_full_cycles_total: totalEfc,
        cycle_life_used_pct: totalEfc / cycleLife * 100,
        capacity_loss_calendar_pct: path.calendarLoss * 100,
        capacity_loss_cycle_pct: path.cycleLoss * 100,
        end_of_life_threshold_pct: C.eol_soh * 100,
        end_of_life_year: eol,
        reaches_end_of_life: eol !== null,
      };
    }

    function strategyEconomics(name, headline, upper, req, aging) {
      const price = req.battery.price_dkk_installed, horizon = req.battery.lifetime_years;
      const rate = req.scenario.discount_rate;
      const lh = aggregate(headline), lu = aggregate(upper);
      const [avgLow, avgHigh] = sorted2(total(lh) / horizon, total(lu) / horizon);
      const [npvLow, npvHigh] = sorted2(npv(price, headline.map(total), rate), npv(price, upper.map(total), rate));
      return {
        strategy: name, label_da: manifest.strategy_labels[name],
        year1: breakdown(headline[0]), year1_upper: breakdown(upper[0]),
        lifetime: breakdown(lh), lifetime_upper: breakdown(lu),
        annual_savings_dkk_low: avgLow, annual_savings_dkk_high: avgHigh,
        payback_years_low: payback(price, avgHigh, horizon),
        payback_years_high: payback(price, avgLow, horizon),
        npv_dkk: npvLow,
        npv_dkk_high: npvHigh,
        degradation: degradationSummary(aging, req.battery.cycle_life),
      };
    }

    function pvEconomics(req, raw) {
      if (!req.pv || req.pv.price_dkk_installed === null) return null;
      const horizon = req.battery.lifetime_years, rate = req.scenario.discount_rate;
      const price = req.pv.price_dkk_installed;
      const withPv = raw.years.self_consumption.map((y) => y.baseline);
      const savings = raw.noPvYears.map((wo, i) => wo - withPv[i]);
      const avg = pySum(savings) / horizon;
      return {
        price_dkk_installed: price,
        cost_without_pv_dkk_year1: raw.noPvYears[0],
        cost_with_pv_only_dkk_year1: withPv[0],
        savings_dkk_year1: savings[0],
        savings_dkk_avg: avg,
        payback_years: payback(price, avg, horizon),
        npv_dkk: npv(price, savings, rate),
      };
    }

    function packageEconomics(req, raw, bHeadline, bUpper) {
      if (!req.pv || req.pv.price_dkk_installed === null) return null;
      const horizon = req.battery.lifetime_years, rate = req.scenario.discount_rate;
      const price = req.battery.price_dkk_installed + req.pv.price_dkk_installed;
      const low = raw.noPvYears.map((no, i) => no - bHeadline[i].cost);
      const high = raw.noPvYears.map((no, i) => no - bUpper[i].cost);
      const [avgLow, avgHigh] = sorted2(pySum(low) / horizon, pySum(high) / horizon);
      const [npvLow, npvHigh] = sorted2(npv(price, low, rate), npv(price, high, rate));
      return {
        price_dkk_installed: price,
        annual_savings_dkk_low: avgLow,
        annual_savings_dkk_high: avgHigh,
        payback_years_low: payback(price, avgHigh, horizon),
        payback_years_high: payback(price, avgLow, horizon),
        npv_dkk: npvLow,
        npv_dkk_high: npvHigh,
      };
    }

    // ---- provenance.py data_quality_note ---------------------------------------------
    function coversYear(v, year) {
      if (v.valid_from && v.valid_from > `${year}-01-01`) return false;
      if (v.valid_to && v.valid_to < `${year}-12-31`) return false;
      return true;
    }

    function yearRanges(years) {
      const ys = [...new Set(years)].sort((a, b) => a - b);
      const parts = [];
      let i = 0;
      while (i < ys.length) {
        let j = i;
        while (j + 1 < ys.length && ys[j + 1] === ys[j] + 1) j++;
        parts.push(i === j ? String(ys[i]) : `${ys[i]}–${ys[j]}`);
        i = j + 1;
      }
      return parts.join(", ");
    }

    function dataQualityNote(dso, taxScenario, years, lang) {
      const values = manifest.config_values;
      const byPath = new Map(values.map((v) => [v.path, v]));
      const statik = values.filter((v) => v.path.startsWith("energinet.") ||
        v.path.startsWith(`dsos.${dso}.bands`) || v.path === "vat_rate" || v.path === "feed_in_fees_dkk_kwh");
      const perYear = years.map((year) => {
        const used = statik.slice();
        const el = byPath.get(`elafgift_dkk_kwh.${taxScenario}.${year}`) ||
          byPath.get(`elafgift_dkk_kwh.${taxScenario}.default`);
        if (el) used.push(el);
        return [year, used];
      });
      const used = new Map();
      for (const [, vs] of perYear) for (const v of vs) used.set(v.path, v);
      const unverified = [...used.values()].filter((v) => !v.verified);
      const outsideYears = [], outsidePaths = new Set();
      for (const [year, vs] of perYear) {
        const bad = vs.filter((v) => !coversYear(v, year));
        if (bad.length) {
          outsideYears.push(year);
          bad.forEach((v) => outsidePaths.add(v.path));
        }
      }
      const synthetic = Boolean(manifest.meta.synthetic);
      const parts = [];
      if (synthetic) parts.push(text(lang, "dq_part_synthetic"));
      if (unverified.length) {
        parts.push(text(lang, "dq_part_unverified", { unverified: unverified.length, used: used.size }));
      }
      if (outsideYears.length) {
        parts.push(text(lang, "dq_part_outside", { count: outsidePaths.size, years: yearRanges(outsideYears) }));
      }
      if (!parts.length) return null;
      const joined = parts.join("; ");
      if (synthetic) return text(lang, "dq_synthetic", { details: joined });
      const details = joined[0].toUpperCase() + joined.slice(1);
      return text(lang, unverified.length ? "dq_unverified" : "dq_note", { details });
    }

    // ---- assumptions (economics.py) ---------------------------------------------------
    function degradationAssumptions(req, raw, lang) {
      const bat = req.battery;
      const horizon = bat.lifetime_years;
      const per100 = (1 - C.eol_soh) / bat.cycle_life * 100 * 100;
      const lines = [text(lang, "degradation", {
        calendar_pct: formatNumber(lang, bat.calendar_degradation_pct_yr, 1),
        cycle_life: formatNumber(lang, bat.cycle_life),
        per_100: formatNumber(lang, per100, 2),
        floor_pct: C.soh_floor * 100,
      })];
      for (const name of STRATEGIES) {
        const path = raw.aging[name];
        if (!path || !path.efc.length) continue;
        const avg = pySum(path.efc) / path.efc.length;
        const eol = endOfLifeYear(path.soh);
        const eolTxt = eol !== null
          ? text(lang, "degradation_eol_reached", { eol_pct: C.eol_soh * 100, year: eol })
          : text(lang, "degradation_eol_not_reached", { eol_pct: C.eol_soh * 100, years: horizon });
        lines.push(text(lang, "degradation_strategy", {
          label: text(lang, `strategy_${name}`),
          efc_year1: formatNumber(lang, path.efc[0]),
          efc_avg: formatNumber(lang, avg),
          years: horizon,
          soh_pct: formatNumber(lang, path.soh[path.soh.length - 1] * 100, 1),
          eol: eolTxt,
        }));
      }
      return lines;
    }

    const kwh = (lang, value) => formatNumber(lang, pyRoundTens(value));

    function consumptionAssumption(req, lang) {
      const spec = req.consumption;
      const split = loadSplit(spec);
      const parts = [text(lang, "consumption_part_base", { kwh: kwh(lang, split.base) })];
      if (split.ev > 0) {
        parts.push(text(lang, "consumption_part_ev", {
          kwh: kwh(lang, split.ev),
          km: kwh(lang, split.km),
          per_km: formatDecimal(lang, consCfg.ev_kwh_per_km),
          charging: text(lang, `ev_charging_${spec.ev_charging}`),
        }));
      }
      if (split.hp > 0) parts.push(text(lang, "consumption_part_hp", { kwh: kwh(lang, split.hp) }));
      let line = text(lang, "consumption", {
        profile: spec.profile, annual_kwh: kwh(lang, spec.annual_kwh), parts: parts.join(", "),
      });
      if (split.scaled) line += text(lang, "consumption_scaled_down");
      return line;
    }

    function sizingHints(req, raw, lang) {
      const hints = [];
      const peak = raw.eveningPeak, power = req.battery.power_kw;
      if (peak > 0 && power < peak) {
        let hint = text(lang, "sizing_power_low", {
          power: formatNumber(lang, power, 1), peak: formatNumber(lang, peak, 1),
        });
        hint += hasEv(req.consumption) && req.consumption.ev_charging === "evening"
          ? text(lang, "sizing_power_low_ev_evening")
          : text(lang, "sizing_power_low_default");
        hints.push(hint);
      }
      return hints;
    }

    // Python str.casefold for the characters a DSO name can realistically contain.
    const casefold = (s) => s.toLowerCase().replace(/ß/g, "ss").replace(/ς/g, "σ");

    function buildAssumptions(req, raw, language) {
      const meta = manifest.meta, tm = manifest.tariff_meta;
      const lang = normalizeLanguage(language);
      const t = (key, values) => text(lang, key, values);
      const dsoName = manifest.dso_names[req.site.dso];
      const source = "spot_source" in meta ? pyStr(meta.spot_source) : t("unknown_source");
      const out = [t("reference_year", { year: manifest.reference_year, source })];
      const simYears = [];
      for (let y = startYear; y < startYear + req.battery.lifetime_years; y++) simYears.push(y);
      const quality = dataQualityNote(req.site.dso, req.scenario.tax_scenario, simYears, lang);
      if (quality) out.push(quality);
      const tariff = {
        dso_name: dsoName,
        version: "version_date" in tm ? pyStr(tm.version_date) : t("unknown_version"),
      };
      const actual = (req.site.dso_display_name || "").trim();
      const dsoLine = actual && casefold(actual) !== casefold(dsoName)
        ? t("dso_approximated", { actual_dso: actual, ...tariff })
        : t("dso", tariff);
      out.push(
        dsoLine,
        t("tax_scenario", { scenario: req.scenario.tax_scenario, vat_pct: manifest.vat_rate * 100 }),
        t("contract", { markup_ore: req.site.supplier_markup_dkk_kwh * 100 }),
        consumptionAssumption(req, lang),
        req.pv
          ? t("pv", { kwp: req.pv.kwp, orientation: req.pv.orientation, tilt: req.pv.tilt_deg })
          : t("no_pv"),
        ...degradationAssumptions(req, raw, lang),
        t("realism", { factor: req.scenario.realism_factor }),
        t("no_export"),
        t("sell_side", { note: manifest.sell_side_notes[lang] || "" }),
        t("npv", { rate_pct: req.scenario.discount_rate * 100 }),
      );
      const sc = req.scenario;
      if (sc.spot_escalation_rate || sc.tariff_escalation_rate) {
        out.push(t("escalation", {
          spot_pct: sc.spot_escalation_rate * 100, tariff_pct: sc.tariff_escalation_rate * 100,
        }));
      }
      if (req.pv && req.pv.price_dkk_installed) {
        out.push(t("pv_package_horizon", { years: req.battery.lifetime_years }));
      }
      return out;
    }

    function buildResult(req, raw, language) {
      const realism = req.scenario.realism_factor;
      const a = raw.years.self_consumption, b = raw.years.price_optimized;
      const bHeadline = b.map((y, i) => blend(y, a[i], realism));
      return {
        strategies: {
          self_consumption: strategyEconomics("self_consumption", a, a, req, raw.aging.self_consumption),
          price_optimized: strategyEconomics("price_optimized", bHeadline, b, req, raw.aging.price_optimized),
        },
        reference_year: manifest.reference_year,
        assumptions: buildAssumptions(req, raw, language),
        disclaimer: text(language, "disclaimer"),
        engine_version: manifest.engine_version,
        input_echo: req,
        cost_without_pv_dkk_year1: raw.noPvYears[0],
        pv_economics: pvEconomics(req, raw),
        package_economics: packageEconomics(req, raw, bHeadline, b),
        sensitivity: null,
        evening_peak_kw: raw.eveningPeak,
        sizing_hints: sizingHints(req, raw, language),
      };
    }

    // ---- sensitivity.py -------------------------------------------------------------
    const S = manifest.sensitivity;
    const taxLabel = (scenario, lang) => text(lang, `tax_label_${scenario}`);
    const otherTax = (s) => (s === "low_2026_27" ? "normalized_post_2027" : "low_2026_27");

    function caseDefinitions(req) {
      const rate = req.scenario.discount_rate;
      const adj = (o) => ({ ...NO_ADJUSTMENT, ...o });
      return [
        { key: "spot_low", driver: "spot", adjust: adj({ spot: S.spot_low }) },
        { key: "spot_high", driver: "spot", adjust: adj({ spot: S.spot_high }) },
        { key: "tariffs_low", driver: "tariffs", adjust: adj({ tariff: S.tariff_low }) },
        { key: "tariffs_high", driver: "tariffs", adjust: adj({ tariff: S.tariff_high }) },
        { key: "tax_other", driver: "tax", adjust: adj({ tax: otherTax(req.scenario.tax_scenario) }) },
        { key: "discount_low", driver: "discount_rate", rate: Math.max(rate - S.discount_delta, 0) },
        { key: "discount_high", driver: "discount_rate", rate: rate + S.discount_delta },
      ];
    }

    function caseLabel(c, lang) {
      if (c.key === "tax_other") return text(lang, "sens_case_tax_other", { tax: taxLabel(c.adjust.tax, lang) });
      if (c.rate !== undefined) return text(lang, "sens_case_discount", { rate_pct: c.rate * 100 });
      return text(lang, `sens_case_${c.key}`);
    }

    const yearlySavings = (raw) => ({
      self_consumption: raw.years.self_consumption.map(total),
      price_optimized: raw.years.price_optimized.map(total),
    });

    function approximateCaseSavings(req, baseCtx, baseSavings, adjust, baseSoh) {
      const ctx = new LifetimeContext(req, adjust);
      const horizon = req.battery.lifetime_years;
      const out = { self_consumption: new Array(horizon).fill(0), price_optimized: new Array(horizon).fill(0) };
      let segment = null, ratio = {};
      for (let y = 0; y < horizon; y++) {
        const key = [baseCtx.elafgift(y), ctx.elafgift(y)];
        if (!segment || key[0] !== segment[0] || key[1] !== segment[1]) {
          segment = key;
          const mc = ctx.multipliers(y), mb = baseCtx.multipliers(y);
          const same = mc[0] === mb[0] && mc[1] === mb[1] && key[0] === key[1];
          ratio = {};
          if (same) {
            for (const name of STRATEGIES) ratio[name] = [1, 0];
          } else {
            const soh = {};
            for (const name of STRATEGIES) soh[name] = baseSoh[name][y];
            const { runs } = ctx.runYear(y, soh);
            for (const name of STRATEGIES) {
              const baseS = baseSavings[name][y];
              const caseS = total(runs[name]);
              ratio[name] = Math.abs(baseS) < S.tiny_dkk ? [1, caseS - baseS] : [caseS / baseS, 0];
            }
          }
        }
        for (const name of STRATEGIES) {
          const [factor, offset] = ratio[name];
          out[name][y] = baseSavings[name][y] * factor + offset;
        }
      }
      return out;
    }

    function caseEconomics(req, savings, rate) {
      const price = req.battery.price_dkk_installed, horizon = req.battery.lifetime_years;
      const realism = req.scenario.realism_factor;
      const a = savings.self_consumption, b = savings.price_optimized;
      const bHeadline = a.map((ai, i) => ai + realism * (b[i] - ai));
      const econ = (low, high) => {
        const [y1Low, y1High] = sorted2(low[0], high[0]);
        const [avgLow, avgHigh] = sorted2(pySum(low) / horizon, pySum(high) / horizon);
        const [npvLow, npvHigh] = sorted2(npv(price, low, rate), npv(price, high, rate));
        return {
          savings_year1_dkk_low: y1Low,
          savings_year1_dkk_high: y1High,
          annual_savings_dkk_low: avgLow,
          annual_savings_dkk_high: avgHigh,
          payback_years_low: payback(price, avgHigh, horizon),
          payback_years_high: payback(price, avgLow, horizon),
          npv_dkk: npvLow,
          npv_dkk_high: npvHigh,
        };
      };
      return { self_consumption: econ(a, a), price_optimized: econ(bHeadline, b) };
    }

    function tornado(cases, baseNpv, lang) {
      const bars = [];
      for (const driver of ["spot", "tariffs", "tax", "discount_rate"]) {
        const group = cases.filter((c) => c.driver === driver);
        if (!group.length) continue;
        const npvs = group.map((c) => [c.strategies.price_optimized.npv_dkk, c.key]);
        npvs.push([baseNpv, null]);
        let low = npvs[0], high = npvs[0];
        for (const e of npvs) {
          if (e[0] < low[0]) low = e;
          if (e[0] > high[0]) high = e;
        }
        bars.push({
          driver,
          label_da: text("da", `sens_driver_${driver}`),
          label: text(lang, `sens_driver_${driver}`),
          low_case: low[1],
          high_case: high[1],
          npv_low_dkk: low[0],
          npv_high_dkk: high[0],
          swing_dkk: high[0] - low[0],
        });
      }
      return bars.sort((x, y) => (y.swing_dkk > x.swing_dkk ? 1 : y.swing_dkk < x.swing_dkk ? -1 : 0));
    }

    function envelope(cases) {
      const econs = cases.filter((c) => c.driver === "base" || ["spot", "tariffs", "tax"].includes(c.driver))
        .map((c) => c.strategies.price_optimized);
      const never = econs.some((e) => e.payback_years_high === null);
      const lows = econs.map((e) => e.payback_years_low).filter((v) => v !== null);
      const min = (vs) => vs.reduce((m, v) => (v < m ? v : m));
      const max = (vs) => vs.reduce((m, v) => (v > m ? v : m));
      return {
        annual_savings_dkk_low: min(econs.map((e) => e.annual_savings_dkk_low)),
        annual_savings_dkk_high: max(econs.map((e) => e.annual_savings_dkk_high)),
        payback_years_low: lows.length ? min(lows) : null,
        payback_years_high: never ? null : max(econs.map((e) => e.payback_years_high)),
        npv_dkk_low: min(econs.map((e) => e.npv_dkk)),
        npv_dkk_high: max(econs.map((e) => e.npv_dkk_high)),
      };
    }

    function analyseSensitivity(req, raw, lang) {
      const baseRate = req.scenario.discount_rate;
      const baseSavings = yearlySavings(raw);
      const baseCtx = new LifetimeContext(req);
      const baseSoh = { self_consumption: raw.aging.self_consumption.soh, price_optimized: raw.aging.price_optimized.soh };
      const cases = [{
        key: "base", driver: "base",
        label_da: text("da", "sens_case_base"), label: text(lang, "sens_case_base"),
        strategies: caseEconomics(req, baseSavings, baseRate), exact: true,
      }];
      for (const c of caseDefinitions(req)) {
        let savings, rate, exact;
        if (!c.adjust) {
          savings = baseSavings; rate = c.rate; exact = true;
        } else {
          savings = approximateCaseSavings(req, baseCtx, baseSavings, c.adjust, baseSoh);
          rate = baseRate; exact = false;
        }
        cases.push({
          key: c.key, driver: c.driver, label_da: caseLabel(c, "da"), label: caseLabel(c, lang),
          strategies: caseEconomics(req, savings, rate), exact,
        });
      }
      const baseNpv = cases[0].strategies.price_optimized.npv_dkk;
      const tax = req.scenario.tax_scenario;
      return {
        base_npv_dkk: baseNpv,
        cases,
        tornado: tornado(cases, baseNpv, lang),
        price_uncertainty: envelope(cases),
        max_approximation_error_pct: S.max_approximation_error_pct,
        assumptions: [
          text(lang, "sens_intro"),
          text(lang, "sens_spot"),
          text(lang, "sens_tariffs"),
          text(lang, "sens_tax", { other: taxLabel(otherTax(tax), lang), base: taxLabel(tax, lang) }),
          text(lang, "sens_discount"),
          text(lang, "sens_approximation", { max_error_pct: S.max_approximation_error_pct }),
          text(lang, "sens_envelope"),
        ],
      };
    }

    // ---- request validation (the pydantic models' defaults and bounds) ---------------
    // Unicode \w (as in pydantic's regex engine) for SiteSpec.dso_display_name.
    const DSO_NAME_RE = /^[\p{Alphabetic}\p{M}\p{Nd}\p{Pc}\p{Join_Control} .,&()/'-]+$/u;

    function normalize(raw) {
      const errors = [];
      const need = (obj, path) => {
        if (obj === null || typeof obj !== "object") { errors.push({ loc: path, msg: "Field required" }); return {}; }
        return obj;
      };
      const num = (obj, key, path, check, dflt) => {
        let v = obj[key];
        if (v === undefined && dflt !== undefined) v = dflt;
        if (typeof v !== "number" || !Number.isFinite(v) || !check(v)) {
          errors.push({ loc: [...path, key], msg: "Invalid value" });
        }
        return v;
      };
      const str = (obj, key, path) => {
        if (typeof obj[key] !== "string") errors.push({ loc: [...path, key], msg: "Input should be a valid string" });
        return obj[key];
      };
      const oneOf = (obj, key, path, allowed, dflt) => {
        const v = obj[key] === undefined ? dflt : obj[key];
        if (!allowed.includes(v)) errors.push({ loc: [...path, key], msg: `Input should be ${allowed.join(", ")}` });
        return v;
      };
      const r = need(raw, ["body", "request"]);
      const b = need(r.battery, ["body", "request", "battery"]);
      const bp = ["body", "request", "battery"];
      const battery = {
        name: str(b, "name", bp),
        capacity_kwh: num(b, "capacity_kwh", bp, (v) => v > 0),
        power_kw: num(b, "power_kw", bp, (v) => v > 0),
        roundtrip_efficiency: num(b, "roundtrip_efficiency", bp, (v) => v > 0 && v <= 1),
        depth_of_discharge: num(b, "depth_of_discharge", bp, (v) => v > 0 && v <= 1),
        calendar_degradation_pct_yr: num(b, "calendar_degradation_pct_yr", bp, (v) => v >= 0 && v < 100, 1.5),
        cycle_life: num(b, "cycle_life", bp, (v) => Number.isInteger(v) && v > 0, 6000),
        lifetime_years: num(b, "lifetime_years", bp, (v) => Number.isInteger(v) && v >= 1 && v <= 30, 15),
        price_dkk_installed: num(b, "price_dkk_installed", bp, (v) => v > 0),
      };
      let pv = null;
      if (r.pv) {
        const pp = ["body", "request", "pv"];
        pv = {
          kwp: num(r.pv, "kwp", pp, (v) => v > 0),
          orientation: oneOf(r.pv, "orientation", pp, ["S", "SE_SW", "E_W"]),
          tilt_deg: num(r.pv, "tilt_deg", pp, (v) => Number.isInteger(v) && v >= 0 && v <= 90, 35),
          price_dkk_installed:
            r.pv.price_dkk_installed == null ? null : num(r.pv, "price_dkk_installed", pp, (v) => v > 0),
        };
      }
      const c = need(r.consumption, ["body", "request", "consumption"]);
      const cp = ["body", "request", "consumption"];
      const consumption = {
        annual_kwh: num(c, "annual_kwh", cp, (v) => v > 0),
        profile: oneOf(c, "profile", cp, ["base", "base_ev", "base_hp", "base_ev_hp"], "base"),
        ev_charging: oneOf(c, "ev_charging", cp, ["evening", "night"], "evening"),
        ev_km_per_year: num(c, "ev_km_per_year", cp, (v) => v > 0 && v <= 100000, 15000),
      };
      const s = need(r.site, ["body", "request", "site"]);
      const sp = ["body", "request", "site"];
      let dsoDisplay = s.dso_display_name;
      if (dsoDisplay === undefined || dsoDisplay === null) {
        dsoDisplay = null;
      } else if (typeof dsoDisplay !== "string" || dsoDisplay.length < 1 || [...dsoDisplay].length > 60 ||
        !DSO_NAME_RE.test(dsoDisplay)) {
        errors.push({ loc: [...sp, "dso_display_name"], msg: "Invalid value" });
      }
      const site = {
        price_area: oneOf(s, "price_area", sp, ["DK1", "DK2"]),
        dso: oneOf(s, "dso", sp, ["n1", "radius", "cerius"]),
        dso_display_name: dsoDisplay,
        supplier_markup_dkk_kwh: num(s, "supplier_markup_dkk_kwh", sp, (v) => v >= 0, 0.04),
        contract: oneOf(s, "contract", sp, ["spot"], "spot"),
      };
      const sc = r.scenario && typeof r.scenario === "object" ? r.scenario : {};
      const scp = ["body", "request", "scenario"];
      const escalation = (v) => v >= -0.1 && v <= 0.2;
      const scenario = {
        tax_scenario: oneOf(sc, "tax_scenario", scp, ["low_2026_27", "normalized_post_2027"], "low_2026_27"),
        realism_factor: num(sc, "realism_factor", scp, (v) => v > 0 && v <= 1, 0.9),
        discount_rate: num(sc, "discount_rate", scp, (v) => v >= 0 && v < 1, 0.04),
        spot_escalation_rate: num(sc, "spot_escalation_rate", scp, escalation, 0),
        tariff_escalation_rate: num(sc, "tariff_escalation_rate", scp, escalation, 0),
      };
      return { errors, req: { battery, pv, consumption, site, scenario } };
    }

    // api/main.py check_request_bounds: finite, |x| <= 1e8, strings <= 120 chars and
    // a few physical upper bounds. Returns an error message or null.
    const INT_FIELDS = new Set(["cycle_life", "lifetime_years", "tilt_deg"]);
    function checkBounds(req) {
      const B = manifest.api_bounds;
      let problem = null;
      const walk = (v, path, key) => {
        if (problem) return;
        if (typeof v === "number" && !INT_FIELDS.has(key)) {
          if (!Number.isFinite(v) || Math.abs(v) > B.max_abs_value) {
            problem = `${path}: tallet skal være endeligt og under ${B.max_abs_label}`;
          }
        } else if (typeof v === "string" && [...v].length > 120) {
          problem = `${path}: teksten er for lang (maks. 120 tegn)`;
        } else if (v && typeof v === "object") {
          for (const k of Object.keys(v)) walk(v[k], path ? `${path}.${k}` : k, k);
        }
      };
      walk(req, "", "");
      if (problem) return problem;
      for (const [section, field, bound, label] of B.upper) {
        const part = req[section];
        if (part && part[field] != null && part[field] > bound) return `${section}.${field}: må højst være ${label}`;
      }
      return null;
    }

    function runSimulation(req, options) {
      const opts = options || {};
      const language = normalizeLanguage(opts.language);
      const raw = simulateLifetime(req);
      const result = buildResult(req, raw, language);
      if (opts.sensitivity) result.sensitivity = analyseSensitivity(req, raw, language);
      return result;
    }

    return {
      catalog: () => manifest.tenant,
      engineVersion: manifest.engine_version,
      languages: LANGS,
      normalize,
      checkBounds,
      runSimulation,
    };
  }

  const api = { createEngine, EnergyBalanceError, pyFixed, powInt, npSum, pySum };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BessEngine = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
