// Browser port of the besscalc Python engine (bess-calc/engine/src/besscalc).
// Mirrors simulate.py, economics.py, prices.py, components/ and dispatch/ step for step;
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
    function planSelfConsumption(lo, hi, plan) {
      for (let t = lo; t < hi; t++) { plan.pvOk[t] = 1; plan.gridOk[t] = 0; plan.disOk[t] = 1; }
      return 0;
    }

    function makePriceOptimized(rte) {
      const cfg = defaults.strategy_b || {};
      const cq = cfg.charge_quantile ?? 0.25, dq = cfg.discharge_quantile ?? 0.25;
      const nq = cfg.no_charge_quantile ?? 0.75;
      return function (lo, hi, plan, buy, pv, load) {
        const m = hi - lo;
        const ranked = Float64Array.from(buy.subarray(lo, hi)).sort();
        const chargeThr = ranked[Math.max(Math.trunc(m * cq) - 1, 0)];
        const dischargeThr = ranked[Math.min(Math.trunc(m * dq), m - 1)];
        const topThr = ranked[Math.min(Math.trunc(m * nq), m - 1)];
        let residualExpensive = 0, pvSurplus = 0;
        for (let t = lo; t < hi; t++) {
          const g = buy[t] <= chargeThr;
          const d = buy[t] >= dischargeThr && !g;
          const p = buy[t] < topThr;
          plan.gridOk[t] = g ? 1 : 0; plan.disOk[t] = d ? 1 : 0; plan.pvOk[t] = p ? 1 : 0;
          const net = load[t] - pv[t];
          if (d) residualExpensive += Math.max(net, 0);
          if (p) pvSurplus += Math.max(-net, 0);
        }
        const eff = Math.pow(rte, 0.5);
        return Math.max(0, (residualExpensive / eff - pvSurplus * eff) / eff);
      };
    }

    function buildYearPlan(buy, pv, load, planDay) {
      const plan = { pvOk: new Uint8Array(n), gridOk: new Uint8Array(n), disOk: new Uint8Array(n), budgets: [] };
      for (let i = 0; i < dayStarts.length; i++) {
        const lo = dayStarts[i], hi = i + 1 < dayStarts.length ? dayStarts[i + 1] : n;
        plan.budgets.push(planDay(lo, hi, plan, buy, pv, load));
      }
      return plan;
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

    function runYear(pv, load, prices, plan, bat, baseline) {
      const { buy, sell, spotC, ttc } = prices;
      const { pvOk, gridOk, disOk, budgets } = plan;
      const eff = bat.eff, powerStep = bat.powerStep;
      const lossC = 1 - eff, lossD = 1 / eff - 1;
      let cost = 0, sc = 0, arb = 0, tar = 0;
      let impTot = 0, expTot = 0, chargeTot = 0, dischargeTot = 0, lossesTot = 0;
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
        let cPv = 0, cG = 0, d = 0;
        if (pvs > 0 && pvOk[t]) {
          cPv = bat.charge(pvs, true);
          if (cPv > 0) sc -= cPv * sell[t];
        }
        if (gridOk[t] && gridBudget > 0) {
          cG = bat.charge(gridBudget, false, powerStep - cPv);
          if (cG > 0) { gridBudget -= cG; arb -= cG * spotC[t]; tar -= cG * ttc[t]; }
        }
        if (res > 0 && disOk[t] && cPv === 0 && cG === 0) {
          const [del, pvFrac] = bat.discharge(res);
          d = del;
          if (d > 0) {
            const spotValue = d * spotC[t];
            sc += spotValue * pvFrac;
            arb += spotValue * (1 - pvFrac);
            tar += d * ttc[t];
          }
        }
        const imp = res + cG - d;
        const exp = pvs - cPv;
        cost += imp * buy[t] - exp * sell[t];
        if (cPv > 0 || cG > 0 || d > 0) {
          const c = cPv + cG;
          const stepLoss = c * lossC + d * lossD;
          chargeTot += c; dischargeTot += d; lossesTot += stepLoss;
          if (bat.soc < bat.socMin - tol || bat.soc > bat.socMax + tol) {
            throw new EnergyBalanceError(`SoC outside window at step ${t}`);
          }
          const err = p + imp - lo - exp - stepLoss - (c * eff - d / eff);
          if (err > tol || err < -tol) throw new EnergyBalanceError(`Energy balance violated at step ${t}`);
        }
        impTot += imp; expTot += exp;
      }
      if (Math.abs(bat.socMin + chargeTot * eff - dischargeTot / eff - bat.soc) > tol * n) {
        throw new EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state");
      }
      if (Math.abs(bat.storedPv + bat.storedGrid - bat.usable()) > tol * n) {
        throw new EnergyBalanceError("Battery origin buckets diverged from SoC");
      }
      return {
        cost, baseline: baseline === undefined ? baselineCost(pv, load, prices) : baseline, sc, arb, tar,
        imp: impTot, exp: expTot, charge: chargeTot, discharge: dischargeTot, losses: lossesTot,
      };
    }

    function simulateLifetime(req) {
      const spot = cols["spot_" + req.site.price_area];
      const pv = new Float64Array(n);
      if (req.pv) {
        const prof = cols["pv_" + req.pv.orientation];
        for (let t = 0; t < n; t++) pv[t] = prof[t] * req.pv.kwp;
      }
      const shares = cols["cons_" + req.consumption.profile];
      let shareSum = 0;
      for (let t = 0; t < n; t++) shareSum += shares[t];
      const scale = req.consumption.annual_kwh / shareSum;
      const load = new Float64Array(n);
      for (let t = 0; t < n; t++) load[t] = shares[t] * scale;

      const scenario = req.scenario.tax_scenario;
      const y1 = buildPrices(spot, req.site, scenario, startYear);
      const elafY1 = elafgiftForYear(scenario, startYear);
      const energinetY1 = energinetForYear(startYear);
      const strategies = {
        self_consumption: planSelfConsumption,
        price_optimized: makePriceOptimized(req.battery.roundtrip_efficiency),
      };
      const plans = {};
      for (const name in strategies) plans[name] = buildYearPlan(y1.buy, pv, load, strategies[name]);

      const deg = req.battery.calendar_degradation_pct_yr / 100;
      const years = { self_consumption: [], price_optimized: [] };
      const noPvYears = [];
      const zeros = new Float64Array(n);
      // faster-sizing: years with the same price shift share the shifted prices and
      // the no-battery baselines; a year in which the battery never acts (no charge
      // opportunity, e.g. self-consumption without PV) does not depend on the
      // battery, so later years with the same strategy and shift reuse its result.
      const byDelta = new Map();
      const idle = new Map();
      for (let off = 0; off < req.battery.lifetime_years; off++) {
        const delta = ((elafgiftForYear(scenario, startYear + off) - elafY1)
          + (energinetForYear(startYear + off) - energinetY1)) * vat;
        let shared = byDelta.get(delta);
        if (shared === undefined) {
          const prices = delta === 0 ? y1 : {
            buy: y1.buy.map((v) => v + delta), sell: y1.sell, spotC: y1.spotC,
            ttc: y1.ttc.map((v) => v + delta),
          };
          shared = { prices, noPv: baselineCost(zeros, load, prices), base: baselineCost(pv, load, prices) };
          byDelta.set(delta, shared);
        }
        const prices = shared.prices;
        noPvYears.push(shared.noPv);
        const capacityFactor = Math.max(1 - deg * off, 0.05);
        for (const name in strategies) {
          const idleKey = name + "|" + delta;
          let run = idle.get(idleKey);
          if (run === undefined) {
            run = runYear(pv, load, prices, plans[name], new Battery(req.battery, capacityFactor), shared.base);
            if (run.charge === 0 && run.discharge === 0) idle.set(idleKey, run);
          }
          years[name].push({ ...run });
        }
      }
      return { years, noPvYears };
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
    function economics(name, headline, upper, req) {
      const price = req.battery.price_dkk_installed, horizon = req.battery.lifetime_years;
      const rate = req.scenario.discount_rate;
      const lh = aggregate(headline), lu = aggregate(upper);
      const avgLow = total(lh) / horizon, avgHigh = total(lu) / horizon;
      return {
        strategy: name, label_da: manifest.strategy_labels[name],
        year1: breakdown(headline[0]), year1_upper: breakdown(upper[0]),
        lifetime: breakdown(lh), lifetime_upper: breakdown(lu),
        annual_savings_dkk_low: avgLow, annual_savings_dkk_high: avgHigh,
        payback_years_low: payback(price, avgHigh, horizon),
        payback_years_high: payback(price, avgLow, horizon),
        npv_dkk: npv(price, headline.map(total), rate),
        npv_dkk_high: npv(price, upper.map(total), rate),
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
      const avgLow = sum(low) / horizon, avgHigh = sum(high) / horizon;
      return {
        price_dkk_installed: price,
        annual_savings_dkk_low: avgLow,
        annual_savings_dkk_high: avgHigh,
        payback_years_low: payback(price, avgHigh, horizon),
        payback_years_high: payback(price, avgLow, horizon),
        npv_dkk: npv(price, low, rate),
        npv_dkk_high: npv(price, high, rate),
      };
    }

    function assumptions(req) {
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
        `Batteridegradering: lineær ${fmtPercent(req.battery.calendar_degradation_pct_yr, 1)}/år over ${req.battery.lifetime_years} år; hvert år simuleres med reduceret kapacitet.`,
        `Prisoptimeret styring antager kendte day-ahead-priser; gevinsten er skaleret med realismefaktor ${fmtNumber(req.scenario.realism_factor, 2)} (interval viser begge).`,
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
      return { errors, req: { battery, pv, consumption, site, scenario } };
    }

    function runSimulation(req) {
      const { years, noPvYears } = simulateLifetime(req);
      const a = years.self_consumption, b = years.price_optimized;
      const bHeadline = b.map((y, i) => blend(y, a[i], req.scenario.realism_factor));
      return {
        strategies: {
          self_consumption: economics("self_consumption", a, a, req),
          price_optimized: economics("price_optimized", bHeadline, b, req),
        },
        reference_year: manifest.reference_year,
        assumptions: assumptions(req),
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
    }

    return {
      catalog: () => manifest.tenant,
      engineVersion: manifest.engine_version,
      normalize,
      runSimulation,
    };
  }

  const api = { createEngine, EnergyBalanceError, pyFixed, fmtNumber };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BessEngine = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
