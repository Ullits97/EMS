// Browser port of engine/src/besscalc/custom_load.py: the customer's own metered
// load series (e.g. from Eloverblik) instead of a bundled profile. Same validation,
// same derived fields (annual_kwh, series_info with a SHA-256 digest) and the same
// float operations as the Python engine, so results match bit for bit
// (engine/tests/test_standalone_parity.py). Used by engine.js.
(function (root) {
  "use strict";

  const HOURLY_POINTS = [8760, 8784];
  const QUARTER_POINTS = [35040, 35136];
  const MAX_SERIES_POINTS = 35136;
  const MAX_KW = 100.0;
  const FEB29_DAY = 31 + 28;

  // ---- SHA-256 (FIPS 180-4), synchronous so runSimulation stays synchronous ----
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);

  function sha256Hex(bytes) {
    const len = bytes.length;
    const padded = new Uint8Array(((len + 9 + 63) >> 6) << 6);
    padded.set(bytes);
    padded[len] = 0x80;
    const dv = new DataView(padded.buffer);
    dv.setUint32(padded.length - 8, Math.floor(len / 0x20000000), false);
    dv.setUint32(padded.length - 4, (len * 8) >>> 0, false);
    const h = new Uint32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ]);
    const w = new Uint32Array(64);
    for (let off = 0; off < padded.length; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 64; i++) {
        const a = w[i - 15], b = w[i - 2];
        const s0 = ((a >>> 7) | (a << 25)) ^ ((a >>> 18) | (a << 14)) ^ (a >>> 3);
        const s1 = ((b >>> 17) | (b << 15)) ^ ((b >>> 19) | (b << 13)) ^ (b >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [A, B, C, D, E, F, G, H] = h;
      for (let i = 0; i < 64; i++) {
        const S1 = ((E >>> 6) | (E << 26)) ^ ((E >>> 11) | (E << 21)) ^ ((E >>> 25) | (E << 7));
        const ch = (E & F) ^ (~E & G);
        const t1 = (H + S1 + ch + K[i] + w[i]) >>> 0;
        const S0 = ((A >>> 2) | (A << 30)) ^ ((A >>> 13) | (A << 19)) ^ ((A >>> 22) | (A << 10));
        const maj = (A & B) ^ (A & C) ^ (B & C);
        const t2 = (S0 + maj) >>> 0;
        H = G; G = F; F = E; E = (D + t1) >>> 0;
        D = C; C = B; B = A; A = (t1 + t2) >>> 0;
      }
      h[0] += A; h[1] += B; h[2] += C; h[3] += D; h[4] += E; h[5] += F; h[6] += G; h[7] += H;
    }
    return Array.from(h, (x) => x.toString(16).padStart(8, "0")).join("");
  }

  // float64 little-endian bytes of the series, then of the export series (as Python).
  function seriesDigest(series, exp) {
    const total = series.length + (exp ? exp.length : 0);
    const buf = new ArrayBuffer(total * 8);
    const dv = new DataView(buf);
    series.forEach((v, i) => dv.setFloat64(i * 8, v, true));
    if (exp) exp.forEach((v, i) => dv.setFloat64((series.length + i) * 8, v, true));
    return sha256Hex(new Uint8Array(buf));
  }

  function seqSum(values) {
    let total = 0.0;
    for (const v of values) total += v;
    return total;
  }

  // The values that map onto a non-leap reference year (29 February dropped).
  function usedValues(values) {
    const n = values.length;
    if (n === HOURLY_POINTS[1] || n === QUARTER_POINTS[1]) {
      const perDay = n === HOURLY_POINTS[1] ? 24 : 96;
      const lo = FEB29_DAY * perDay;
      return values.slice(0, lo).concat(values.slice(lo + perDay));
    }
    return values;
  }

  const isNum = (v) => typeof v === "number" && Number.isFinite(v);

  // ---- request validation (ConsumptionSpec / SimulationRequest hooks) -------------
  function checkList(c, key, path, errors) {
    const v = c[key];
    if (v == null) return null;
    if (!Array.isArray(v)) {
      errors.push({ loc: [...path, key], msg: "Input should be a valid list" });
      return null;
    }
    if (v.length > MAX_SERIES_POINTS) {
      errors.push({ loc: [...path, key], msg: `List should have at most ${MAX_SERIES_POINTS} items` });
      return null;
    }
    const bad = v.findIndex((x) => !isNum(x));
    if (bad >= 0) {
      errors.push({ loc: [...path, key, bad], msg: "Input should be a finite number" });
      return null;
    }
    return v;
  }

  function checkValues(values, name) {
    const n = values.length;
    if (!HOURLY_POINTS.includes(n) && !QUARTER_POINTS.includes(n)) {
      return `${name} skal have 8760 eller 8784 timeværdier eller 35040 eller 35136 kvartersværdier (fik ${n})`;
    }
    const cap = MAX_KW * (HOURLY_POINTS.includes(n) ? 1.0 : 0.25);
    const i = values.findIndex((v) => v < 0 || v > cap);
    return i >= 0 ? `${name}[${i}] er uden for 0–${cap} kWh` : null;
  }

  function checkInfo(info, path, errors) {
    const ok = info !== null && typeof info === "object" &&
      typeof info.sha256 === "string" && /^[0-9a-f]{64}$/.test(info.sha256) &&
      Number.isInteger(info.points) && (info.resolution_minutes === 15 || info.resolution_minutes === 60) &&
      typeof info.net_of_pv === "boolean" &&
      (info.annual_export_kwh == null || isNum(info.annual_export_kwh));
    if (!ok) {
      errors.push({ loc: [...path, "series_info"], msg: "Invalid series_info" });
      return null;
    }
    return {
      sha256: info.sha256, points: info.points, resolution_minutes: info.resolution_minutes,
      net_of_pv: info.net_of_pv,
      annual_export_kwh: info.annual_export_kwh == null ? null : info.annual_export_kwh,
    };
  }

  // Adds the optional series fields to `consumption` (pydantic's field order,
  // None omitted) and returns whether annual_kwh is derived from the series.
  function normalizeConsumption(c, path, errors, consumption) {
    const series = checkList(c, "series_kwh", path, errors);
    const exp = checkList(c, "export_series_kwh", path, errors);
    const net = c.series_net_of_pv;
    if (net != null && typeof net !== "boolean") {
      errors.push({ loc: [...path, "series_net_of_pv"], msg: "Input should be a valid boolean" });
    }
    const givenInfo = c.series_info == null ? null : checkInfo(c.series_info, path, errors);
    if (series !== null) consumption.series_kwh = series;
    if (exp !== null) consumption.export_series_kwh = exp;
    if (net != null) consumption.series_net_of_pv = net;
    if (givenInfo !== null) consumption.series_info = givenInfo;
    if (c.series_kwh == null) {
      if (c.export_series_kwh != null || net != null) {
        errors.push({ loc: path, msg: "export_series_kwh og series_net_of_pv kræver series_kwh" });
      }
      return;
    }
    if (series === null) return;
    let msg = checkValues(series, "series_kwh");
    if (!msg && exp !== null) {
      if (exp.length !== series.length) msg = "export_series_kwh skal have samme længde som series_kwh";
      else msg = checkValues(exp, "export_series_kwh");
      if (!msg && net === false) msg = "export_series_kwh betyder nettomåling (series_net_of_pv må ikke være false)";
    }
    const annual = msg ? 0 : seqSum(usedValues(series));
    if (!msg && !(annual > 0)) msg = "series_kwh skal have et samlet forbrug over 0 kWh";
    if (msg) {
      errors.push({ loc: path, msg });
      return;
    }
    consumption.annual_kwh = annual;
    consumption.series_info = {
      sha256: seriesDigest(series, exp),
      points: series.length,
      resolution_minutes: HOURLY_POINTS.includes(series.length) ? 60 : 15,
      net_of_pv: Boolean(net) || exp !== null,
      annual_export_kwh: exp === null ? null : seqSum(usedValues(exp)),
    };
  }

  function checkRequest(req, errors) {
    const c = req.consumption;
    if (c && c.series_kwh && c.series_info && c.series_info.net_of_pv && req.pv === null) {
      errors.push({ loc: ["body", "request"], msg: "Forbrug målt efter egne solceller (nettomåling) kræver pv" });
    }
  }

  // ---- engine hooks -----------------------------------------------------------------
  function toSlots(values, n) {
    if (values.length === n) return Float64Array.from(values);
    if (values.length * 4 === n) {
      const out = new Float64Array(n);
      for (let i = 0; i < values.length; i++) {
        const q = values[i] / 4.0;
        out[4 * i] = q; out[4 * i + 1] = q; out[4 * i + 2] = q; out[4 * i + 3] = q;
      }
      return out;
    }
    const err = new Error(`Måleserien (${values.length} værdier) passer ikke til referenceåret (${n} kvarterer)`);
    err.status = 422;
    throw err;
  }

  // (pv, load) for a request with series_kwh; `pv` is the modelled PV.
  function pvLoad(req, pv, n) {
    const c = req.consumption;
    const load = toSlots(usedValues(c.series_kwh), n);
    if (!c.series_info.net_of_pv) return { pv, load };
    if (!c.export_series_kwh) return { pv: new Float64Array(n), load };
    const e = toSlots(usedValues(c.export_series_kwh), n);
    const pvEff = new Float64Array(n), gross = new Float64Array(n);
    for (let t = 0; t < n; t++) {
      pvEff[t] = Math.max(pv[t], e[t] - load[t]);
      gross[t] = load[t] - e[t] + pvEff[t];
    }
    return { pv: pvEff, load: gross };
  }

  function requireSeries(req) {
    const c = req.consumption;
    if (c.series_kwh == null && c.series_info != null) {
      const err = new Error("consumption.series_info er angivet uden series_kwh — send selve måleserien");
      err.status = 422;
      throw err;
    }
  }

  // The request without the series values (series_info carries the digest).
  function echoRequest(req) {
    const c = req.consumption;
    if (c.series_kwh == null && c.export_series_kwh == null && c.series_net_of_pv == null) return req;
    const consumption = {};
    for (const [k, v] of Object.entries(c)) {
      if (k !== "series_kwh" && k !== "export_series_kwh" && k !== "series_net_of_pv") consumption[k] = v;
    }
    return { ...req, consumption };
  }

  function patchAssumptions(req, lines, fmtNumber) {
    const info = req.consumption.series_info;
    if (!info) return lines;
    const res = info.resolution_minutes === 60 ? "timeværdier (fordelt ligeligt på kvarterer)" : "kvartersværdier";
    const line = "Forbrug: dit eget målte forbrug (fx fra Eloverblik), " +
      `${fmtNumber(req.consumption.annual_kwh)} kWh/år købt fra nettet i ${res}, ` +
      "lagt på referenceårets kalender med samme ugedage.";
    const out = lines.map((a) => (a.startsWith("Forbrugsprofil:") ? line : a));
    if (info.net_of_pv && info.annual_export_kwh !== null) {
      out.push(
        "Dit forbrug er målt efter egne solceller (nettomåling). Det samlede forbrug er " +
          "genskabt som købt strøm + modelleret solcelleproduktion − solgt strøm " +
          `(${fmtNumber(info.annual_export_kwh)} kWh/år solgt ifølge målingerne); hvor den målte ` +
          "eksport er større end modellen, er produktionen hævet tilsvarende. Uden batteri " +
          "svarer købt og solgt strøm dermed til dine målinger.",
      );
    } else if (info.net_of_pv) {
      out.push(
        "Dit forbrug er målt efter egne solceller (nettomåling), og der er ikke angivet " +
          "målt salg til nettet. Beregningen bruger derfor den købte strøm direkte og medregner " +
          "ikke solcelleoverskud, som batteriet kunne gemme — besparelsen ved egetforbrug er " +
          "undervurderet. Hent også produktionsmålepunktet i Eloverblik for et bedre resultat.",
      );
    }
    return out;
  }

  const api = {
    sha256Hex, seriesDigest, normalizeConsumption, checkRequest, pvLoad, requireSeries,
    echoRequest, patchAssumptions,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BessCustomLoad = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
