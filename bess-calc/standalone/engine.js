// Browser port of the besscalc Python engine (bess-calc/engine/src/besscalc).
// Mirrors simulate.py, economics.py, prices.py, degradation.py, optimal_lifetime.py,
// components/ and dispatch/ (A, B′ and the optimal strategy C) step for step;
// Parity with the Python engine is enforced by engine/tests/test_standalone_parity.py.
(function (root) {
  "use strict";

  class EnergyBalanceError extends Error {}

  // Python's format(x, ".Nf"): like toFixed, but exact binary ties round half to even.
  function pyFixed(x, digits) {
    const j = x * 2 ** (digits + 1);
    if (!Number.isInteger(j) || j % 2 === 0 || !Number.isSafeInteger(j)) return x.toFixed(digits);
    const twice = BigInt(Math.abs(j)) * 5n ** BigInt(digits);
    let q = (twice - 1n) / 2n;
    if (q % 2n === 1n) q += 1n;
    const s = q.toString().padStart(digits + 1, "0");
    const body = digits ? s.slice(0, -digits) + "." + s.slice(-digits) : s;
    return (x < 0 ? "-" : "") + body;
  }

  // ---- format_da.py ----------------------------------------------------------------
  // fmt_number: Python f"{x:,.Nf}" with "," and "." swapped (12.500 / 5,2).
  function fmtNumber(x, digits) {
    const d = digits || 0;
    const s = pyFixed(x, d);
    const neg = s.startsWith("-");
    const [intPart, frac] = (neg ? s.slice(1) : s).split(".");
    const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    return (neg ? "-" : "") + grouped + (frac === undefined ? "" : "," + frac);
  }
  const fmtPercent = (x, digits) => `${fmtNumber(x, digits)} %`;
  const labelDa = (mapping, code) =>
    Object.prototype.hasOwnProperty.call(mapping, code) ? mapping[code] : code;
  function spotSourceDa(meta) {
    const source = String(meta.spot_source === undefined ? "ukendt kilde" : meta.spot_source);
    return source.split(" (")[0].trim() || "ukendt kilde";
  }
  function consumptionProfileNoteDa(meta, profile) {
    const synthetic = meta.consumption_synthetic !== undefined
      ? meta.consumption_synthetic
      : (meta.synthetic !== undefined ? meta.synthetic : true);
    if (synthetic) return "standardiseret syntetisk profil.";
    let note = "forbrugsmønster fra DataHub for danske parcel- og rækkehuse " +
      `(${meta.reference_year !== undefined ? meta.reference_year : "referenceåret"})`;
    if (profile.split("_").includes("ev")) note += "; elbilsopladningen er et modelleret tillæg";
    return note + ".";
  }

  // Python round() for the values used here (never exact .5 ties).
  const pyRound = (x) => Math.round(x);

  // numpy's pairwise summation of a contiguous float64 array (np.add.reduce).
  function pairwiseSum(a, lo, len) {
    if (len < 8) {
      let res = 0;
      for (let i = 0; i < len; i++) res += a[lo + i];
      return res;
    }
    if (len <= 128) {
      const r = [];
      for (let j = 0; j < 8; j++) r.push(a[lo + j]);
      let i = 8;
      for (; i < len - (len % 8); i += 8) for (let j = 0; j < 8; j++) r[j] += a[lo + i + j];
      let res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
      for (; i < len; i++) res += a[lo + i];
      return res;
    }
    let n2 = Math.trunc(len / 2);
    n2 -= n2 % 8;
    return pairwiseSum(a, lo, n2) + pairwiseSum(a, lo + n2, len - n2);
  }

  function createEngine(manifest, buffer) {
    const n = manifest.n;
    const cols = {};
    manifest.columns.forEach((name, i) => {
      cols[name] = new Float64Array(buffer, i * n * 8, n);
    });
    const hour = cols.hour;
    const winter = cols.winter;
    const dayStarts = manifest.day_starts;
    const vat = 1 + manifest.vat_rate;
    const defaults = manifest.defaults;
    const tol = defaults.energy_balance_tolerance_kwh;
    const startYear = defaults.start_year;

    // ---- prices.py ------------------------------------------------------------
    function elafgiftForYear(scenario, year) {
      const tl = manifest.elafgift[scenario];
      return Object.prototype.hasOwnProperty.call(tl, String(year)) ? tl[String(year)] : tl["default"];
    }

    function energinetForYear(year) {
      const tl = manifest.energinet_flat;
      return Object.prototype.hasOwnProperty.call(tl, String(year)) ? tl[String(year)] : tl["default"];
    }

    function buildPrices(spot, site, scenario, year) {
      const rates = manifest.dso_rates[site.dso];
      const gridFlat = energinetForYear(year) + elafgiftForYear(scenario, year);
      const fee = manifest.feed_in_fees[site.dso]; // Energinet + the DSO's feed-in tariff
      const buy = new Float64Array(n), sell = new Float64Array(n);
      const spotC = new Float64Array(n), ttc = new Float64Array(n);
      for (let t = 0; t < n; t++) {
        const dso = winter[t] ? rates.winter[hour[t]] : rates.summer[hour[t]];
        spotC[t] = (spot[t] + site.supplier_markup_dkk_kwh) * vat;
        ttc[t] = (dso + gridFlat) * vat;
        buy[t] = spotC[t] + ttc[t];
        sell[t] = spot[t] - fee;
      }
      return { buy, sell, spotC, ttc };
    }

    // ---- components/battery.py --------------------------------------------------
    class Battery {
      constructor(spec, capacityFactor) {
        const capacity = spec.capacity_kwh * capacityFactor;
        this.socMin = (1 - spec.depth_of_discharge) * capacity;
        this.socMax = capacity;
        this.eff = Math.sqrt(spec.roundtrip_efficiency);
        this.powerStep = spec.power_kw * 0.25;
        this.soc = this.socMin;
        this.storedPv = 0;
        this.storedGrid = 0;
      }
      usable() { return this.soc - this.socMin; }
      charge(energy, fromPv, budget) {
        const b = budget === undefined ? this.powerStep : budget;
        const drawn = Math.min(energy, b, (this.socMax - this.soc) / this.eff);
        if (drawn <= 0) return 0;
        const stored = drawn * this.eff;
        this.soc += stored;
        if (fromPv) this.storedPv += stored; else this.storedGrid += stored;
        return drawn;
      }
      discharge(energy) {
        const delivered = Math.min(energy, this.powerStep, this.usable() * this.eff);
        if (delivered <= 0) return [0, 0];
        const drawn = delivered / this.eff;
        const total = this.usable();
        const pvFrac = total > 0 ? this.storedPv / total : 0;
        this.soc -= drawn;
        this.storedPv -= drawn * pvFrac;
        this.storedGrid -= drawn * (1 - pvFrac);
        if (this.storedPv < 0) this.storedPv = 0;
        if (this.storedGrid < 0) this.storedGrid = 0;
        return [delivered, pvFrac];
      }
    }

    // ---- dispatch/ ----------------------------------------------------------------
    // Plans are full-year typed arrays: slot permissions, B′'s discharge reserve and
    // grid-charge target (stored-energy thresholds) and one grid budget per day.
    function emptyPlan() {
      return {
        pvOk: new Uint8Array(n), gridOk: new Uint8Array(n), disOk: new Uint8Array(n),
        reserve: new Float64Array(n), target: new Float64Array(n).fill(Infinity), budgets: [],
      };
    }
    const dayBounds = dayStarts.concat([n]);

    function planSelfConsumption() {
      const plan = emptyPlan();
      plan.pvOk.fill(1);
      plan.disOk.fill(1);
      for (let i = 0; i < dayStarts.length; i++) plan.budgets.push(0);
      return plan;
    }

    // dispatch/price_optimized.py (strategy B′): same float64 operations in the same
    // order as the vectorised Python planner, one day (row block) at a time.
    function makePriceOptimized(spec) {
      const cfg = defaults.strategy_b || {};
      const nq = cfg.no_charge_quantile ?? 0.75;
      const k = pyRound((cfg.lookahead_hours ?? 12) / 0.25);
      const rte = spec.roundtrip_efficiency;
      const eff = Math.sqrt(rte);
      const step = spec.power_kw * 0.25;
      const usable = spec.capacity_kwh * spec.depth_of_discharge;
      const slotCap = Math.min(step, usable / eff);
      const cap = usable * eff;
      const maxLen = 2 * 104;
      const p = new Float64Array(maxLen), need = new Float64Array(maxLen);
      const pvRefill = new Float64Array(maxLen), gridRefill = new Float64Array(maxLen);
      const chargeOkH = new Uint8Array(maxLen), gridable = new Uint8Array(maxLen);
      const reqR = new Float64Array(maxLen), reqT = new Float64Array(maxLen);

      function chargeAllowed(buy, lo, hi, out, at, count) {
        const m = hi - lo;
        const ranked = Float64Array.from(buy.subarray(lo, hi)).sort();
        const topThr = ranked[Math.min(Math.trunc(m * nq), m - 1)];
        for (let j = 0; j < count; j++) out[at + j] = buy[lo + j] < topThr ? 1 : 0;
      }

      return function planYear(buy, pv, load) {
        const plan = emptyPlan();
        for (let i = 0; i < dayStarts.length; i++) {
          const lo = dayBounds[i], hi = dayBounds[i + 1];
          const nxt = i + 2 < dayBounds.length ? dayBounds[i + 2] : hi;
          const nd = hi - lo;
          const extra = k > 0 && nxt > hi ? Math.min(k, nxt - hi) : 0;
          const m = nd + extra;
          chargeAllowed(buy, lo, hi, chargeOkH, 0, nd);
          if (extra > 0) chargeAllowed(buy, hi, nxt, chargeOkH, nd, extra);
          for (let s = 0; s < m; s++) {
            const t = lo + s;
            p[s] = buy[t];
            const net = load[t] - pv[t];
            need[s] = Math.min(Math.max(net, 0), step);
            const pvIn = chargeOkH[s] ? Math.min(Math.max(-net, 0), slotCap) : 0;
            pvRefill[s] = pvIn * rte;
            gridRefill[s] = pvIn; // temporarily: PV intake (grid refill set below)
          }
          // Profitability gate: dearest strictly-later residual load.
          let laterMax = -Infinity;
          for (let s = m - 1; s >= 0; s--) {
            const g = chargeOkH[s] === 1 && laterMax * rte > p[s];
            gridable[s] = g ? 1 : 0;
            gridRefill[s] = g ? Math.max(slotCap - gridRefill[s], 0) * rte : 0;
            if (need[s] > 0 && p[s] > laterMax) laterMax = p[s];
          }
          // Backward walk: rows t < u (reserve: sinks dearer than t; target: sinks
          // profitable against charging at t), clipped to [0, cap] after each slot.
          reqR.fill(0, 0, nd);
          reqT.fill(0, 0, nd);
          for (let u = m - 1; u > 0; u--) {
            const pu = p[u], nu = need[u], gu = gridRefill[u], pvu = pvRefill[u];
            const tMax = Math.min(u, nd);
            for (let t = 0; t < tMax; t++) {
              const pt = p[t];
              let r = reqR[t] + (((pu > pt ? nu : 0) - (pu < pt * rte ? gu : 0)) - pvu);
              r = Math.min(r, cap);
              reqR[t] = Math.max(r, 0);
              let q = reqT[t] + (((pu > pt / rte ? nu : 0) - (pu < pt ? gu : 0)) - pvu);
              q = Math.min(q, cap);
              reqT[t] = Math.max(q, 0);
            }
          }
          for (let s = 0; s < nd; s++) {
            const t = lo + s;
            plan.pvOk[t] = chargeOkH[s];
            plan.gridOk[t] = gridable[s];
            plan.disOk[t] = 1;
            plan.reserve[t] = need[s] > 0 ? reqR[s] / eff : 0;
            plan.target[t] = gridable[s] ? reqT[s] / eff : 0;
          }
          plan.budgets.push(Infinity);
        }
        return plan;
      };
    }

    // ---- simulate.py ------------------------------------------------------------------
    function baselineCost(pv, load, prices) {
      let imp = 0, exp = 0;
      for (let t = 0; t < n; t++) {
        const net = load[t] - pv[t];
        imp += Math.max(net, 0) * prices.buy[t];
        exp += Math.max(-net, 0) * prices.sell[t];
      }
      return imp - exp;
    }

    // Year booking shared by A/B′ (runYear) and C (settleYear): one call per slot,
    // in slot order, exactly like the Python reference loop / account_year.
    function yearBook(bat, prices) {
      const { buy, sell, spotC, ttc } = prices;
      const eff = bat.eff;
      const lossC = 1 - eff, lossD = 1 / eff - 1;
      const acc = {
        cost: 0, sc: 0, arb: 0, tar: 0, imp: 0, exp: 0, charge: 0, discharge: 0, losses: 0,
      };
      acc.step = function (t, p, lo, pvs, res, cPv, cG, d, pvFrac) {
        if (d > 0) {
          const spotValue = d * spotC[t];
          acc.sc += spotValue * pvFrac;
          acc.arb += spotValue * (1 - pvFrac);
          acc.tar += d * ttc[t];
        } else if (cPv > 0 || cG > 0) {
          acc.sc += -(cPv * sell[t]);
          acc.arb += -(cG * spotC[t]);
          acc.tar += -(cG * ttc[t]);
        }
        const imp = res + cG - d;
        const exp = pvs - cPv;
        acc.cost += imp * buy[t] - exp * sell[t];
        if (cPv > 0 || cG > 0 || d > 0) {
          const c = cPv + cG;
          const stepLoss = c * lossC + d * lossD;
          acc.charge += c; acc.discharge += d; acc.losses += stepLoss;
          if (bat.soc < bat.socMin - tol || bat.soc > bat.socMax + tol) {
            throw new EnergyBalanceError(`SoC outside window at step ${t}`);
          }
          const err = p + imp - lo - exp - stepLoss - (c * eff - d / eff);
          if (err > tol || err < -tol) throw new EnergyBalanceError(`Energy balance violated at step ${t}`);
        }
        acc.imp += imp; acc.exp += exp;
      };
      acc.finish = function (baseline) {
        if (Math.abs(bat.socMin + acc.charge * eff - acc.discharge / eff - bat.soc) > tol * n) {
          throw new EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state");
        }
        if (Math.abs(bat.storedPv + bat.storedGrid - bat.usable()) > tol * n) {
          throw new EnergyBalanceError("Battery origin buckets diverged from SoC");
        }
        return {
          cost: acc.cost, baseline, sc: acc.sc, arb: acc.arb, tar: acc.tar, imp: acc.imp,
          exp: acc.exp, charge: acc.charge, discharge: acc.discharge, losses: acc.losses,
        };
      };
      return acc;
    }

    function runYear(pv, load, prices, plan, bat, baseline) {
      const { pvOk, gridOk, disOk, budgets, reserve, target } = plan;
      const eff = bat.eff, powerStep = bat.powerStep, socMin = bat.socMin;
      const book = yearBook(bat, prices);
      let dayI = -1, nextDayAt = 0, gridBudget = 0;
      for (let t = 0; t < n; t++) {
        if (t === nextDayAt) {
          dayI += 1;
          gridBudget = budgets[dayI];
          nextDayAt = dayI + 1 < dayStarts.length ? dayStarts[dayI + 1] : n + 1;
        }
        const lo = load[t], p = pv[t];
        const diff = p - lo;
        let pvs, res;
        if (diff > 0) { pvs = diff; res = 0; } else { pvs = 0; res = -diff; }
        let cPv = 0, cG = 0, d = 0, pvFrac = 0;
        if (pvs > 0 && pvOk[t]) cPv = bat.charge(pvs, true);
        if (gridOk[t] && gridBudget > 0) {
          const want = Math.min((target[t] - (bat.soc - socMin)) / eff, gridBudget);
          if (want > 0) cG = bat.charge(want, false, powerStep - cPv);
          if (cG > 0) gridBudget -= cG;
        }
        if (res > 0 && disOk[t] && cPv === 0 && cG === 0) {
          const spare = bat.soc - socMin - reserve[t];
          if (spare > 0) [d, pvFrac] = bat.discharge(Math.min(res, spare * eff));
        }
        book.step(t, p, lo, pvs, res, cPv, cG, d, pvFrac);
      }
      return book.finish(baseline === undefined ? baselineCost(pv, load, prices) : baseline);
    }

    // ---- degradation.py -----------------------------------------------------------------
    const EOL_SOH = manifest.degradation.eol_soh, SOH_FLOOR = manifest.degradation.soh_floor;
    const agingStart = () => ({ soh: [1], efc: [], calendarLoss: 0, cycleLoss: 0 });
    function agingAdvance(path, efc, calendarRate, cycleLife) {
      const soh = path.soh[path.soh.length - 1];
      const cyc = Math.max(efc, 0) * (1 - EOL_SOH) / cycleLife;
      const room = Math.max(soh - SOH_FLOOR, 0);
      const calA = Math.min(calendarRate, room);
      const cycA = Math.min(cyc, room - calA);
      path.efc.push(efc);
      path.soh.push(soh - calA - cycA);
      path.calendarLoss += calA;
      path.cycleLoss += cycA;
    }
    function endOfLifeYear(soh) {
      for (let i = 1; i < soh.length; i++) if (soh[i] <= EOL_SOH + 1e-12) return i;
      return null;
    }
    function cycles(dischargeKwh, bat, extra) {
      if (extra) dischargeKwh += extra; // ancillary: activated energy adds wear
      const usable = bat.socMax - bat.socMin;
      return usable <= 0 ? 0 : Math.max(dischargeKwh / bat.eff, 0) / usable;
    }

    // simulate.LifetimeInputs: PV/load series and per-year prices (memoised per shift).
    function lifetimeInputs(req) {
      const spot = cols["spot_" + req.site.price_area];
      const pv = new Float64Array(n);
      if (req.pv) {
        const prof = cols["pv_" + req.pv.orientation];
        for (let t = 0; t < n; t++) pv[t] = prof[t] * req.pv.kwp;
      }
      const shares = cols["cons_" + req.consumption.profile];
      // numpy's arr.sum() (pairwise): the load must match bit for bit, since
      // strategy C's discrete DP decisions amplify last-bit differences.
      const scale = req.consumption.annual_kwh / pairwiseSum(shares, 0, n);
      const load = new Float64Array(n);
      for (let t = 0; t < n; t++) load[t] = shares[t] * scale;

      const scenario = req.scenario.tax_scenario;
      const y1 = buildPrices(spot, req.site, scenario, startYear);
      const elafY1 = elafgiftForYear(scenario, startYear);
      const energinetY1 = energinetForYear(startYear);
      const zeros = new Float64Array(n);
      const byDelta = new Map();
      function year(off) {
        const delta = ((elafgiftForYear(scenario, startYear + off) - elafY1)
          + (energinetForYear(startYear + off) - energinetY1)) * vat;
        let shared = byDelta.get(delta);
        if (shared === undefined) {
          const prices = delta === 0 ? y1 : {
            buy: y1.buy.map((v) => v + delta), sell: y1.sell, spotC: y1.spotC,
            ttc: y1.ttc.map((v) => v + delta),
          };
          shared = { delta, prices, noPv: baselineCost(zeros, load, prices), base: baselineCost(pv, load, prices) };
          byDelta.set(delta, shared);
        }
        return shared;
      }
      const regimeKey = (off) => (elafgiftForYear(scenario, startYear + off) - elafY1)
        + (energinetForYear(startYear + off) - energinetY1);
      return {
        pv, load, year, regimeKey,
        calendarRate: req.battery.calendar_degradation_pct_yr / 100,
        cycleLife: req.battery.cycle_life,
        battery: (soh) => new Battery(req.battery, soh),
        anc: req.ancillary ? ancPlan(req) : null, // ancillary: reservation (ancillary_sim.py)
      };
    }

    function simulateLifetime(req, life) {
      const planB = makePriceOptimized(req.battery);
      const planA = planSelfConsumption();
      const plansB = new Map(); // B′ is re-planned per price level (profitability gate)
      const names = ["self_consumption", "price_optimized"];
      const years = { self_consumption: [], price_optimized: [] };
      const aging = { self_consumption: agingStart(), price_optimized: agingStart() };
      const noPvYears = [];
      const runs = new Map(); // (strategy, SoH, price shift): identical inputs, identical result
      for (let off = 0; off < req.battery.lifetime_years; off++) {
        const shared = life.year(off);
        noPvYears.push(shared.noPv);
        for (const name of names) {
          const path = aging[name];
          const soh = path.soh[path.soh.length - 1];
          const key = name + "|" + soh + "|" + shared.delta;
          let entry = runs.get(key);
          if (entry === undefined) {
            let plan = planA;
            if (name === "price_optimized") {
              plan = plansB.get(shared.delta);
              if (plan === undefined) {
                plan = planB(shared.prices.buy, life.pv, life.load);
                plansB.set(shared.delta, plan);
              }
            }
            const bat = life.battery(soh);
            const run = life.anc
              ? runYearReserved(life.pv, life.load, shared.prices, plan, bat, shared.base, life.anc)
              : runYear(life.pv, life.load, shared.prices, plan, bat, shared.base);
            entry = { run, efc: cycles(run.discharge, bat, life.anc && life.anc.extraDischarge) };
            runs.set(key, entry);
          }
          years[name].push({ ...entry.run });
          agingAdvance(path, entry.efc, life.calendarRate, life.cycleLife);
        }
      }
      return { years, noPvYears, aging };
    }

    // ---- dispatch/optimal.py + optimal_lifetime.py (strategy C) -------------------------
    const OPT = manifest.optimal_config;
    const EPS = 1e-9;
    let decisionsCache = null;
    function decisionPoints() {
      if (decisionsCache) return decisionsCache;
      const out = [];
      for (let i = 0; i < dayStarts.length; i++) {
        const lo = dayBounds[i], hi = dayBounds[i + 1];
        let d = hi;
        for (let t = lo; t < hi; t++) if (hour[t] >= OPT.decision_hour) { d = t; break; }
        out.push(d);
      }
      decisionsCache = out;
      return out;
    }

    function lowerQuantilePrice(values, q) {
      const v = Float64Array.from(values).sort();
      const pos = q * (v.length - 1);
      const lo = Math.floor(pos);
      const hi = Math.min(lo + 1, v.length - 1);
      return v[lo] + (v[hi] - v[lo]) * (pos - lo);
    }

    function loadForecast(load) {
      const days = Math.max(OPT.load_forecast_days, 1);
      const acc = new Float64Array(n);
      for (let k = 2; k < 2 + days; k++) {
        const shift = k * 96;
        for (let t = 0; t < n; t++) acc[t] += load[(((t - shift) % n) + n) % n];
      }
      for (let t = 0; t < n; t++) acc[t] /= days;
      return acc;
    }

    function pvForecast(pv) {
      const factor = cols.pv_forecast_factor;
      const out = new Float64Array(n);
      for (let t = 0; t < n; t++) out[t] = pv[t] * factor[t];
      return out;
    }

    // Rolling-horizon DP (MPC): one backward pass per daily problem; the targets of
    // problem r are executed until problem r+1 starts (rolling_targets/solve_batched).
    function rollingTargets(buy, sell, pvFc, loadFc, bat, extraDays, lim) {
      const nd = dayStarts.length;
      const decisions = decisionPoints();
      const dayEnds = dayBounds.slice(1);
      const starts = [0], ends = [dayEnds[Math.min(extraDays, nd - 1)]];
      for (let d = 0; d < nd - 1; d++) {
        starts.push(decisions[d]);
        ends.push(dayEnds[Math.min(d + 1 + extraDays, nd - 1)]);
      }
      const res = new Float64Array(n), sur = new Float64Array(n);
      for (let t = 0; t < n; t++) {
        const net = loadFc[t] - pvFc[t];
        res[t] = Math.max(net, 0);
        sur[t] = Math.max(-net, 0);
      }
      const K = Math.max(Math.trunc(OPT.soc_levels), 2);
      const socMin = bat.socMin, span = bat.socMax - bat.socMin;
      const dE = span > 0 ? span / (K - 1) : 1;
      const invDE = 1 / dE;
      const y = new Float64Array(K);
      for (let k = 0; k < K; k++) y[k] = socMin + dE * k;
      const eta = bat.eff;
      let P = bat.powerStep, Pd = bat.powerStep, hi = eta * P;
      const wear = OPT.wear_cost_dkk_kwh, q = OPT.terminal_value_quantile;
      const yDis = new Float64Array(n), yPv = new Float64Array(n), yGrid = new Float64Array(n);
      let V = new Float64Array(K), Vn = new Float64Array(K), Vp = new Float64Array(K);
      const interp = (pos) => {
        let u = (pos - socMin) * invDE;
        if (u < 0) u = 0; else if (u > K - 1) u = K - 1;
        let i0 = Math.trunc(u);
        if (i0 > K - 2) i0 = K - 2;
        const v0 = V[i0];
        return v0 + (u - i0) * (V[i0 + 1] - v0);
      };
      for (let r = 0; r < starts.length; r++) {
        const a = starts[r], e = ends[r];
        const execEnd = r + 1 < starts.length ? starts[r + 1] : n;
        let tv = 0;
        if (q > 0 && e < n) tv = Math.max(lowerQuantilePrice(buy.subarray(a, e), q), 0) * eta;
        for (let k = 0; k < K; k++) V[k] = -tv * (y[k] - socMin);
        for (let t = e - 1; t >= a; t--) {
          const b = buy[t], rr = res[t], su = sur[t];
          if (lim) { // ancillary: per-step caps, penalised SoC window after the step
            P = lim.charge[t]; Pd = lim.discharge[t]; hi = eta * P;
            const wl = lim.lo[t], wh = lim.hi[t];
            for (let k = 0; k < K; k++) {
              let pen = Math.max(wl - y[k], 0);
              pen += Math.max(y[k] - wh, 0);
              Vp[k] = V[k] + WINDOW_PENALTY * pen;
            }
            const t2 = V; V = Vp; Vp = t2;
          }
          const sl = Math.min(sell[t], b);
          const sigG = b / eta, sigPv = sl / eta, sigD = (b - wear) * eta;
          // Targets: argmin of sigma*y + V(y); ties -> least activity.
          let best = Infinity, kd = 0;
          for (let k = K - 1; k >= 0; k--) {
            const v = sigD * y[k] + V[k];
            if (v < best) { best = v; kd = k; }
          }
          best = Infinity;
          let kp = 0;
          for (let k = 0; k < K; k++) {
            const v = sigPv * y[k] + V[k];
            if (v < best) { best = v; kp = k; }
          }
          best = Infinity;
          let kg = 0;
          for (let k = 0; k < K; k++) {
            const v = sigG * y[k] + V[k];
            if (v < best) { best = v; kg = k; }
          }
          const yd = y[kd], yp = y[kp], yg = y[kg];
          if (t < execEnd) { yDis[t] = yd; yPv[t] = yp; yGrid[t] = yg; }
          const lo = -Math.min(Pd, rr) / eta;
          const a2 = eta * Math.min(su, P);
          for (let k = 0; k < K; k++) {
            const s = y[k];
            const dd = Math.min(Math.max(yd - s, lo), 0);
            const dp = Math.min(Math.max(yp - s, 0), a2);
            const dg = Math.min(Math.max(yg - s, a2), hi) - a2;
            const costD = sigD * dd + interp(s + dd);
            const costC = (sigPv * dp + sigG * dg) + interp((s + dp) + dg);
            Vn[k] = Math.min(costD, costC);
          }
          const tmp = V; V = Vn; Vn = tmp;
        }
      }
      return { yDis, yPv, yGrid };
    }

    // settle_year: execute the target policy against actual PV/load with the Battery.
    function settleYear(pv, load, prices, tg, bat, baseline, lim) {
      const eff = bat.eff;
      let P = bat.powerStep, Pd = bat.powerStep, hi = eff * P;
      const buy = prices.buy;
      const book = yearBook(bat, prices);
      for (let t = 0; t < n; t++) {
        const p = pv[t], lo = load[t];
        const diff = p - lo;
        const pvs = diff > 0 ? diff : 0, res = diff > 0 ? 0 : -diff;
        const s = bat.soc;
        let yD = tg.yDis[t], yP = tg.yPv[t], yG = tg.yGrid[t];
        if (lim) { // ancillary: targets inside the reserved window, per-step caps
          P = lim.charge[t]; Pd = lim.discharge[t]; hi = eff * P;
          yD = Math.max(yD, lim.lo[t]);
          yP = Math.min(yP, lim.hi[t]);
          yG = Math.min(Math.max(yG, lim.lo[t]), lim.hi[t]);
        }
        let dd = yD - s;
        const low = -Math.min(Pd, res) / eff;
        dd = dd > 0 ? 0 : Math.max(dd, low);
        const a2 = eff * Math.min(pvs, P);
        let dp = yP - s;
        dp = dp < 0 ? 0 : Math.min(dp, a2);
        let dg = yG - s;
        dg = (dg < a2 ? a2 : Math.min(dg, hi)) - a2;
        let dc = dp + dg;
        if (dd < -EPS && dc > EPS) {
          if (buy[t] < 0) dd = 0; else dc = 0;
        }
        let cPv = 0, cG = 0, d = 0, frac = 0;
        if (dc > EPS) {
          const want = dc / eff;
          const wantPv = Math.min(pvs, want);
          if (wantPv > 0) cPv = bat.charge(wantPv, true, P);
          const wantG = want - wantPv;
          if (wantG > EPS) cG = bat.charge(wantG, false, P - cPv);
        } else if (dd < -EPS && res > 0) {
          [d, frac] = bat.discharge(Math.min(-dd * eff, res, Pd));
        }
        if (d > res + tol) throw new EnergyBalanceError("Battery export to the grid");
        book.step(t, p, lo, pvs, res, cPv, cG, d, frac);
      }
      return book.finish(baseline);
    }

    function wantsOptimal(req) {
      const flag = req.scenario.optimal_dispatch;
      if (flag === undefined || flag === null) return [req.pv !== null, "pv"];
      return [Boolean(flag), "requested"];
    }

    function exactYears(life, years) {
      const out = [];
      if (!OPT.lifetime_sampling) { for (let k = 0; k < years; k++) out.push(k); return out; }
      const keys = Array.from({ length: years }, (_, k) => life.regimeKey(k));
      let k = 0;
      while (k < years) {
        let j = k;
        while (j + 1 < years && keys[j + 1] === keys[k]) j += 1;
        if (!out.includes(k)) out.push(k);
        if (!out.includes(j)) out.push(j);
        k = j + 1;
      }
      return out.sort((a, b) => a - b);
    }

    function simulateOptimalLifetime(req, life) {
      const pvFc = req.pv ? pvForecast(life.pv) : life.pv;
      const loadFc = loadForecast(life.load);
      const solve = (k, soh) => {
        const shared = life.year(k);
        const bat = life.battery(soh);
        const lim = life.anc ? ancLimits(life.anc, bat) : null;
        const tg = rollingTargets(shared.prices.buy, shared.prices.sell, pvFc, loadFc, bat, 0, lim);
        return settleYear(life.pv, life.load, shared.prices, tg, bat, shared.base, lim);
      };
      const years = req.battery.lifetime_years;
      const exact = exactYears(life, years);
      const aging = agingStart();
      const solved = new Map();
      const out = [];
      for (let k = 0; k < years; k++) {
        const soh = aging.soh[aging.soh.length - 1];
        let run;
        if (exact.includes(k)) {
          if (!solved.has(k)) solved.set(k, solve(k, soh));
          run = solved.get(k);
        } else {
          const lo = Math.max(...exact.filter((e) => e < k));
          const hi = Math.min(...exact.filter((e) => e > k));
          if (!solved.has(hi)) {
            // Project the state of health at `hi` with year `lo`'s cycles.
            const projected = { soh: aging.soh.slice(), efc: aging.efc.slice(), calendarLoss: 0, cycleLoss: 0 };
            for (let j = k; j < hi; j++) agingAdvance(projected, aging.efc[lo], life.calendarRate, life.cycleLife);
            solved.set(hi, solve(hi, projected.soh[projected.soh.length - 1]));
          }
          const a = solved.get(lo), b = solved.get(hi), w = (k - lo) / (hi - lo);
          run = { baseline: a.baseline + w * (b.baseline - a.baseline) };
          for (const key of KEYS) run[key] = a[key] + w * (b[key] - a[key]);
        }
        out.push(run);
        agingAdvance(aging, cycles(run.discharge, life.battery(soh), life.anc && life.anc.extraDischarge),
          life.calendarRate, life.cycleLife);
      }
      return { years: out, exactYears: exact.map((k) => k + 1), aging };
    }


    // ---- ancillary.py + ancillary_sim.py (systemydelser via an aggregator) ------------
    const ANC = manifest.ancillary;
    const WINDOW_PENALTY = 100.0;
    const floorTenth = (v) => Math.floor(v * 10 + 1e-9) / 10;
    function ancMaxKw(m, chargeKw, dischargeKw, usable, eff) {
      const limits = [];
      if (m.power_up_factor > 0) limits.push(dischargeKw / m.power_up_factor);
      if (m.power_down_factor > 0) limits.push(chargeKw / m.power_down_factor);
      const perKw = m.energy_up_hours / eff + m.energy_down_hours * eff;
      if (perKw > 0) limits.push(usable / perKw);
      return limits.length ? Math.min(...limits) : 0;
    }

    function ancPlan(req) {
      const spec = req.ancillary, bat = req.battery;
      const m = ANC.markets[spec.market];
      const eff = Math.sqrt(bat.roundtrip_efficiency);
      const cap = ancMaxKw(m, bat.power_kw, bat.power_kw, bat.capacity_kwh * bat.depth_of_discharge, eff);
      let c, source;
      if (spec.reserved_kw === null) {
        c = floorTenth(Math.min(Math.min(bat.power_kw, bat.power_kw) * ANC.default_power_share, cap));
        source = "default";
      } else if (spec.reserved_kw > cap + 1e-9) {
        c = floorTenth(cap);
        source = "clamped";
      } else {
        c = spec.reserved_kw;
        source = "requested";
      }
      const mask = new Uint8Array(n);
      let count = 0;
      for (let t = 0; t < n; t++) {
        const h = hour[t], wd = cols.weekday[t];
        const inHours = spec.start_hour < spec.end_hour
          ? h >= spec.start_hour && h < spec.end_hour
          : h >= spec.start_hour || h < spec.end_hour;
        const inDays = spec.days === "weekdays" ? wd < 5 : spec.days === "weekends" ? wd >= 5 : true;
        if (inHours && inDays) { mask[t] = 1; count += 1; }
      }
      const wmask = new Uint8Array(n);
      for (let t = 0; t < n; t++) wmask[t] = mask[t] || (t + 1 < n && mask[t + 1]) ? 1 : 0;
      const up = c * m.activation_up * 0.25, down = c * m.activation_down * 0.25;
      return {
        spec, market: m, eff, mask, wmask, count, limits: new Map(),
        res: {
          reservedKw: c, source, powerUp: c * m.power_up_factor, powerDown: c * m.power_down_factor,
          energyUp: c * m.energy_up_hours, energyDown: c * m.energy_down_hours,
        },
        activationUp: up, activationDown: down,
        extraDischarge: up * count + (down * count) * bat.roundtrip_efficiency,
      };
    }

    function ancLimits(plan, bat) {
      const key = [bat.socMin, bat.socMax, bat.powerStep].join("|");
      let lim = plan.limits.get(key);
      if (lim) return lim;
      const r = plan.res, eff = bat.eff, usable = bat.socMax - bat.socMin;
      const floor = Math.min(r.energyUp / eff, usable);
      const margin = Math.min(r.energyDown * eff, usable - floor);
      const ps = bat.powerStep;
      const cRes = Math.max(ps - r.powerDown * 0.25, 0), dRes = Math.max(ps - r.powerUp * 0.25, 0);
      lim = {
        charge: new Float64Array(n), discharge: new Float64Array(n),
        lo: new Float64Array(n), hi: new Float64Array(n),
      };
      for (let t = 0; t < n; t++) {
        lim.charge[t] = plan.mask[t] ? cRes : ps;
        lim.discharge[t] = plan.mask[t] ? dRes : ps;
        lim.lo[t] = plan.wmask[t] ? bat.socMin + floor : bat.socMin;
        lim.hi[t] = plan.wmask[t] ? bat.socMax - margin : bat.socMax;
      }
      plan.limits.set(key, lim);
      return lim;
    }

    // ReservationPlan.dispatch: A/B′ rules with per-slot caps and SoC window.
    function runYearReserved(pv, load, prices, plan, bat, baseline, anc) {
      const lim = ancLimits(anc, bat);
      const { pvOk, gridOk, disOk, budgets, reserve, target } = plan;
      const eff = bat.eff, socMin = bat.socMin;
      const book = yearBook(bat, prices);
      let soc = bat.soc, spv = bat.storedPv, sgr = bat.storedGrid;
      let dayI = -1, nextDayAt = 0, gb = 0;
      for (let t = 0; t < n; t++) {
        if (t === nextDayAt) {
          dayI += 1;
          gb = budgets[dayI];
          nextDayAt = dayI + 1 < dayStarts.length ? dayStarts[dayI + 1] : n + 1;
        }
        const lo = load[t], p = pv[t];
        const diff = p - lo;
        let pvs, res;
        if (diff > 0) { pvs = diff; res = 0; } else { pvs = 0; res = -diff; }
        const wl = lim.lo[t], wh = lim.hi[t], ps = lim.charge[t];
        let cPv = 0, cG = 0, d = 0, pvFrac = 0;
        if (pvs > 0 && pvOk[t]) {
          let drawn = Math.min(pvs, ps);
          const headroom = (wh - soc) / eff;
          if (headroom < drawn) drawn = headroom;
          if (drawn > 0) { const stored = drawn * eff; soc += stored; spv += stored; cPv = drawn; }
        }
        let want = 0;
        if (gb > 0 && gridOk[t]) {
          want = (target[t] - (soc - socMin)) / eff;
          if (gb < want) want = gb;
        }
        const need = (wl - soc) / eff; // top up to the reservoir floor
        if (need > want) want = need;
        if (want > 0) {
          const drawn = Math.min(want, ps - cPv, (wh - soc) / eff);
          if (drawn > 0) {
            const stored = drawn * eff;
            soc += stored; sgr += stored; cG = drawn;
            if (gb > 0) { gb -= drawn; if (gb < 0) gb = 0; }
          }
        }
        if (!(cPv > 0 || cG > 0) && res > 0 && disOk[t]) {
          const usable = soc - socMin;
          let keep = wl - socMin;
          if (reserve[t] > keep) keep = reserve[t];
          let delivered = Math.min(res, lim.discharge[t]);
          const spare = (usable - keep) * eff;
          if (spare < delivered) delivered = spare;
          if (delivered > 0) {
            const drawn = delivered / eff;
            const frac = spv / usable;
            soc -= drawn;
            spv -= drawn * frac;
            sgr -= drawn * (1 - frac);
            if (spv < 0) spv = 0;
            if (sgr < 0) sgr = 0;
            d = delivered; pvFrac = frac;
          }
        }
        bat.soc = soc; bat.storedPv = spv; bat.storedGrid = sgr;
        book.step(t, p, lo, pvs, res, cPv, cG, d, pvFrac);
      }
      return book.finish(baseline);
    }

    function ancActivationCost(anc, life, prices) {
      if (anc.count === 0) return 0;
      let meterSum = 0, buySum = 0;
      for (let t = 0; t < n; t++) {
        if (!anc.mask[t]) continue;
        meterSum += (life.load[t] - life.pv[t]) > 0 ? prices.buy[t] : prices.sell[t];
        buySum += prices.buy[t];
      }
      const avgBuy = buySum / anc.count;
      const up = anc.activationUp * anc.count, down = anc.activationDown * anc.count;
      const eff = anc.eff;
      const drift = up / eff - down * eff;
      const driftCost = drift > 0 ? drift / eff * avgBuy : drift * eff * avgBuy;
      return (anc.activationDown - anc.activationUp) * meterSum + driftCost;
    }

    const ANC_DATASETS = {
      fcr_dk1: "FcrDK1", fcr_d_up_dk2: "FcrNdDK2", fcr_d_down_dk2: "FcrNdDK2", fcr_n_dk2: "FcrNdDK2",
    };
    function ancHoursDa(spec) {
      const pad = (h) => String(h).padStart(2, "0");
      const hours = spec.start_hour === 0 && spec.end_hour === 24
        ? "hele døgnet" : `kl. ${pad(spec.start_hour)}–${pad(spec.end_hour % 24)}`;
      const days = { all: "alle dage", weekdays: "på hverdage", weekends: "i weekenden" }[spec.days];
      return `${hours} ${days}`;
    }
    function ancAssumptions(anc, block, bat) {
      const r = anc.res, m = anc.market, spec = anc.spec;
      const fee = spec.fixed_fee_dkk_yr > 0
        ? ` og tager et fast gebyr på ${fmtNumber(spec.fixed_fee_dkk_yr)} kr./år` : "";
      const lines = [
        `Systemydelser: ${m.label_da} via en aggregator, der samler mange batterier og byder ` +
          `dem ind hos Energinet (mindste bud ${fmtNumber(m.min_bid_mw, 1)} MW — en husstand ` +
          `kan ikke byde selv). ${fmtNumber(r.reservedKw, 1)} kW reserveret ` +
          `${ancHoursDa(spec)} (${fmtNumber(block.reserved_hours_per_year)} timer/år); ` +
          `aggregatoren beholder ${fmtPercent(spec.aggregator_share * 100)} af betalingen${fee}.`,
        "Systemydelser — reservation: i de reserverede timer må husstandens styring kun lade med " +
          `${fmtNumber(Math.max(bat.power_kw - r.powerDown, 0), 1)} kW og aflade med ` +
          `${fmtNumber(Math.max(bat.power_kw - r.powerUp, 0), 1)} kW, og batteriet holder ` +
          `${fmtNumber(r.energyUp, 1)} kWh klar til op-regulering og ` +
          `${fmtNumber(r.energyDown, 1)} kWh fri plads til ned-regulering (Energinets ` +
          "krav til effekt og energi, inkl. LER-tillæg). Falder batteriet under det, lades der " +
          "op fra nettet. Hovedtallene er uden systemydelser; afsnittet om systemydelser sammenligner " +
          "hver styring med og uden reservationen.",
        "Systemydelser — pris: historiske timepriser for kapacitet i " +
          `${ANC.reference_year} (Energi Data Service, ` +
          `${ANC_DATASETS[m.price_column] || m.price_column}), gennemsnit ` +
          `${fmtNumber(block.capacity_price_avg_dkk_mw_h)} kr./MW/time i de reserverede timer, ` +
          `skaleret med ${fmtNumber(block.year1_price_scale, 2)} til prisniveauet i 2026. ` +
          `Antagelse, ikke en prognose: prisen falder derefter ${fmtPercent(ANC.annual_decline * 100)} ` +
          `om året mod ${fmtPercent(ANC.floor_share * 100)} af 2026-niveauet, fordi flere batterier ` +
          "byder ind; priserne er allerede faldet kraftigt siden 2024.",
        "Systemydelser — aktiveret energi: forventet " +
          `${fmtPercent(m.activation_up * 100, 2)} op og ${fmtPercent(m.activation_down * 100, 2)} ` +
          "ned af den reserverede effekt (Energinets belastningsfaktor 2025), ca. " +
          `${fmtNumber(block.activation_kwh_up_per_year)} kWh op og ` +
          `${fmtNumber(block.activation_kwh_down_per_year)} kWh ned om året. Energien går ` +
          "gennem husstandens måler og er værdisat til husstandens egne priser inkl. afgifter " +
          "(forsigtigt skøn); tab og ekstra slid på batteriet er medregnet.",
        "Systemydelser — skat og aftale: indtægten kan være skattepligtig, og skat er ikke " +
          "fratrukket. Vilkår (andel, gebyr, binding) varierer mellem aggregatorer; tjek aftalen.",
      ];
      if (r.source === "clamped") {
        lines.push(
          `Systemydelser: ønsket ${fmtNumber(spec.reserved_kw || 0, 1)} kW er begrænset til ` +
            `${fmtNumber(r.reservedKw, 1)} kW (batteriets effekt og energi).`,
        );
      }
      return lines;
    }

    // run_ancillary_simulation: base (no reservation) vs. core (reserved) + the block.
    function runAncillary(req, options) {
      const plain = { ...req };
      delete plain.ancillary;
      const base = runCore(plain, options);
      const core = runCore(req, options);
      const life = core.life, anc = life.anc, spec = anc.spec, r = anc.res, m = anc.market;
      const result = base.result; // headline: the battery alone
      const deg = (st, key) => (st.degradation ? st.degradation[key] : null);
      const horizon = req.battery.lifetime_years, rate = req.scenario.discount_rate;
      const priceCol = cols["anc_" + m.price_column];
      const mw = r.reservedKw / 1000;
      let grossRef = 0, priceSum = 0;
      for (let t = 0; t < n; t++) {
        if (!anc.mask[t]) continue;
        grossRef += priceCol[t] * (mw * 0.25);
        priceSum += priceCol[t];
      }
      const avg = ANC.yearly_average[m.price_column] || {};
      const ref = avg[String(manifest.reference_year)], cur = avg[String(startYear)];
      const scale = !ref || cur === undefined || cur === null || ref <= 0 ? 1.0 : cur / ref;
      const factors = [];
      let g = 1.0;
      for (let k = 0; k < horizon; k++) {
        factors.push(scale * (ANC.floor_share + (1 - ANC.floor_share) * g));
        g = g * (1 - ANC.annual_decline);
      }
      const revenue = factors.map((f) => grossRef * f * (1 - spec.aggregator_share) - spec.fixed_fee_dkk_yr);
      const activation = [];
      for (let k = 0; k < horizon; k++) activation.push(ancActivationCost(anc, life, life.year(k).prices));
      const net = revenue.map((v, k) => v - activation[k]);
      const netAvg = sum(net) / horizon;
      let ancNpv = 0;
      net.forEach((v, k) => { ancNpv += v / Math.pow(1 + rate, k + 1); });
      const effects = {};
      for (const [name, withS] of Object.entries(core.result.strategies)) {
        const without = base.result.strategies[name];
        if (without === undefined) continue;
        const w1 = without.year1.savings_total_dkk, r1 = withS.year1.savings_total_dkk;
        const wa = without.lifetime.savings_total_dkk / horizon;
        const ra = withS.lifetime.savings_total_dkk / horizon;
        const totalAvg = ra + netAvg;
        effects[name] = {
          savings_without_dkk_year1: w1,
          savings_with_dkk_year1: r1,
          lost_value_dkk_year1: w1 - r1,
          savings_without_dkk_avg: wa,
          savings_with_dkk_avg: ra,
          lost_value_dkk_avg: wa - ra,
          net_gain_dkk_year1: net[0] - (w1 - r1),
          net_gain_dkk_avg: netAvg - (wa - ra),
          total_with_ancillary_dkk_avg: totalAvg,
          payback_years_with_ancillary: payback(req.battery.price_dkk_installed, totalAvg, horizon),
          npv_dkk_with_ancillary: withS.npv_dkk + ancNpv,
          equivalent_full_cycles_avg_without: deg(without, "equivalent_full_cycles_avg"),
          equivalent_full_cycles_avg_with: deg(withS, "equivalent_full_cycles_avg"),
          soh_end_of_life_pct_without: deg(without, "soh_end_of_life_pct"),
          soh_end_of_life_pct_with: deg(withS, "soh_end_of_life_pct"),
        };
      }
      const block = {
        market: spec.market,
        label_da: m.label_da,
        direction: m.direction,
        reserved_kw: r.reservedKw,
        reserved_kw_source: r.source,
        power_up_kw: r.powerUp,
        power_down_kw: r.powerDown,
        reservoir_up_kwh: r.energyUp,
        reservoir_down_kwh: r.energyDown,
        reserved_hours_per_year: anc.count * 0.25,
        min_bid_mw: m.min_bid_mw,
        aggregator_share: spec.aggregator_share,
        fixed_fee_dkk_yr: spec.fixed_fee_dkk_yr,
        capacity_price_avg_dkk_mw_h: anc.count ? priceSum / anc.count : 0,
        year1_price_scale: scale,
        price_factor_by_year: factors,
        revenue_gross_dkk_year1: grossRef * factors[0],
        revenue_net_dkk_year1: revenue[0],
        revenue_net_dkk_avg: sum(revenue) / horizon,
        revenue_net_dkk_by_year: revenue,
        activation_kwh_up_per_year: anc.activationUp * anc.count,
        activation_kwh_down_per_year: anc.activationDown * anc.count,
        activation_cost_dkk_year1: activation[0],
        activation_cost_dkk_avg: sum(activation) / horizon,
        ancillary_net_dkk_year1: net[0],
        ancillary_net_dkk_avg: netAvg,
        strategies: effects,
      };
      result.assumptions = result.assumptions.concat(ancAssumptions(anc, block, req.battery));
      result.input_echo = req;
      result.ancillary = block;
      return result;
    }

    // check_ancillary (request-level validation of AncillarySpec).
    function ancValidate(req, errors) {
      const spec = req.ancillary;
      const loc = ["body", "request", "ancillary"];
      const m = ANC.markets[spec.market];
      if (m === undefined) return;
      const err = (msg) => errors.push({ loc, msg });
      if (!m.available) {
        err(`Value error, ancillary.market: ${spec.market} is not available to households (${m.reason_da})`);
        return;
      }
      if (m.price_area !== req.site.price_area) {
        err(`Value error, ancillary.market: ${spec.market} is only offered in ${m.price_area}`);
        return;
      }
      if (spec.start_hour === spec.end_hour) {
        err("Value error, ancillary: start_hour and end_hour give an empty window");
        return;
      }
      const b = req.battery;
      const eff = Math.sqrt(b.roundtrip_efficiency);
      const cap = ancMaxKw(m, b.power_kw, b.power_kw, b.capacity_kwh * b.depth_of_discharge, eff);
      if (spec.reserved_kw !== null && spec.reserved_kw > cap + 1e-9) {
        err(`Value error, ancillary.reserved_kw: at most ${floorTenth(cap).toFixed(1)} kW for this battery`);
        return;
      }
      const dflt = floorTenth(Math.min(b.power_kw * ANC.default_power_share, cap));
      if ((spec.reserved_kw !== null ? spec.reserved_kw : dflt) < 0.1) {
        err("Value error, ancillary: the battery is too small to reserve at least 0.1 kW");
      }
    }

    // ---- economics.py ----------------------------------------------------------------
    const KEYS = ["cost", "sc", "arb", "tar", "imp", "exp", "charge", "discharge", "losses"];
    function blend(b, a, f) {
      const out = { baseline: b.baseline };
      for (const k of KEYS) out[k] = a[k] + f * (b[k] - a[k]);
      return out;
    }
    function aggregate(runs) {
      const out = { baseline: 0 };
      for (const k of KEYS) out[k] = 0;
      for (const r of runs) { out.baseline += r.baseline; for (const k of KEYS) out[k] += r[k]; }
      return out;
    }
    const total = (r) => r.baseline - r.cost;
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
      return y <= horizon ? Number(pyFixed(y, 1)) : null;
    }
    function sum(values) {
      let s = 0;
      for (const v of values) s += v;
      return s;
    }
    function npv(price, savings, rate) {
      let v = -price;
      savings.forEach((s, y) => { v += s / Math.pow(1 + rate, y + 1); });
      return v;
    }
    // Interval ends are ordered: with cycle aging the unscaled run can earn less.
    const sorted2 = (a, b) => (b < a ? [b, a] : [a, b]);
    function degradationSummary(path, cycleLife) {
      const eol = endOfLifeYear(path.soh);
      const totalEfc = sum(path.efc);
      return {
        soh_by_year_pct: path.soh.slice(0, -1).map((v) => Number(pyFixed(v * 100, 3))),
        soh_end_of_life_pct: path.soh[path.soh.length - 1] * 100,
        equivalent_full_cycles_year1: path.efc[0],
        equivalent_full_cycles_avg: totalEfc / path.efc.length,
        equivalent_full_cycles_total: totalEfc,
        cycle_life_used_pct: totalEfc / cycleLife * 100,
        capacity_loss_calendar_pct: path.calendarLoss * 100,
        capacity_loss_cycle_pct: path.cycleLoss * 100,
        end_of_life_threshold_pct: EOL_SOH * 100,
        end_of_life_year: eol,
        reaches_end_of_life: eol !== null,
      };
    }
    function economics(name, headline, upper, req, aging) {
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
    // pv_ownership.py: existing panels are a sunk cost (no PV / package case).
    const pvIsExisting = (req) => req.pv !== null && req.pv.ownership === "existing";

    function pvEconomics(req, years, noPvYears) {
      if (!req.pv || req.pv.price_dkk_installed === null) return null;
      if (pvIsExisting(req)) return null;
      const horizon = req.battery.lifetime_years, rate = req.scenario.discount_rate;
      const price = req.pv.price_dkk_installed;
      const withPv = years.self_consumption.map((y) => y.baseline);
      const savings = noPvYears.map((wo, i) => wo - withPv[i]);
      const avg = sum(savings) / horizon;
      return {
        price_dkk_installed: price,
        cost_without_pv_dkk_year1: noPvYears[0],
        cost_with_pv_only_dkk_year1: withPv[0],
        savings_dkk_year1: savings[0],
        savings_dkk_avg: avg,
        payback_years: payback(price, avg, horizon),
        npv_dkk: npv(price, savings, rate),
      };
    }
    function packageEconomics(req, noPvYears, bHeadline, bUpper) {
      if (!req.pv || req.pv.price_dkk_installed === null) return null;
      if (pvIsExisting(req)) return null;
      const horizon = req.battery.lifetime_years, rate = req.scenario.discount_rate;
      const price = req.battery.price_dkk_installed + req.pv.price_dkk_installed;
      const low = noPvYears.map((no, i) => no - bHeadline[i].cost);
      const high = noPvYears.map((no, i) => no - bUpper[i].cost);
      const [avgLow, avgHigh] = sorted2(sum(low) / horizon, sum(high) / horizon);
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

    function degradationAssumptions(req, aging) {
      const bat = req.battery, horizon = bat.lifetime_years;
      const per100 = (1 - EOL_SOH) / bat.cycle_life * 100 * 100;
      const lines = [
        `Batteridegradering: kalenderaldring ${fmtPercent(bat.calendar_degradation_pct_yr, 1)}` +
          `/år plus cyklusaldring, hvor ${fmtNumber(bat.cycle_life)} fulde ækvivalente cyklusser ` +
          `koster 20 % af kapaciteten (${fmtNumber(per100, 2)} %-point pr. 100 cyklusser). ` +
          "Hvert år simuleres med kapaciteten efter forrige års aldring, og hver styring ældes " +
          "efter sit eget antal cyklusser (afladet energi / brugbar kapacitet). Lineær model " +
          `uden knæk; kapaciteten holdes på mindst ${fmtPercent(SOH_FLOOR * 100)}, og batteriet ` +
          "antages ikke udskiftet i perioden.",
      ];
      for (const [name, label] of Object.entries(manifest.strategy_short_da)) {
        const path = aging[name];
        if (path === undefined || !path.efc.length) continue;
        const avg = sum(path.efc) / path.efc.length;
        const eol = endOfLifeYear(path.soh);
        const eolTxt = eol !== null
          ? `når ${fmtPercent(EOL_SOH * 100)} i år ${eol}`
          : `når ikke ${fmtPercent(EOL_SOH * 100)} inden for ${horizon} år`;
        lines.push(
          `${label}: ca. ${fmtNumber(path.efc[0])} cyklusser i år 1 og ${fmtNumber(avg)} i snit ` +
            `pr. år; restkapacitet efter ${horizon} år ${fmtPercent(path.soh[path.soh.length - 1] * 100, 1)} ` +
            `(${eolTxt}).`,
        );
      }
      return lines;
    }

    function optimalAssumptions(reason) {
      const why = reason === "pv" ? "beregnes automatisk, fordi der er solceller" : "er beregnet efter ønske";
      return [
        `Optimal styring (beta) ${why}: hver dag kl. ${OPT.decision_hour} – når næste døgns ` +
          "elpriser kendes – planlægges batteriet optimalt frem til midnat næste døgn ud fra " +
          "prognoser, og planen følges mod det faktiske forbrug og den faktiske solcelleproduktion.",
        "Optimal styring (beta): solcelleprognosen har tilfældige fejl (ca. " +
          `${fmtPercent(OPT.pv_forecast_sigma_day * 100)} pr. dag og ` +
          `${fmtPercent(OPT.pv_forecast_sigma_hour * 100)} pr. time), forbrugsprognosen er ` +
          `gennemsnittet af samme tidspunkt 2–${1 + OPT.load_forecast_days} dage før; slid ` +
          `prissættes med ${fmtNumber(OPT.wear_cost_dkk_kwh, 2)} kr./kWh i planlægningen; ` +
          `gevinsten er skaleret med realismefaktor ${fmtNumber(OPT.realism_factor, 2)}.`,
      ];
    }

    function assumptions(req, aging) {
      const meta = manifest.meta, tm = manifest.tariff_meta, labels = manifest.labels_da;
      const source = meta.synthetic ? "syntetiske testdata" : spotSourceDa(meta);
      const out = [`Referenceår for priser og profiler: ${manifest.reference_year} (${source}).`];
      if (meta.synthetic) {
        out.push(
          "ADVARSEL: Beregningen bruger syntetiske testdata i stedet for rigtige elpriser " +
            "og solcelledata. Tallene er kun til test.",
        );
      }
      out.push(
        `Netselskab: ${manifest.dso_names[req.site.dso]}, tarifversion ${tm.version_date || "ukendt"}` +
          (tm.verified ? "." : " (satser ikke verificeret)."),
        `Afgiftsscenarie: ${labelDa(labels.tax_scenario, req.scenario.tax_scenario)} ` +
          `(årsindekseret elafgift); moms ${fmtPercent((vat - 1) * 100)} på hele købsprisen.`,
        `Elaftale: spotpris + ${fmtNumber(req.site.supplier_markup_dkk_kwh * 100, 1)} øre/kWh leverandørtillæg.`,
        `Forbrugsprofil: ${labelDa(labels.profile, req.consumption.profile)} ` +
          `(${fmtNumber(req.consumption.annual_kwh)} kWh/år), ` +
          consumptionProfileNoteDa(meta, req.consumption.profile),
        req.pv
          ? `Solceller: ${fmtNumber(req.pv.kwp, 1)} kWp, orientering ` +
            `${labelDa(labels.orientation, req.pv.orientation)}, hældning ${req.pv.tilt_deg}°.`
          : "Ingen solceller medregnet.",
        ...degradationAssumptions(req, aging),
        "Prisoptimeret styring planlægger med kendte day-ahead-priser (op til 12 timer ind i " +
          "næste døgn): den holder strøm tilbage til de dyreste timer og lader kun fra nettet, når " +
          "det kan betale sig efter tab; den antager kendt solcelleproduktion og forbrug, så " +
          "gevinsten er skaleret med realismefaktor " +
          `${fmtNumber(req.scenario.realism_factor, 2)} (interval viser begge).`,
        "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder afgiftsbehandlingen simpel.",
        "Salg afregnes som spot minus Energinets og netselskabets indfødningstarif; ingen " +
          "elafgift eller moms på salg for private under momsgrænsen (50.000 kr./år); " +
          "elhandlerens eventuelle gebyr for at købe overskudsstrøm er ikke medregnet. " +
          manifest.sell_side_note_da,
        `Nutidsværdi (NPV) beregnet med ${fmtPercent(req.scenario.discount_rate * 100, 1)} diskonteringsrente.`,
      );
      if (pvIsExisting(req)) {
        out.push(manifest.existing_pv_assumption_da);
      } else if (req.pv && req.pv.price_dkk_installed) {
        out.push(
          "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid " +
            `og nutidsværdi beregnes over samme horisont (${req.battery.lifetime_years} år) ` +
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget.",
        );
      }
      return out;
    }

    // ---- request validation (the pydantic models' defaults and bounds) ---------------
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
        // Optional; like PVSpec's serializer, an unset ownership is not echoed back.
        if (r.pv.ownership != null) {
          pv.ownership = oneOf(r.pv, "ownership", pp, ["existing", "considering"]);
        }
      }
      const c = need(r.consumption, ["body", "request", "consumption"]);
      const cp = ["body", "request", "consumption"];
      const consumption = {
        annual_kwh: num(c, "annual_kwh", cp, (v) => v > 0),
        profile: oneOf(c, "profile", cp, ["base", "base_ev", "base_hp", "base_ev_hp"], "base"),
      };
      const s = need(r.site, ["body", "request", "site"]);
      const sp = ["body", "request", "site"];
      const site = {
        price_area: oneOf(s, "price_area", sp, ["DK1", "DK2"]),
        dso: oneOf(s, "dso", sp, ["n1", "radius", "cerius"]),
        supplier_markup_dkk_kwh: num(s, "supplier_markup_dkk_kwh", sp, (v) => v >= 0, 0.04),
        contract: oneOf(s, "contract", sp, ["spot"], "spot"),
      };
      const sc = r.scenario && typeof r.scenario === "object" ? r.scenario : {};
      const scp = ["body", "request", "scenario"];
      const scenario = {
        tax_scenario: oneOf(sc, "tax_scenario", scp, ["low_2026_27", "normalized_post_2027"], "low_2026_27"),
        realism_factor: num(sc, "realism_factor", scp, (v) => v > 0 && v <= 1, 0.9),
        discount_rate: num(sc, "discount_rate", scp, (v) => v >= 0 && v < 1, 0.04),
      };
      // Optional; like ScenarioConfig's serializer, an unset flag is not echoed back.
      if (sc.optimal_dispatch != null) {
        if (typeof sc.optimal_dispatch !== "boolean") {
          errors.push({ loc: [...scp, "optimal_dispatch"], msg: "Input should be a valid boolean" });
        }
        scenario.optimal_dispatch = sc.optimal_dispatch;
      }
      const out = { battery, pv, consumption, site, scenario };
      // Optional ancillary block (AncillarySpec, extra keys forbidden); omitted when unset.
      if (r.ancillary != null) {
        const a = r.ancillary, ap = ["body", "request", "ancillary"];
        if (typeof a !== "object") {
          errors.push({ loc: ap, msg: "Input should be a valid dictionary" });
        } else {
          const allowed = ["market", "reserved_kw", "aggregator_share", "fixed_fee_dkk_yr",
            "start_hour", "end_hour", "days"];
          for (const key of Object.keys(a)) {
            if (!allowed.includes(key)) errors.push({ loc: [...ap, key], msg: "Extra inputs are not permitted" });
          }
          const isInt = (v) => Number.isInteger(v);
          out.ancillary = {
            market: oneOf(a, "market", ap, Object.keys(ANC.markets)),
            reserved_kw: a.reserved_kw == null ? null : num(a, "reserved_kw", ap, (v) => v > 0 && v <= 50),
            aggregator_share: num(a, "aggregator_share", ap, (v) => v >= 0 && v < 1, 0.25),
            fixed_fee_dkk_yr: num(a, "fixed_fee_dkk_yr", ap, (v) => v >= 0 && v <= 20000, 0),
            start_hour: num(a, "start_hour", ap, (v) => isInt(v) && v >= 0 && v <= 23, 0),
            end_hour: num(a, "end_hour", ap, (v) => isInt(v) && v >= 1 && v <= 24, 24),
            days: oneOf(a, "days", ap, ["all", "weekdays", "weekends"], "all"),
          };
          if (!errors.length) ancValidate(out, errors);
        }
      }
      return { errors, req: out };
    }

    // `options.optimal === false` skips strategy C even when it is wanted (the demo
    // shim renders A/B′ first and adds C in a second pass; see shim.js).
    function runSimulation(req, options) {
      if (req.ancillary) return runAncillary(req, options);
      return runCore(req, options).result;
    }

    function runCore(req, options) {
      const life = lifetimeInputs(req);
      const { years, noPvYears, aging } = simulateLifetime(req, life);
      const a = years.self_consumption, b = years.price_optimized;
      const bHeadline = b.map((y, i) => blend(y, a[i], req.scenario.realism_factor));
      const strategies = {
        self_consumption: economics("self_consumption", a, a, req, aging.self_consumption),
        price_optimized: economics("price_optimized", bHeadline, b, req, aging.price_optimized),
      };
      const allAging = { ...aging };
      let extra = [], optimalInfo = null;
      const [want, reason] = wantsOptimal(req);
      if (want && !(options && options.optimal === false)) {
        const opt = simulateOptimalLifetime(req, life);
        const cHeadline = opt.years.map((y, i) => blend(y, a[i], OPT.realism_factor));
        strategies.optimal = economics("optimal", cHeadline, opt.years, req, opt.aging);
        allAging.optimal = opt.aging;
        extra = optimalAssumptions(reason);
        optimalInfo = {
          computed_because: reason,
          realism_factor: OPT.realism_factor,
          wear_cost_dkk_kwh: OPT.wear_cost_dkk_kwh,
          decision_hour: OPT.decision_hour,
          exact_years: opt.exactYears,
        };
      }
      const result = {
        strategies,
        reference_year: manifest.reference_year,
        assumptions: assumptions(req, allAging).concat(extra),
        disclaimer: manifest.disclaimer,
        engine_version: manifest.engine_version,
        input_echo: req,
        cost_without_pv_dkk_year1: noPvYears[0],
        pv_economics: pvEconomics(req, years, noPvYears),
        package_economics: packageEconomics(req, noPvYears, bHeadline, b),
        cost_without_pv_dkk_avg: noPvYears.reduce((a, v) => a + v, 0) / req.battery.lifetime_years,
        start_year: startYear,
        elafgift_dkk_kwh_by_year: Array.from({ length: req.battery.lifetime_years }, (_, i) =>
          elafgiftForYear(req.scenario.tax_scenario, startYear + i)),
      };
      if (optimalInfo !== null) result.optimal_dispatch = optimalInfo;
      return { result, life };
    }

    return {
      catalog: () => manifest.tenant,
      engineVersion: manifest.engine_version,
      wantsOptimal: (req) => wantsOptimal(req)[0],      normalize,
      runSimulation,
    };
  }

  const api = { createEngine, EnergyBalanceError, pyFixed, fmtNumber };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BessEngine = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
