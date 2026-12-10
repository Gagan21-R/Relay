import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, getRole, ROLES, setRole } from "./api";

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("role switcher state", () => {
  it("defaults to the Duty Officer", () => {
    expect(getRole()).toEqual({ role: "duty_officer", actor: "Duty Officer" });
  });
  it("persists the chosen role and tells listeners", () => {
    const heard = vi.fn();
    window.addEventListener("relay-role", heard);
    setRole("volunteer", "V-002");
    window.removeEventListener("relay-role", heard);
    expect(getRole()).toEqual({ role: "volunteer", actor: "V-002" });
    expect(heard).toHaveBeenCalledOnce();
  });
  it("ignores corrupted storage", () => {
    localStorage.setItem("relay.role", "{not json");
    expect(getRole().role).toBe("duty_officer");
  });
  it("only offers the three roles the backend accepts", () => {
    expect(new Set(ROLES.map((r) => r.role))).toEqual(new Set(["duty_officer", "volunteer", "viewer"]));
  });
});

describe("api client", () => {
  it("sends the acting role with every request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setRole("viewer", "Observer");
    await expect(api("/api/health")).resolves.toEqual({ ok: true });
    const headers = fetchMock.mock.calls[0][1].headers;
    expect(headers["X-Role"]).toBe("viewer");
    expect(headers["X-Actor"]).toBe("Observer");
  });
  it("surfaces the backend's error message and status", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "only a Duty Officer can approve" }), { status: 403 })));
    const err = await api<never>("/api/plans/1/approve", { method: "POST" }).catch((e: ApiError) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.message).toContain("Duty Officer");
  });
  it("reports an unreachable backend as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network down")));
    const err = await api<never>("/api/health").catch((e: ApiError) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
  });
});
