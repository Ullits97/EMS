import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError, errorMessage } from "./api";
import { setFormatLanguage } from "./format";
import { DICTS } from "./i18n";
import type { LeadContact, SimulationRequest, SimulationResult } from "./types";

function stubFetch(status: number, body: unknown) {
  const fn = vi.fn(async (_url: string, _init?: RequestInit) => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setFormatLanguage("da");
});

describe("ApiClient", () => {
  const client = new ApiClient("https://api.example", "acme el/vvs");

  it("fetches the URL-encoded tenant catalog", async () => {
    const fetchMock = stubFetch(200, { tenant_id: "x" });
    await expect(client.catalog()).resolves.toEqual({ tenant_id: "x" });
    expect(fetchMock.mock.calls[0][0]).toBe(
      "https://api.example/api/v1/tenants/acme%20el%2Fvvs/catalog",
    );
    expect(fetchMock.mock.calls[0][1]?.signal).toBeInstanceOf(AbortSignal);
  });

  it("posts simulations wrapped with the tenant id", async () => {
    const fetchMock = stubFetch(200, { ok: true });
    const request = { site: {} } as unknown as SimulationRequest;
    await client.simulate(request);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://api.example/api/v1/simulate");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      tenant_id: "acme el/vvs",
      request,
      include_sensitivity: false,
      language: "da",
    });
  });

  it("opts into the sensitivity block when asked", async () => {
    const fetchMock = stubFetch(200, { ok: true });
    await client.simulate({ site: {} } as unknown as SimulationRequest, true);
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init?.body as string).include_sensitivity).toBe(true);
  });

  it("asks the engine for texts in the requested language", async () => {
    const fetchMock = stubFetch(200, { ok: true });
    await client.simulate({ site: {} } as unknown as SimulationRequest, false, "en");
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init?.body as string).language).toBe("en");
  });

  it("posts leads to the tenant's leads endpoint", async () => {
    const fetchMock = stubFetch(201, { id: 7 });
    const contact = { name: "A" } as unknown as LeadContact;
    const request = {} as SimulationRequest;
    const result = {} as SimulationResult;
    await expect(client.submitLead(contact, request, result)).resolves.toEqual({ id: 7 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://api.example/api/v1/tenants/acme%20el%2Fvvs/leads");
    expect(JSON.parse(init?.body as string)).toEqual({ contact, request, result });
  });

  it.each([
    ["catalog", () => client.catalog(), "Beregneren kunne ikke indlæses"],
    ["simulate", () => client.simulate({} as SimulationRequest), "Beregningen fejlede"],
    [
      "submitLead",
      () => client.submitLead({} as LeadContact, {} as SimulationRequest, {} as SimulationResult),
      "Dine oplysninger kunne ikke sendes",
    ],
  ])("%s surfaces a Danish error on HTTP failure", async (_name, call, message) => {
    stubFetch(500, {});
    const err = await call().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(500);
    expect((err as ApiError).message).toContain(message);
    expect((err as ApiError).message).toContain("(fejl 500)");
  });

  it.each([
    [404, "ikke sat op"],
    [422, "Ret indtastningen"],
    [429, "for mange forespørgsler"],
  ])("maps HTTP %i to a specific Danish message", async (status, text) => {
    stubFetch(status, {});
    await expect(client.simulate({} as SimulationRequest)).rejects.toThrow(text);
  });

  it("reports a network failure without a status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("network down");
      }),
    );
    const err = (await client.catalog().catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBeNull();
    expect(err.message).toContain("internetforbindelse");
    expect(errorMessage(err, DICTS.en)).toContain("internet connection");
  });

  it("renders errors in English when English is active", async () => {
    setFormatLanguage("en");
    stubFetch(429, {});
    const err = (await client.simulate({} as SimulationRequest).catch((e: unknown) => e)) as ApiError;
    expect(err.message).toContain("too many requests");
    expect(errorMessage(err, DICTS.da)).toContain("for mange forespørgsler");
  });
});
