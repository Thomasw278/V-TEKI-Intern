import { expect, request, type APIRequestContext, type Page } from "@playwright/test";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

export const API = process.env.E2E_API_URL ?? "http://localhost:8000";
export const PASSWORD = "Sandi-E2E-123";
/** Akun demo dari `python -m app.seed_skenario`. */
export const SUPERADMIN = {
  email: process.env.E2E_SUPERADMIN_EMAIL ?? "pengelola@vteki.id",
  password: process.env.E2E_SUPERADMIN_PASSWORD ?? "ukdwseru",
};
const DOCS = path.resolve(__dirname, "../../docs/dokumen-uji-cbam");
export const sectorFiles = (sector: string) =>
  readdirSync(path.join(DOCS, sector)).filter((f) => f.endsWith(".pdf")).map((f) => path.join(DOCS, sector, f));
export const unique = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export async function login(page: Page, email: string, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.locator("input[autocomplete=current-password]").fill(password);
  await page.getByRole("button", { name: "Masuk", exact: true }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
}

/** Kumpulkan error console, permintaan gagal, dan respons 4xx/5xx selama tes. */
export function watch(page: Page) {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) problems.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
  });
  page.on("requestfailed", (r) => {
    const why = r.failure()?.errorText ?? "";
    if (!/ERR_ABORTED/.test(why)) problems.push(`gagal: ${r.method()} ${r.url()} ${why}`); // aborted = pindah halaman
  });
  return problems;
}

async function ok(r: Awaited<ReturnType<APIRequestContext["get"]>>) {
  expect(r.ok(), `${r.url()} ${r.status()} ${await r.text()}`).toBeTruthy();
  return r.status() === 204 ? null : r.json();
}

/** Perusahaan baja + admin peninjau lewat API. `stage` menentukan sejauh apa datanya disiapkan. */
export async function seedSteel(stage: "empty" | "submitted" | "locked") {
  const ctx = await request.newContext({ baseURL: API });
  const id = unique();
  const company = `op-${id}@example.com`, reviewer = `adm-${id}@example.com`;
  const reg = await ok(await ctx.post("/api/auth/register", { data: {
    company: { name: `PT Baja ${id}`, sector: "Besi & baja", address: "Jl. Raya Anyer Km 12", city: "Cilegon", province: "Banten", allocation_method: "mass", grid_system: "jamali" },
    facilities: [{ name: "Pabrik baja Cilegon", type: "pabrik", capacity_tph: "120" }],
    products: [{ code: "HRC", name: "Hot rolled coil", cn_code: "7208 51 20", price_per_kg: "9500" }, { code: "WR", name: "Wire rod", cn_code: "7213 91 10", price_per_kg: "9000" }],
    account: { name: "Rina Operator", email: company, password: PASSWORD }, first_year: 2026 } }));
  const op = { Authorization: `Bearer ${reg.access_token}` }, cid = reg.company.id, pid = reg.periods[0].id;
  const su = await ok(await ctx.post("/api/auth/login", { data: SUPERADMIN }));
  const suH = { Authorization: `Bearer ${su.access_token}` };
  const adm = await ok(await ctx.post("/api/superadmin/admins", { headers: suH, data: { email: reviewer, name: "Budi Peninjau", password: PASSWORD } }));
  await ok(await ctx.post(`/api/superadmin/admins/${adm.id}/companies/${cid}`, { headers: suH }));
  let docId = 0;
  if (stage !== "empty") {
    for (const f of sectorFiles("baja"))
      await ok(await ctx.post(`/api/periods/${pid}/documents`, { headers: op, multipart: { files: { name: path.basename(f), mimeType: "application/pdf", buffer: readFileSync(f) } } }));
    let docs: { id: number; status: string }[] = [];
    await expect.poll(async () => {
      docs = await ok(await ctx.get(`/api/periods/${pid}/documents`, { headers: op }));
      return docs.every((d) => d.status === "needs_review");
    }, { timeout: 60_000 }).toBe(true);
    for (const d of docs) await ok(await ctx.post(`/api/documents/${d.id}/validate`, { headers: op }));
    docId = docs[0].id;
    if (stage === "locked") {
      const a = await ok(await ctx.post("/api/auth/login", { data: { email: reviewer, password: PASSWORD } }));
      const h = { Authorization: `Bearer ${a.access_token}`, "X-Company-Id": String(cid) };
      for (const d of docs) await ok(await ctx.post(`/api/documents/${d.id}/approve`, { headers: h }));
      for (const f of await ok(await ctx.get("/api/factors", { headers: h }))) await ok(await ctx.post(`/api/factors/${f.id}/approve`, { headers: h }));
      await ok(await ctx.post(`/api/periods/${pid}/calculate`, { headers: h, data: {} }));
      await ok(await ctx.post(`/api/periods/${pid}/lock`, { headers: h }));
    }
  }
  await ctx.dispose();
  return { company, reviewer, companyId: cid as number, periodId: pid as number, docId, name: `PT Baja ${id}` };
}
