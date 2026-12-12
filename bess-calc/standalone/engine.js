// Browser port of the besscalc Python engine (bess-calc/engine/src/besscalc).
// Mirrors simulate.py, economics.py, prices.py, degradation.py, optimal_lifetime.py,
// wear.py, wear_report.py, components/ and dispatch/ (A, B′ and the optimal
// strategy C) step for step;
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

  // eloverblik hook: custom metered load series (custom_load.js, loaded before this file)
  const CustomLoad = typeof module !== "undefined" && module.exports
    ? require("./custom_load.js") : root.BessCustomLoad;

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

    // dso_years.py: published DSO tariff sheets per calendar year.
    function dsoSheetYear(dso, year, rule) {
      if (rule === "first_year_flat") year = startYear;
      const pub = manifest.dso_years[dso].published;
      let out = pub[0];
      for (const y of pub) if (y <= year) out = y;
      return out;
    }
    const winterBySheet = new Map();
    function sheetWinter(dso, sheetYear) {
      const key = dso + "|" + sheetYear;
      let w = winterBySheet.get(key);
      if (w === undefined) {
        const months = new Set(manifest.dso_years[dso].sheets[String(sheetYear)].winter_months);
        const month = cols.month;
        w = new Uint8Array(n);
        for (let t = 0; t < n; t++) w[t] = months.has(month[t]) ? 1 : 0;
        winterBySheet.set(key, w);
      }
      return w;
    }

    function buildPrices(spot, site, scenario, year, dsoYear) {
      const sheetYear = dsoYear === undefined ? dsoSheetYear(site.dso, year) : dsoYear;
      const rates = manifest.dso_years[site.dso].sheets[String(sheetYear)];
      const winter = sheetWinter(site.dso, sheetYear);
      const gridFlat = energinetForYear(year) + elafgiftForYear(scenario, year);
      const fee = rates.feed_in_fees; // Energinet + the DSO's feed-in tariff
      const buy = new Float64Array(n), sell = new Float64Array(n);
      const spotC = new Float64Array(n), ttc = new Float64Array(n);
      const fixed = site.contract === "fixed"; // electricity-contract hook (contract.py)
      for (let t = 0; t < n; t++) {
        const dso = winter[t] ? rates.winter[hour[t]] : rates.summer[hour[t]];
        spotC[t] = (fixed ? site.fixed_price_dkk_kwh : spot[t] + site.supplier_markup_dkk_kwh) * vat;
        ttc[t] = (dso + gridFlat) * vat;
        buy[t] = spotC[t] + ttc[t];
        sell[t] = site.sell_price_fixed_dkk_kwh != null ? site.sell_price_fixed_dkk_kwh - fee
          : site.sell_fee_dkk_kwh != null ? spot[t] - (fee + site.sell_fee_dkk_kwh)
            : spot[t] - fee;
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
    function makePriceOptimized(spec, site, wear) { // site: contract hook; wear: wear-cost hook
      const cfg = defaults.strategy_b || {};
      // electricity-contract hook: fixed price -> contract.FIXED_PRICE_NO_CHARGE_QUANTILE
      const nq = site && site.contract === "fixed" ? 1.0 : (cfg.no_charge_quantile ?? 0.75);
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
            const g = chargeOkH[s] === 1 && (laterMax - wear) * rte > p[s];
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
              let r = reqR[t] + (((pu > pt ? nu : 0) - (pu < (pt - wear) * rte ? gu : 0)) - pvu);
              r = Math.min(r, cap);
              reqR[t] = Math.max(r, 0);
              let q = reqT[t] + (((pu > pt / rte + wear ? nu : 0) - (pu < pt ? gu : 0)) - pvu);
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
    function yearBook(bat, prices, co2, rec) {
      const { buy, sell, spotC, ttc } = prices;
      const eff = bat.eff;
      const lossC = 1 - eff, lossD = 1 / eff - 1;
      const acc = {
        cost: 0, sc: 0, arb: 0, tar: 0, imp: 0, exp: 0, charge: 0, discharge: 0, losses: 0,
        co2Imp: 0, co2Exp: 0,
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
          if (rec) rec(t, cPv, cG, d, bat.soc); // operation-chart hook (year1Timeseries)
        }
        acc.imp += imp; acc.exp += exp;
        if (co2) { acc.co2Imp += imp * co2[t]; acc.co2Exp += exp * co2[t]; } // co2 hook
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
          co2Imp: co2 ? acc.co2Imp / 1000 : null, co2Exp: co2 ? acc.co2Exp / 1000 : null,
        };
      };
      return acc;
    }

    function runYear(pv, load, prices, plan, bat, baseline, co2, rec) {
      const { pvOk, gridOk, disOk, budgets, reserve, target } = plan;
      const eff = bat.eff, powerStep = bat.powerStep, socMin = bat.socMin;
      const book = yearBook(bat, prices, co2, rec);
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
      let pv = new Float64Array(n);
      if (req.pv) {
        const prof = cols["pv_" + req.pv.orientation];
        for (let t = 0; t < n; t++) pv[t] = prof[t] * req.pv.kwp;
      }
      const shares = cols["cons_" + req.consumption.profile];
      // numpy's arr.sum() (pairwise): the load must match bit for bit, since
      // strategy C's discrete DP decisions amplify last-bit differences.
      const scale = req.consumption.annual_kwh / pairwiseSum(shares, 0, n);
      let load = new Float64Array(n);
      for (let t = 0; t < n; t++) load[t] = shares[t] * scale;
      if (req.consumption.series_kwh) ({ pv, load } = CustomLoad.pvLoad(req, pv, n)); // eloverblik hook

      const scenario = req.scenario.tax_scenario;
      const y1 = buildPrices(spot, req.site, scenario, startYear);
      const elafY1 = elafgiftForYear(scenario, startYear);
      const energinetY1 = energinetForYear(startYear);
      const zeros = new Float64Array(n);
      const byDelta = new Map();
      // dso-years hook: years on another DSO sheet are that sheet's year built
      // in full, shifted by the flat elafgift/Energinet change since then.
      const dso = req.site.dso, rule = req.scenario.dso_tariff_rule;
      const dsoY1 = dsoSheetYear(dso, startYear, rule);
      const flat = (y) => elafgiftForYear(scenario, y) + energinetForYear(y);
      const sheetBase = new Map();
      function dsoYear(simYear, sheet) {
        const shift = (flat(simYear) - flat(sheet)) * vat;
        const key = "dso|" + sheet + "|" + shift;
        let shared = byDelta.get(key);
        if (shared === undefined) {
          let base = sheetBase.get(sheet);
          if (base === undefined) {
            base = buildPrices(spot, req.site, scenario, sheet, sheet);
            sheetBase.set(sheet, base);
          }
          const prices = shift === 0 ? base : {
            buy: base.buy.map((v) => v + shift), sell: base.sell, spotC: base.spotC,
            ttc: base.ttc.map((v) => v + shift),
          };
          shared = { delta: key, prices, noPv: baselineCost(zeros, load, prices), base: baselineCost(pv, load, prices) };
          byDelta.set(key, shared);
        }
        return shared;
      }
      function year(off) {
        const sheet = dsoSheetYear(dso, startYear + off, rule);
        if (sheet !== dsoY1) return dsoYear(startYear + off, sheet);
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
      const regimeKey = (off) => {
        const f = (elafgiftForYear(scenario, startYear + off) - elafY1)
          + (energinetForYear(startYear + off) - energinetY1);
        const sheet = dsoSheetYear(dso, startYear + off, rule);
        return sheet === dsoY1 ? f : sheet + "|" + f;
      };
      // B′ is re-planned per price level (profitability gate) and per wear cost.
      const planners = new Map(), plans = new Map();
      function planB(wear, shared) {
        const key = wear + "|" + shared.delta;
        let plan = plans.get(key);
        if (plan === undefined) {
          let planner = planners.get(wear);
          if (planner === undefined) {
            planner = makePriceOptimized(req.battery, req.site, wear);
            planners.set(wear, planner);
          }
          plan = planner(shared.prices.buy, pv, load);
          plans.set(key, plan);
        }
        return plan;
      }
      return {
        pv, load, year, regimeKey, planB,
        co2: cols["co2_" + req.site.price_area] || null, // co2 hook (co2.py)
        calendarRate: req.battery.calendar_degradation_pct_yr / 100,
        cycleLife: req.battery.cycle_life,
        battery: (soh) => new Battery(req.battery, soh),
        anc: req.ancillary ? ancPlan(req) : null, // ancillary: reservation (ancillary_sim.py)
      };
    }

    function simulateLifetime(req, life, wear, only) {
      const planA = planSelfConsumption();
      const names = only || ["self_consumption", "price_optimized"];
      const years = {}, aging = {};
      for (const name of names) { years[name] = []; aging[name] = agingStart(); }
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
            const plan = name === "price_optimized" ? life.planB(wear, shared) : planA;
            const bat = life.battery(soh);
            const run = life.anc
              ? runYearReserved(life.pv, life.load, shared.prices, plan, bat, shared.base, life.anc, life.co2)
              : runYear(life.pv, life.load, shared.prices, plan, bat, shared.base, life.co2);
            entry = { run, efc: cycles(run.discharge, bat, life.anc && life.anc.extraDischarge) };
            runs.set(key, entry);
          }
          years[name].push({ ...entry.run });
          agingAdvance(path, entry.efc, life.calendarRate, life.cycleLife);
        }
      }
      return { years, noPvYears, aging };
    }

    // ---- wear.py: value-based marginal wear cost (fixed point over B′) --------------------
    const WEAR = manifest.wear_config;
    const roundWear = (x) => Number(pyFixed(x, 4));
    function capacityValues(req, life, raw, wear) {
      const runs = raw.years.price_optimized, soh = raw.aging.price_optimized.soh;
      const nYears = runs.length, step = WEAR.fd_soh_step;
      const bat1 = life.battery(1);
      const usableNom = bat1.socMax - bat1.socMin;
      const sampled = new Map();
      for (const k of exactYears(life, nYears, true)) {
        const lo = soh[k] - step;
        if (usableNom <= 0 || lo <= 0) { sampled.set(k, 0); continue; }
        const shared = life.year(k);
        const bat = life.battery(lo);
        const plan = life.planB(wear, shared);
        const run = life.anc // ancillary hook: a reserved battery dispatches with the reservation
          ? runYearReserved(life.pv, life.load, shared.prices, plan, bat, shared.base, life.anc)
          : runYear(life.pv, life.load, shared.prices, plan, bat, shared.base);
        const gain = total(runs[k]) - total(run);
        sampled.set(k, Math.max(gain / (step * usableNom), 0));
      }
      const keys = [...sampled.keys()].sort((a, b) => a - b);
      const out = [];
      for (let k = 0; k < nYears; k++) {
        if (sampled.has(k)) { out.push(sampled.get(k)); continue; }
        const a = Math.max(...keys.filter((e) => e < k));
        const b = Math.min(...keys.filter((e) => e > k));
        out.push(sampled.get(a) + (k - a) / (b - a) * (sampled.get(b) - sampled.get(a)));
      }
      return out;
    }
    function estimateWear(req, life, raw, wear) {
      const m = capacityValues(req, life, raw, wear);
      const soh = raw.aging.price_optimized.soh, runs = raw.years.price_optimized;
      const nYears = runs.length, rate = req.scenario.discount_rate;
      const eta = life.battery(1).eff;
      const fade = (1 - EOL_SOH) / life.cycleLife;
      const byYear = [], loss = [];
      for (let k = 0; k < nYears; k++) {
        const lk = soh[k] <= SOH_FLOOR + 1e-12 ? 0 : fade / soh[k];
        let value = 0;
        for (let j = k + 1; j < nYears; j++) value += m[j] / Math.pow(1 + rate, j - k);
        loss.push(lk / eta);
        byYear.push(lk * value / eta);
      }
      let totalD = 0, weighted = 0;
      for (const r of runs) totalD += r.discharge;
      runs.forEach((r, k) => { weighted += r.discharge * byYear[k]; });
      const mean = totalD > 0 ? weighted / totalD : sum(byYear) / nYears;
      return { wear: mean, byYear, capacityValue: m, loss };
    }
    const converged = (est, used) => Math.abs(est - used) <= Math.max(WEAR.tol_dkk_kwh, WEAR.tol_rel * used);
    function simulateWithWear(req, life) {
      const raw = simulateLifetime(req, life, 0);  // pass 0: A and wear-blind B′
      const zeroYears = raw.years.price_optimized, zeroAging = raw.aging.price_optimized;
      let used = 0;
      let est = estimateWear(req, life, raw, used);
      const history = [est.wear];
      let passes = 1;
      while (passes < WEAR.max_passes && !converged(est.wear, used)) {
        used = roundWear(est.wear);
        const nxt = simulateLifetime(req, life, used, ["price_optimized"]);
        passes += 1;
        raw.years.price_optimized = nxt.years.price_optimized;
        raw.aging.price_optimized = nxt.aging.price_optimized;
        est = estimateWear(req, life, raw, used);
        history.push(est.wear);
      }
      raw.wear = {
        wear: used, source: "computed", history, passes, estimate: est,
        zeroYears, zeroSoh: zeroAging.soh, zeroEfc: zeroAging.efc,
      };
      return raw;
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
    function rollingTargets(buy, sell, pvFc, loadFc, bat, extraDays, wear, lim) { // lim: ancillary hook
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
      const q = OPT.terminal_value_quantile;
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
        if (q > 0 && e < n) tv = Math.max(lowerQuantilePrice(buy.subarray(a, e), q) - wear, 0) * eta;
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
    function settleYear(pv, load, prices, tg, bat, baseline, co2, lim, rec) { // lim: ancillary hook
      const eff = bat.eff;
      let P = bat.powerStep, Pd = bat.powerStep, hi = eff * P;
      const buy = prices.buy;
      const book = yearBook(bat, prices, co2, rec);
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

    function exactYears(life, years, sampling) {
      const out = [];
      if (!(sampling === undefined ? OPT.lifetime_sampling : sampling)) { for (let k = 0; k < years; k++) out.push(k); return out; }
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

    function simulateOptimalLifetime(req, life, wear) {
      const pvFc = req.pv ? pvForecast(life.pv) : life.pv;
      const loadFc = loadForecast(life.load);
      const solve = (k, soh) => {
        const shared = life.year(k);
        const bat = life.battery(soh);
        const lim = life.anc ? ancLimits(life.anc, bat) : null; // ancillary hook
        const tg = rollingTargets(shared.prices.buy, shared.prices.sell, pvFc, loadFc, bat, 0, wear, lim);
        return settleYear(life.pv, life.load, shared.prices, tg, bat, shared.base, life.co2, lim);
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

    // ---- price_scenarios.py + historic_prices.py (historical price years) ---------------
    const PS = manifest.price_scenarios;
    // Aligned + normalised price years, exported by build.py as one value per
    // hour after the regular columns (held flat over the hour's four slots).
    const priceYears = new Map();
    function priceYearSpot(area, year) {
      if (year === manifest.reference_year) return cols["spot_" + area];
      const key = `hist_${area}_${year}`;
      let spot = priceYears.get(key);
      if (spot === undefined) {
        const h = PS.history, i = h.columns.indexOf(key);
        if (i < 0) throw new Error(`price year ${year} (${area}) missing from reference data`);
        const hourly = new Float64Array(buffer, (manifest.columns.length * n + i * h.length) * 8, h.length);
        spot = new Float64Array(n);
        for (let t = 0; t < n; t++) spot[t] = hourly[t >> 2];
        priceYears.set(key, spot);
      }
      return spot;
    }
    function sampledLifetime(years, exact, solve, cyclesOf, life) {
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
            const projected = { soh: aging.soh.slice(), efc: aging.efc.slice(), calendarLoss: 0, cycleLoss: 0 };
            for (let j = k; j < hi; j++) agingAdvance(projected, aging.efc[lo], life.calendarRate, life.cycleLife);
            solved.set(hi, solve(hi, projected.soh[projected.soh.length - 1]));
          }
          const a = solved.get(lo), b = solved.get(hi), w = (k - lo) / (hi - lo);
          run = { baseline: a.baseline + w * (b.baseline - a.baseline) };
          for (const key of KEYS) run[key] = a[key] + w * (b[key] - a[key]);
        }
        out.push(run);
        agingAdvance(aging, cyclesOf(run, soh), life.calendarRate, life.cycleLife);
      }
      return out;
    }
    // Strategies A and B′ over the lifetime on the spot prices of one price year.
    function simulateScenario(req, life, scaled, exact, wear) {
      const vatF = vat;
      const tax = req.scenario.tax_scenario;
      const y1 = buildPrices(scaled, req.site, tax, startYear);
      const byDelta = new Map();
      // dso-years: a later DSO tariff sheet is built for the sheet's year and
      // shifted by the flat elafgift/Energinet change since then (as lifetimeInputs).
      const dso = req.site.dso, rule = req.scenario.dso_tariff_rule;
      const dsoY1 = dsoSheetYear(dso, startYear, rule);
      const flat = (y) => elafgiftForYear(tax, y) + energinetForYear(y);
      const sheetBase = new Map();
      const yearOf = (k) => {
        const sheet = dsoSheetYear(dso, startYear + k, rule);
        let delta, key, base = y1;
        if (sheet !== dsoY1) {
          delta = (flat(startYear + k) - flat(sheet)) * vatF;
          key = "dso|" + sheet + "|" + delta;
          base = sheetBase.get(sheet);
          if (base === undefined) {
            base = buildPrices(scaled, req.site, tax, sheet, sheet);
            sheetBase.set(sheet, base);
          }
        } else {
          delta = key = life.regimeKey(k) * vatF;
        }
        let shared = byDelta.get(key);
        if (shared === undefined) {
          const y1 = base;
          const prices = delta === 0 ? y1 : {
            buy: y1.buy.map((v) => v + delta), sell: y1.sell, spotC: y1.spotC,
            ttc: y1.ttc.map((v) => v + delta),
          };
          shared = { prices, base: baselineCost(life.pv, life.load, prices), planB: null };
          byDelta.set(key, shared);
        }
        return shared;
      };
      const planA = planSelfConsumption();
      // contract: fixed-price quantile; wear-cost: B′ plans with the main run's wear cost
      const planB = makePriceOptimized(req.battery, req.site, wear);
      const cyclesOf = (run, soh) => cycles(run.discharge, life.battery(soh));
      const years = req.battery.lifetime_years;
      const a = sampledLifetime(years, exact, (k, soh) => {
        const sh = yearOf(k);
        return runYear(life.pv, life.load, sh.prices, planA, life.battery(soh), sh.base);
      }, cyclesOf, life);
      const b = sampledLifetime(years, exact, (k, soh) => {
        const sh = yearOf(k);
        if (sh.planB === null) sh.planB = planB(sh.prices.buy, life.pv, life.load);
        return runYear(life.pv, life.load, sh.prices, sh.planB, life.battery(soh), sh.base);
      }, cyclesOf, life);
      return { a, b };
    }
    function scenarioFigures(years, req) {
      const price = req.battery.price_dkk_installed, horizon = req.battery.lifetime_years;
      const avg = total(aggregate(years)) / horizon;
      return {
        year1_savings_dkk: total(years[0]),
        annual_savings_dkk_avg: avg,
        npv_dkk: npv(price, years.map(total), req.scenario.discount_rate),
        payback_years: payback(price, avg, horizon),
      };
    }
    // scenario_exact_years: C's exact years plus the midpoint of every gap > MAX_GAP.
    function scenarioExactYears(life, years) {
      const exact = exactYears(life, years, PS.lifetime_sampling);
      const out = exact.slice();
      for (let i = 0; i + 1 < exact.length; i++) {
        const lo = exact[i], hi = exact[i + 1];
        if (hi - lo > PS.max_gap && !out.includes(Math.floor((lo + hi) / 2))) out.push(Math.floor((lo + hi) / 2));
      }
      return out.sort((a, b) => a - b);
    }
    function priceScenarios(req, life, aYears, bHeadline, wear) {
      const exact = scenarioExactYears(life, req.battery.lifetime_years);
      const ref = manifest.reference_year, area = req.site.price_area;
      const scenarios = PS.scenarios.map((sc) => {
        let a = aYears, b = bHeadline;
        if (sc.year !== ref) {
          const run = simulateScenario(req, life, priceYearSpot(area, sc.year), exact, wear);
          a = run.a;
          b = run.b.map((y, i) => blend(y, a[i], req.scenario.realism_factor));
        }
        const st = PS.history.stats[area][String(sc.year)];
        return {
          key: String(sc.year), year: sc.year, label_da: String(sc.year),
          description_da: sc.note_da, in_range: sc.in_range, reference: sc.year === ref,
          normalisation_factor: st.normalisation_factor, daily_spread_dkk_kwh: st.daily_spread,
          strategies: {
            self_consumption: scenarioFigures(a, req),
            price_optimized: scenarioFigures(b, req),
          },
        };
      });
      return {
        basis_strategy: "price_optimized",
        reference_year: ref,
        range_years: PS.scenarios.filter((sc) => sc.in_range).map((sc) => sc.year),
        scenarios,
        exact_years: exact.map((k) => k + 1),
        note_da: PS.note_da,
        method_da: PS.method_da,
      };
    }
    function priceScenarioAssumption() {
      const inRange = PS.scenarios.filter((d) => d.in_range).map((d) => String(d.year));
      const outside = PS.scenarios.filter((d) => !d.in_range).map((d) => String(d.year));
      let line = "Prisscenarier: besparelsen er også regnet med de faktiske day-ahead-priser fra " +
        `${inRange.slice(0, -1).join(", ")} og ${inRange[inRange.length - 1]} (spændet lav–høj)`;
      if (outside.length) line += ` og ${outside.join(", ")} (kun til sammenligning)`;
      return line + ". Hvert år er lagt på referenceårets kalender (ugedag mod ugedag) og ganget op eller " +
        "ned til referenceårets gennemsnitspris, så kun prismønstret er forskelligt; det er " +
        "forudsætninger, ikke prognoser. Optimal styring (beta) indgår ikke i scenarierne.";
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
    function runYearReserved(pv, load, prices, plan, bat, baseline, anc, co2, rec) {
      const lim = ancLimits(anc, bat);
      const { pvOk, gridOk, disOk, budgets, reserve, target } = plan;
      const eff = bat.eff, socMin = bat.socMin;
      const book = yearBook(bat, prices, co2, rec); // co2 hook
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
      const core = runCore(req, options, true);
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
      result.input_echo = CustomLoad.echoRequest(req); // eloverblik hook: series values not echoed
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

    // wear_report.py
    const optimalWear = (w) => (OPT.wear_cost_dkk_kwh == null ? w.wear : OPT.wear_cost_dkk_kwh);
    function wearOutcome(req, headline, soh, efc) {
      const savings = headline.map(total);
      return {
        annual_savings_dkk: sum(savings) / savings.length,
        npv_dkk: npv(req.battery.price_dkk_installed, savings, req.scenario.discount_rate),
        equivalent_full_cycles_avg: sum(efc) / efc.length,
        soh_end_of_life_pct: soh[soh.length - 1] * 100,
      };
    }
    function wearInfo(req, w, bHeadline, bAging, zeroHeadline) {
      const est = w.estimate;
      const m = est ? est.capacityValue : null;
      return {
        wear_cost_dkk_kwh: w.wear,
        source: w.source,
        passes: w.passes,
        history_dkk_kwh: w.history.slice(),
        wear_cost_by_year_dkk_kwh: est ? est.byYear.slice() : null,
        capacity_value_dkk_kwh_yr: m && m.length ? sum(m) / m.length : null,
        capacity_loss_kwh_per_kwh: est ? est.loss[0] : null,
        with_wear: wearOutcome(req, bHeadline, bAging.soh, bAging.efc),
        without_wear: zeroHeadline === null ? null : wearOutcome(req, zeroHeadline, w.zeroSoh, w.zeroEfc),
      };
    }
    function wearAssumptions(req, info, withC) {
      const who = withC ? "Prisoptimeret og optimal styring" : "Prisoptimeret styring";
      const w = fmtNumber(info.wear_cost_dkk_kwh, 2);
      const head = info.source === "override"
        ? `Slid i styringen: slidomkostningen er sat til ${w} kr. pr. afladet kWh. `
        : `Slid i styringen: ${who} regner med en slidomkostning på ${w} kr. pr. afladet kWh. ` +
          "Den er beregnet for dette batteri: 1.000 afladede kWh koster ca. " +
          `${fmtNumber(info.capacity_loss_kwh_per_kwh * 1000, 2)} kWh kapacitet, og 1 kWh ` +
          `kapacitet er i snit værd ca. ${fmtNumber(info.capacity_value_dkk_kwh_yr)} kr. om ` +
          "året i besparelse resten af perioden (diskonteret). ";
      const lines = [
        head + "Styringen lader kun fra nettet, når prisforskellen efter tab også dækker sliddet. " +
          "Slidomkostningen trækkes ikke fra besparelsen – sliddet tæller allerede med som tabt " +
          "kapacitet.",
      ];
      const zero = info.without_wear, used = info.with_wear;
      if (zero !== null && info.wear_cost_dkk_kwh > 0) {
        const horizon = req.battery.lifetime_years;
        lines.push(
          "Prisoptimeret styring uden slidomkostning: " +
            `${fmtNumber(zero.annual_savings_dkk)} kr./år i snit, nutidsværdi ` +
            `${fmtNumber(zero.npv_dkk)} kr., ${fmtNumber(zero.equivalent_full_cycles_avg)} ` +
            `cyklusser/år og ${fmtPercent(zero.soh_end_of_life_pct, 1)} restkapacitet efter ` +
            `${horizon} år; med slidomkostning: ${fmtNumber(used.annual_savings_dkk)} kr./år, ` +
            `nutidsværdi ${fmtNumber(used.npv_dkk)} kr., ` +
            `${fmtNumber(used.equivalent_full_cycles_avg)} cyklusser/år og ` +
            `${fmtPercent(used.soh_end_of_life_pct, 1)} restkapacitet.`,
        );
      }
      return lines;
    }

    function optimalAssumptions(reason, wear) {
      const why = reason === "pv" ? "beregnes automatisk, fordi der er solceller" : "er beregnet efter ønske";
      return [
        `Optimal styring (beta) ${why}: hver dag kl. ${OPT.decision_hour} – når næste døgns ` +
          "elpriser kendes – planlægges batteriet optimalt frem til midnat næste døgn ud fra " +
          "prognoser, og planen følges mod det faktiske forbrug og den faktiske solcelleproduktion.",
        "Optimal styring (beta): solcelleprognosen har tilfældige fejl (ca. " +
          `${fmtPercent(OPT.pv_forecast_sigma_day * 100)} pr. dag og ` +
          `${fmtPercent(OPT.pv_forecast_sigma_hour * 100)} pr. time), forbrugsprognosen er ` +
          `gennemsnittet af samme tidspunkt 2–${1 + OPT.load_forecast_days} dage før; slid ` +
          `prissættes med ${fmtNumber(wear, 2)} kr./kWh i planlægningen (se slid); ` +
          `gevinsten er skaleret med realismefaktor ${fmtNumber(OPT.realism_factor, 2)}.`,
      ];
    }

    // dso_years.year_table / assumption_da
    function dsoYearTable(req) {
      const rule = req.scenario.dso_tariff_rule;
      return Array.from({ length: req.battery.lifetime_years }, (_, i) => {
        const y = startYear + i, sheet = dsoSheetYear(req.site.dso, y, rule);
        return { year: y, tariff_year: sheet, known: sheet === y };
      });
    }
    const MONTHS_DA = ["januar", "februar", "marts", "april", "maj", "juni", "juli", "august",
      "september", "oktober", "november", "december"];
    const joinDa = (xs) => (xs.length === 1 ? xs[0] : xs.slice(0, -1).join(", ") + " og " + xs[xs.length - 1]);
    function summerDa(months) {
      const summer = [];
      for (let m = 1; m <= 12; m++) if (!months.includes(m)) summer.push(m);
      if (!summer.length) return "ingen sommerperiode";
      return `${MONTHS_DA[summer[0] - 1]}–${MONTHS_DA[summer[summer.length - 1] - 1]}`;
    }
    function dsoAssumptionDa(req) {
      const dso = req.site.dso, name = manifest.dso_names[dso];
      const info = manifest.dso_years[dso];
      const end = startYear + req.battery.lifetime_years - 1;
      const table = dsoYearTable(req);
      if (req.scenario.dso_tariff_rule === "first_year_flat") {
        const later = info.published.filter((y) => y > startYear && y <= end).map(String);
        let text = `Nettarif (${name}): ${table[0].tariff_year}-tariffen bruges i alle år (valgt regel)`;
        if (later.length) text += `; offentliggjorte tariffer for ${joinDa(later)} er ikke medregnet`;
        return text + ".";
      }
      const known = table.filter((r) => r.known).map((r) => String(r.year));
      const assumed = table.filter((r) => !r.known);
      let text = `Nettarif (${name}): offentliggjorte tariffer for ${joinDa(known)}`;
      if (assumed.length) {
        text += `; fra ${assumed[0].year} er ${assumed[0].tariff_year}-tariffen fastholdt i faste ` +
          "priser (antagelse – senere tariffer er ikke offentliggjort)";
      }
      text += ".";
      const pub = info.published.filter((y) => y <= end);
      const wm = (y) => info.sheets[String(y)].winter_months;
      for (let i = 1; i < pub.length; i++) {
        const prev = wm(pub[i - 1]), cur = wm(pub[i]);
        if (pub[i] > startYear && prev.join(",") !== cur.join(",")) {
          text += ` Fra ${pub[i]} gælder sommertariffen i ${summerDa(cur)} (før ${summerDa(prev)}).`;
        }
      }
      return text;
    }

    // contract.py contract_assumptions: the customer's elaftale, when stated.
    function contractAssumptions(out, site) {
      const sub = site.subscription_dkk_month;
      const sellFixed = site.sell_price_fixed_dkk_kwh, sellFee = site.sell_fee_dkk_kwh;
      if (site.contract === "spot" && sub == null && sellFixed == null && sellFee == null) return;
      const ore = (dkk) => fmtNumber(dkk * 100, 1);
      const pct = fmtNumber((vat - 1) * 100);
      const replace = (prefix, lines) => {
        const i = out.findIndex((l) => l.startsWith(prefix));
        if (i < 0) out.push(...lines);
        else out.splice(i, 1, ...lines);
      };
      let elaftale;
      if (site.contract === "fixed") {
        const price = site.fixed_price_dkk_kwh;
        elaftale = [
          `Elaftale: fastpris ${ore(price)} øre/kWh ekskl. moms (${ore(price * vat)} øre ` +
            `inkl. ${pct} % moms) for selve elen; nettarif, Energinets tariffer og elafgift ` +
            "kommer oveni som for alle andre.",
          "Fastpris: elprisen er den samme hver time, så batteriet kan ikke tjene på at " +
            "flytte forbrug fra dyre til billige spottimer (prisarbitrage giver ingen gevinst). " +
            "Besparelsen kommer kun fra at bruge egen solstrøm og fra nettariffens billige og " +
            "dyre timer (spidslast kl. 17–21).",
        ];
      } else {
        const m = site.supplier_markup_dkk_kwh;
        elaftale = [
          `Elaftale: timepris (spotpris + ${ore(m)} øre/kWh leverandørtillæg ekskl. ` +
            `moms, ${ore(m * vat)} øre inkl. ${pct} % moms).`,
        ];
      }
      if (sub != null) {
        elaftale.push(
          `Abonnement hos elselskabet (${fmtNumber(sub)} kr./md.) ` +
            "er ikke medregnet: det betales både med og uden batteri og ændrer ikke besparelsen.",
        );
      }
      replace("Elaftale:", elaftale);
      let sold;
      if (sellFixed != null) sold = `en fast pris på ${ore(sellFixed)} øre/kWh`;
      else if (sellFee != null) sold = `spot minus ${ore(sellFee)} øre/kWh i gebyr til elhandleren`;
      else return;
      replace("Salg afregnes", [
        `Salg afregnes som ${sold}, minus Energinets og netselskabets indfødningstarif; ` +
          "ingen elafgift eller moms på salg for private under momsgrænsen (50.000 kr./år). " +
          manifest.sell_side_note_da,
      ]);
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
        dsoAssumptionDa(req),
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
      contractAssumptions(out, req.site); // electricity-contract hook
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
        // eloverblik hook: annual_kwh may be omitted with a series (derived from it)
        annual_kwh: num(c.annual_kwh == null && c.series_kwh != null ? { annual_kwh: 1.0 } : c,
          "annual_kwh", cp, (v) => v > 0),
        profile: oneOf(c, "profile", cp, ["base", "base_ev", "base_hp", "base_ev_hp"], "base"),
      };
      CustomLoad.normalizeConsumption(c, cp, errors, consumption); // eloverblik hook
      const s = need(r.site, ["body", "request", "site"]);
      const sp = ["body", "request", "site"];
      const site = {
        price_area: oneOf(s, "price_area", sp, ["DK1", "DK2"]),
        dso: oneOf(s, "dso", sp, ["n1", "radius", "cerius"]),
        supplier_markup_dkk_kwh: num(s, "supplier_markup_dkk_kwh", sp, (v) => v >= 0, 0.04),
        contract: oneOf(s, "contract", sp, ["spot", "fixed"], "spot"),
      };
      // electricity-contract hook (SiteSpec / contract.py): optional, echoed only when set.
      for (const [key, max] of [["fixed_price_dkk_kwh", 5], ["sell_fee_dkk_kwh", 1],
        ["sell_price_fixed_dkk_kwh", 5], ["subscription_dkk_month", 2000]]) {
        if (s[key] != null) site[key] = num(s, key, sp, (v) => v >= 0 && v <= max);
      }
      if (site.contract === "fixed" && site.fixed_price_dkk_kwh == null) {
        errors.push({ loc: sp, msg: "Value error, contract 'fixed' requires fixed_price_dkk_kwh" });
      }
      if (site.contract !== "fixed" && site.fixed_price_dkk_kwh != null) {
        errors.push({ loc: sp, msg: "Value error, fixed_price_dkk_kwh is only allowed with contract 'fixed'" });
      }
      if (site.sell_fee_dkk_kwh != null && site.sell_price_fixed_dkk_kwh != null) {
        errors.push({ loc: sp, msg: "Value error, give either sell_fee_dkk_kwh or sell_price_fixed_dkk_kwh, not both" });
      }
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
      if (sc.dso_tariff_rule != null) { // dso-years hook; unset is not echoed back
        scenario.dso_tariff_rule = oneOf(sc, "dso_tariff_rule", scp,
          ["published_then_flat", "first_year_flat"]);
      }
      if (sc.price_scenarios != null) { // price-scenarios hook: opt-in flag, echoed when set
        if (typeof sc.price_scenarios !== "boolean") {
          errors.push({ loc: [...scp, "price_scenarios"], msg: "Input should be a valid boolean" });
        }
        scenario.price_scenarios = sc.price_scenarios;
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
      CustomLoad.checkRequest(out, errors); // eloverblik hook
      return { errors, req: out };
    }

    // ---- co2.py: year-1 CO2 of grid import (average hourly intensity) ----------------
    function co2Summary(req, life, runs) {
      const co2 = life.co2;
      if (!co2) return null;
      let baseImpKg = 0, baseExpKg = 0, baseImpKwh = 0, noPvKg = 0, sumI = 0;
      for (let t = 0; t < n; t++) {
        const net = life.load[t] - life.pv[t];
        const imp = Math.max(net, 0), exp = Math.max(-net, 0);
        baseImpKg += imp * co2[t];
        baseExpKg += exp * co2[t];
        baseImpKwh += imp;
        noPvKg += life.load[t] * co2[t];
        sumI += co2[t];
      }
      baseImpKg /= 1000; baseExpKg /= 1000;
      const strategies = {};
      for (const [name, run] of Object.entries(runs)) {
        if (run.co2Imp === null || run.co2Imp === undefined) continue;
        strategies[name] = {
          with_battery_kg: run.co2Imp,
          change_kg: run.co2Imp - baseImpKg,
          change_kg_export_credited: (run.co2Imp - run.co2Exp) - (baseImpKg - baseExpKg),
          import_change_kwh: run.imp - baseImpKwh,
          losses_kwh: run.losses,
        };
      }
      return {
        method: "average_hourly_declaration",
        data_year: manifest.co2.data_year,
        price_area: req.site.price_area,
        avg_intensity_g_per_kwh: sumI / n,
        without_battery_kg: baseImpKg,
        without_pv_kg: noPvKg / 1000,
        strategies,
      };
    }

    // `options.optimal === false` skips strategy C even when it is wanted (the demo
    // shim renders A/B′ first and adds C in a second pass; see shim.js).
    // reuse.py's lifetime cache, one entry: the widget's follow-up request for the
    // price scenarios repeats the same physics, so A/B′ (and C) are not re-simulated.
    let lastRun = null;
    function physicsKey(req) {
      const { name, price_dkk_installed, ...battery } = req.battery;
      const pv = req.pv && { kwp: req.pv.kwp, orientation: req.pv.orientation, tilt_deg: req.pv.tilt_deg };
      // Every scenario field except the economic-only ones (reuse.ECONOMIC_ONLY_FIELDS),
      // so e.g. dso_tariff_rule and discount_rate (it values capacity in the wear cost)
      // are part of the key.
      const { realism_factor, optimal_dispatch, price_scenarios, ...scenario } = req.scenario;
      // ancillary: the reservation changes the dispatch (all its fields, like Python's key)
      return JSON.stringify([battery, pv, req.consumption, req.site, scenario, req.ancillary || null]);
    }
    function cachedRun(req) {
      const key = physicsKey(req);
      if (lastRun === null || lastRun.key !== key) {
        const life = lifetimeInputs(req);
        lastRun = { key, life, sim: simulateWithWear(req, life), opt: null }; // wear-cost hook
      }
      return lastRun;
    }

    function runSimulation(req, options) {
      CustomLoad.requireSeries(req); // eloverblik hook
      if (req.ancillary) return runAncillary(req, options); // ancillary hook
      return runCore(req, options).result;
    }

    // `ancillaryCore`: the reserved run of runAncillary (economics.run_simulation's
    // ancillary_core): no price scenarios there, only the A/B′/C comparison is used.
    function runCore(req, options, ancillaryCore = false) {
      const run = cachedRun(req);
      const life = run.life;
      const raw = run.sim; // wear-cost hook: simulateWithWear
      const { years: cachedYears, noPvYears, aging } = raw;
      const years = {
        self_consumption: cachedYears.self_consumption.map((y) => ({ ...y })),
        price_optimized: cachedYears.price_optimized.map((y) => ({ ...y })),
      };
      const a = years.self_consumption, b = years.price_optimized;
      const bHeadline = b.map((y, i) => blend(y, a[i], req.scenario.realism_factor));
      const strategies = {
        self_consumption: economics("self_consumption", a, a, req, aging.self_consumption),
        price_optimized: economics("price_optimized", bHeadline, b, req, aging.price_optimized),
      };
      const allAging = { ...aging };
      let extra = [], optimalInfo = null, optimalYear1 = null;
      const [want, reason] = wantsOptimal(req);
      const withC = want && !(options && options.optimal === false);
      if (withC) {
        const cWear = optimalWear(raw.wear);
        if (run.opt === null) run.opt = simulateOptimalLifetime(req, life, cWear);
        const opt = run.opt;
        optimalYear1 = opt.years[0]; // co2 hook
        const cHeadline = opt.years.map((y, i) => blend(y, a[i], OPT.realism_factor));
        strategies.optimal = economics("optimal", cHeadline, opt.years, req, opt.aging);
        allAging.optimal = opt.aging;
        extra = optimalAssumptions(reason, cWear);
        optimalInfo = {
          computed_because: reason,
          realism_factor: OPT.realism_factor,
          wear_cost_dkk_kwh: cWear,
          decision_hour: OPT.decision_hour,
          exact_years: opt.exactYears,
        };
      }
      // wear_report.py: the wear cost steering B′ and C, and B′ without it
      const zeroHeadline = raw.wear.zeroYears.map((y, i) => blend(y, a[i], req.scenario.realism_factor));
      const wearCost = wearInfo(req, raw.wear, bHeadline, aging.price_optimized, zeroHeadline);
      extra = wearAssumptions(req, wearCost, withC).concat(extra);
      const result = {
        strategies,
        reference_year: manifest.reference_year,
        assumptions: CustomLoad.patchAssumptions(req, assumptions(req, allAging), fmtNumber).concat(extra),
        disclaimer: manifest.disclaimer,
        engine_version: manifest.engine_version,
        input_echo: CustomLoad.echoRequest(req), // eloverblik hook: series values not echoed
        cost_without_pv_dkk_year1: noPvYears[0],
        pv_economics: pvEconomics(req, years, noPvYears),
        package_economics: packageEconomics(req, noPvYears, bHeadline, b),
        cost_without_pv_dkk_avg: noPvYears.reduce((a, v) => a + v, 0) / req.battery.lifetime_years,
        start_year: startYear,
        elafgift_dkk_kwh_by_year: Array.from({ length: req.battery.lifetime_years }, (_, i) =>
          elafgiftForYear(req.scenario.tax_scenario, startYear + i)),
      };
      if (optimalInfo !== null) result.optimal_dispatch = optimalInfo;
      result.dso_tariff_years = dsoYearTable(req);
      const co2Runs = { self_consumption: a[0], price_optimized: b[0] }; // co2 hook
      if (strategies.optimal) co2Runs.optimal = optimalYear1;
      const co2 = co2Summary(req, life, co2Runs);
      if (co2 !== null) result.co2 = co2;
      if (req.scenario.price_scenarios === true && !ancillaryCore) { // price-scenarios hook (opt-in)
        result.price_scenarios = priceScenarios(req, life, a, bHeadline, raw.wear.wear);
        result.assumptions.push(priceScenarioAssumption());
      }
      result.wear_cost = wearCost; // wear-cost hook
      return { result, life };
    }

    // ---- timeseries.py: year-1 operation series ("Drift over året") ------------------
    // Same payload as the Python engine (delta-encoded integers; see timeseries.py).
    // Year 1 is dispatched once per request here (the browser keeps no trace store),
    // exactly as the economics book it: B′ at the request's wear cost, C at its DP
    // wear penalty, the ancillary reservation when requested (cachedRun shares the
    // lifetime run /simulate just did). The last payload is memoised.
    const E_UNIT = 0.001, P_UNIT = 0.0001;
    const SERIES = ["charge_pv_kwh", "charge_grid_kwh", "discharge_kwh", "import_kwh", "export_kwh", "soc_kwh"];
    function rint(x) { // numpy.rint: round half to even
      const r = Math.round(x);
      return Math.abs(x % 1) === 0.5 ? 2 * Math.round(x / 2) : r;
    }
    function quantize(arr, unit) {
      const q = new Float64Array(n);
      for (let t = 0; t < n; t++) q[t] = rint(arr[t] / unit);
      return q;
    }
    function deltas(q) {
      const out = new Array(n);
      let prev = 0;
      for (let t = 0; t < n; t++) { out[t] = q[t] - prev; prev = q[t]; }
      return out;
    }
    const round3 = (x) => Math.round(x * 1000) / 1000;
    let tsMemo = null;
    function year1Timeseries(req, only) {
      const memoKey = JSON.stringify([req, only || null]);
      if (tsMemo && tsMemo.key === memoKey) return tsMemo.payload;
      CustomLoad.requireSeries(req); // eloverblik hook
      const run = cachedRun(req); // wear-cost hook: the wear the economics found
      const life = run.life;
      const wear = run.sim.wear.wear;
      const shared = life.year(0);
      const names = ["self_consumption", "price_optimized"];
      if (wantsOptimal(req)[0]) names.push("optimal");
      const wanted = names.filter((name) => !only || only.includes(name));
      const pvQ = quantize(life.pv, E_UNIT), loadQ = quantize(life.load, E_UNIT);
      const strategies = {};
      let batInfo = life.battery(1);
      for (const name of wanted) {
        const bat = life.battery(1);
        batInfo = bat;
        const cPv = new Float64Array(n), cG = new Float64Array(n), d = new Float64Array(n);
        const soc = new Float64Array(n), act = new Uint8Array(n);
        const rec = (t, a, b, c, s) => { cPv[t] = a; cG[t] = b; d[t] = c; soc[t] = s; act[t] = 1; };
        if (name === "optimal") {
          const pvFc = req.pv ? pvForecast(life.pv) : life.pv;
          const lim = life.anc ? ancLimits(life.anc, bat) : null; // ancillary hook
          const tg = rollingTargets(shared.prices.buy, shared.prices.sell, pvFc, loadForecast(life.load),
            bat, 0, optimalWear(run.sim.wear), lim);
          settleYear(life.pv, life.load, shared.prices, tg, bat, shared.base, life.co2, lim, rec);
        } else {
          const plan = name === "self_consumption" ? planSelfConsumption() : life.planB(wear, shared);
          if (life.anc) { // ancillary hook: the reserved dispatch
            runYearReserved(life.pv, life.load, shared.prices, plan, bat, shared.base, life.anc, life.co2, rec);
          } else {
            runYear(life.pv, life.load, shared.prices, plan, bat, shared.base, life.co2, rec);
          }
        }
        let last = bat.socMin;
        const charge = new Float64Array(n), imp = new Float64Array(n), exp = new Float64Array(n);
        const losses = new Float64Array(n);
        const q = {};
        for (const key of SERIES) q[key] = new Float64Array(n);
        for (let t = 0; t < n; t++) {
          if (act[t]) last = soc[t]; else soc[t] = last;
          const diff = life.pv[t] - life.load[t];
          const pvs = diff > 0 ? diff : 0, res = diff > 0 ? 0 : -diff;
          charge[t] = cPv[t] + cG[t];
          imp[t] = res + cG[t] - d[t];
          exp[t] = pvs - cPv[t];
          losses[t] = charge[t] * (1 - bat.eff) + d[t] * (1 / bat.eff - 1);
          // Balanced quantization (timeseries.quantize_balanced).
          const pvsQ = Math.max(pvQ[t] - loadQ[t], 0), resQ = Math.max(loadQ[t] - pvQ[t], 0);
          const cpvQ = Math.min(rint(cPv[t] / E_UNIT), pvsQ), cgQ = rint(cG[t] / E_UNIT);
          const dQ = Math.min(rint(d[t] / E_UNIT), resQ);
          q.charge_pv_kwh[t] = cpvQ; q.charge_grid_kwh[t] = cgQ; q.discharge_kwh[t] = dQ;
          q.import_kwh[t] = resQ + cgQ - dQ; q.export_kwh[t] = pvsQ - cpvQ;
          q.soc_kwh[t] = rint(soc[t] / E_UNIT);
        }
        const dis = pairwiseSum(d, 0, n);
        const series = {};
        for (const key of SERIES) series[key] = deltas(q[key]);
        strategies[name] = {
          label_da: manifest.strategy_labels[name],
          summary: {
            charge_kwh: round3(pairwiseSum(charge, 0, n)),
            charge_pv_kwh: round3(pairwiseSum(cPv, 0, n)),
            charge_grid_kwh: round3(pairwiseSum(cG, 0, n)),
            discharge_kwh: round3(dis),
            import_kwh: round3(pairwiseSum(imp, 0, n)),
            export_kwh: round3(pairwiseSum(exp, 0, n)),
            losses_kwh: round3(pairwiseSum(losses, 0, n)),
            equivalent_full_cycles: Math.round(cycles(dis, bat, life.anc && life.anc.extraDischarge) * 100) / 100,
            soc_end_kwh: round3(soc[n - 1]),
          },
          series,
        };
      }
      const r6 = (x) => Math.round(x * 1e6) / 1e6;
      const payload = {
        format: 1,
        encoding: "delta-int",
        units: { energy_kwh: E_UNIT, price_dkk_kwh: P_UNIT },
        start: manifest.start,
        timezone: manifest.timezone,
        step_minutes: 15,
        n,
        day_starts: dayStarts.slice(),
        reference_year: manifest.reference_year,
        year: startYear,
        battery: {
          capacity_kwh: r6(batInfo.socMax), soc_min_kwh: r6(batInfo.socMin), soc_max_kwh: r6(batInfo.socMax),
          charge_power_kw: r6(batInfo.powerStep * 4), discharge_power_kw: r6(batInfo.powerStep * 4),
          roundtrip_efficiency: r6(batInfo.eff * batInfo.eff),
        },
        totals: { pv_kwh: round3(pairwiseSum(life.pv, 0, n)), load_kwh: round3(pairwiseSum(life.load, 0, n)) },
        series: {
          pv_kwh: deltas(pvQ),
          load_kwh: deltas(loadQ),
          buy_dkk_kwh: deltas(quantize(shared.prices.buy, P_UNIT)),
          sell_dkk_kwh: deltas(quantize(shared.prices.sell, P_UNIT)),
        },
        strategies,
      };
      if (life.anc) { // ancillary hook (timeseries.ancillary_info)
        const anc = life.anc;
        payload.ancillary = {
          reserved_kw: r6(anc.res.reservedKw),
          reserved_hours: Math.round(anc.count * 0.25 * 100) / 100,
          activation_up_kwh: round3(anc.activationUp * anc.count),
          activation_down_kwh: round3(anc.activationDown * anc.count),
        };
      }
      tsMemo = { key: memoKey, payload };
      return payload;
    }

    return {
      catalog: () => manifest.tenant,
      engineVersion: manifest.engine_version,
      wantsOptimal: (req) => wantsOptimal(req)[0],      normalize,
      compactRequest: CustomLoad.echoRequest, // eloverblik hook (shim: leads never keep series)
      runSimulation,
      year1Timeseries,
    };
  }

  const api = { createEngine, EnergyBalanceError, pyFixed, fmtNumber };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BessEngine = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
