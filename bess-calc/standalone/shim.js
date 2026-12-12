// In-page stand-in for the FastAPI backend (api/main.py): answers every endpoint the
// widget calls from the browser engine port, so the demo needs no server.
// Leads stay in memory in this tab only; nothing is ever sent anywhere.
(function (root) {
  "use strict";

  const LEADS_KEY = "demo";

  function createApiHandler(enginePromise, options) {
    const opts = options || {};
    const leads = [];
    let nextLeadId = 1;

    const reply = (status, body) => ({ status, body });
    const notFoundTenant = (id) => reply(404, { detail: `Ukendt tenant: ${id}` });
    const parse = (text) => {
      try {
        return { ok: true, value: JSON.parse(text) };
      } catch {
        return { ok: false };
      }
    };
    const invalidJson = () => reply(422, { detail: [{ loc: ["body"], msg: "Invalid JSON" }] });
    const optionalString = (v) => (typeof v === "string" && v !== "" ? v : null);

    function leadSummary(lead) {
      const s = lead.result.strategies.price_optimized;
      return {
        id: lead.id,
        created_at: lead.created_at,
        name: lead.contact.name,
        phone: lead.contact.phone,
        email: lead.contact.email,
        annual_kwh: lead.request.consumption.annual_kwh,
        battery_name: lead.request.battery.name,
        pv_kwp: lead.request.pv ? lead.request.pv.kwp : null,
        annual_savings_dkk_low: s.annual_savings_dkk_low,
        annual_savings_dkk_high: s.annual_savings_dkk_high,
        npv_dkk: s.npv_dkk,
        payback_years_low: s.payback_years_low,
        payback_years_high: s.payback_years_high,
      };
    }

    async function handle(method, path, headers, bodyText) {
      const engine = await enginePromise;
      const tenant = engine.catalog();
      const pathOnly = path.split("?")[0];

      if (pathOnly === "/health" && method === "GET") {
        return reply(200, { status: "ok", engine_version: engine.engineVersion });
      }

      const catalog = pathOnly.match(/^\/api\/v1\/tenants\/([^/]+)\/catalog$/);
      if (catalog && method === "GET") {
        const id = decodeURIComponent(catalog[1]);
        if (id !== tenant.tenant_id) return notFoundTenant(id);
        const branding = opts.logoUrl ? { ...tenant.branding, logo_url: opts.logoUrl } : tenant.branding;
        return reply(200, { ...tenant, branding });
      }

      if (pathOnly === "/api/v1/simulate" && method === "POST") {
        const body = parse(bodyText);
        if (!body.ok || !body.value || typeof body.value !== "object") return invalidJson();
        const id = body.value.tenant_id === undefined ? "demo" : body.value.tenant_id;
        const { errors, req } = engine.normalize(body.value.request);
        if (errors.length) return reply(422, { detail: errors });
        if (id !== tenant.tenant_id) return notFoundTenant(id);
        try {
          return reply(200, engine.runSimulation(req));
        } catch (err) {
          // eloverblik hook: unusable custom load series -> 422 like the API
          return reply(err && err.status === 422 ? 422 : 500, { detail: String(err && err.message) });
        }
      }

      // operation-chart hook: year-1 series (api/timeseries.py)
      if (pathOnly === "/api/v1/simulate/timeseries" && method === "POST") {
        const body = parse(bodyText);
        if (!body.ok || !body.value || typeof body.value !== "object") return invalidJson();
        const id = body.value.tenant_id === undefined ? "demo" : body.value.tenant_id;
        const { errors, req } = engine.normalize(body.value.request);
        if (errors.length) return reply(422, { detail: errors });
        if (id !== tenant.tenant_id) return notFoundTenant(id);
        const only = Array.isArray(body.value.strategies) ? body.value.strategies : null;
        try {
          return reply(200, engine.year1Timeseries(req, only));
        } catch (err) {
          return reply(err && err.status === 422 ? 422 : 500, { detail: String(err && err.message) });
        }
      }

      const leadsPath = pathOnly.match(/^\/api\/v1\/tenants\/([^/]+)\/leads$/);
      if (leadsPath && method === "POST") {
        const id = decodeURIComponent(leadsPath[1]);
        const body = parse(bodyText);
        if (!body.ok || !body.value || typeof body.value !== "object") return invalidJson();
        const { contact, request, result } = body.value;
        if (!contact || typeof contact !== "object") {
          return reply(422, { detail: [{ loc: ["body", "contact"], msg: "Field required" }] });
        }
        const { errors, req } = engine.normalize(request);
        if (errors.length) return reply(422, { detail: errors });
        if (!result || typeof result !== "object" || !result.strategies || !result.strategies.price_optimized) {
          return reply(422, { detail: [{ loc: ["body", "result"], msg: "Field required" }] });
        }
        if (id !== tenant.tenant_id) return notFoundTenant(id);
        const clean = {
          name: optionalString(contact.name),
          phone: optionalString(contact.phone),
          email: optionalString(contact.email),
        };
        if (!clean.name && !clean.phone && !clean.email) {
          return reply(422, { detail: "At least one of name/phone/email is required" });
        }
        const lead = {
          id: nextLeadId++,
          tenant_id: id,
          created_at: new Date().toISOString(),
          contact: clean,
          request: engine.compactRequest(req), // eloverblik hook: no series values kept
          result,
        };
        leads.push(lead);
        if (opts.onLead) opts.onLead(leadSummary(lead), lead);
        return reply(200, { id: lead.id });
      }

      if (leadsPath && method === "GET") {
        const id = decodeURIComponent(leadsPath[1]);
        if (id !== tenant.tenant_id) return notFoundTenant(id);
        if (headers["x-leads-key"] !== LEADS_KEY) {
          return reply(403, { detail: "Manglende eller forkert X-Leads-Key" });
        }
        return reply(200, leads.slice().reverse().map(leadSummary));
      }

      return reply(404, { detail: "Not Found" });
    }

    return {
      handle,
      leads: () => leads.map(leadSummary),
      clear: () => { leads.length = 0; },
    };
  }

  function headersToObject(h) {
    const out = {};
    if (!h) return out;
    if (typeof h.forEach === "function" && !Array.isArray(h)) {
      h.forEach((v, k) => { out[k.toLowerCase()] = v; });
    } else if (Array.isArray(h)) {
      h.forEach(([k, v]) => { out[k.toLowerCase()] = v; });
    } else {
      Object.keys(h).forEach((k) => { out[k.toLowerCase()] = h[k]; });
    }
    return out;
  }

  function installFetchShim(apiBase, api, win) {
    const w = win || root;
    const realFetch = w.fetch.bind(w);
    w.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (!url.startsWith(apiBase + "/")) return realFetch(input, init);
      const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
      const headers = headersToObject((init && init.headers) || (input && input.headers));
      const bodyText = init && typeof init.body === "string" ? init.body : "";
      // Let the browser render and paint first (e.g. the result before the
      // follow-up price-scenario request computes): two animation frames, at
      // most 100 ms (tabs in the background get no frames).
      await new Promise((r) => {
        let done = false;
        const go = () => { if (!done) { done = true; setTimeout(r, 0); } };
        const raf = w.requestAnimationFrame;
        if (typeof raf === "function") raf.call(w, () => raf.call(w, go));
        setTimeout(go, 100);
      });
      const { status, body } = await api.handle(method, url.slice(apiBase.length), headers, bodyText);
      return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    };
  }

  const exported = { createApiHandler, installFetchShim, LEADS_KEY };
  if (typeof module !== "undefined" && module.exports) module.exports = exported;
  else root.BessShim = exported;
})(typeof globalThis !== "undefined" ? globalThis : this);
