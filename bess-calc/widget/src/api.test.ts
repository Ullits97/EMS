import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient } from "./api";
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
});

describe("ApiClient", () => {
  const client = new ApiClient("https://api.example", "acme el/vvs");

  it("fetches the URL-encoded tenant catalog", async () => {
    const fetchMock = stubFetch(200, { tenant_id: "x" });
    await expect(client.catalog()).resolves.toEqual({ tenant_id: "x" });
    expect(fetchMock).toHaveBeenCalledWith(
      "https://api.example/api/v1/tenants/acme%20el%2Fvvs/catalog",
    );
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
    });
  });

  it("opts into the sensitivity block when asked", async () => {
    const fetchMock = stubFetch(200, { ok: true });
    await client.simulate({ site: {} } as unknown as SimulationRequest, true);
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init?.body as string).include_sensitivity).toBe(true);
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
    ["catalog", () => client.catalog(), "Katalog kunne ikke hentes (500)"],
    ["simulate", () => client.simulate({} as SimulationRequest), "Beregningen fejlede (500)"],
    [
      "submitLead",
      () => client.submitLead({} as LeadContact, {} as SimulationRequest, {} as SimulationResult),
      "Kunne ikke sende oplysningerne (500)",
    ],
  ])("%s surfaces a Danish error on HTTP failure", async (_name, call, message) => {
    stubFetch(500, {});
    await expect(call()).rejects.toThrow(message);
  });
});
