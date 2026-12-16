import { expect, request, test, type Page } from "@playwright/test";
import { API, login, PASSWORD, seedSteel, sectorFiles } from "./helpers";
import { readFileSync } from "node:fs";
import path from "node:path";

const PDF = sectorFiles("baja")[0];

/** Tunggu pengecekan pesan baru (tiap 8 detik) selesai `n` kali, dihitung dari sekarang. */
async function polls(page: Page, n: number) {
  for (let i = 0; i < n; i++) await page.waitForResponse((r) => r.request().method() === "GET" && /\/api\/messages\/\d+\/\w+\?after=/.test(r.url()), { timeout: 20_000 });
}

async function asCompany(email: string) {
  const ctx = await request.newContext({ baseURL: API });
  const { access_token } = await (await ctx.post("/api/auth/login", { data: { email, password: PASSWORD } })).json();
  return { ctx, headers: { Authorization: `Bearer ${access_token}` } };
}

test("pesan yang dikirim tampil sekali, juga setelah pengecekan pesan baru", async ({ page }) => {
  const s = await seedSteel("empty");
  await login(page, s.company);
  await page.goto(`/pesan?c=${s.companyId}&ch=support`);
  const log = page.getByRole("log");
  const box = page.getByRole("textbox", { name: "Pesan" });

  await box.fill("Halo superadmin");
  await box.press("Enter");
  await expect(log.getByText("Halo superadmin")).toBeVisible();
  await page.locator("input[type=file]").setInputFiles(PDF);
  await page.getByRole("button", { name: "Kirim" }).click();
  await expect(log.getByText(path.basename(PDF))).toBeVisible();

  await polls(page, 2);
  const { ctx, headers } = await asCompany(s.company);
  const saved = (await (await ctx.get(`/api/messages/${s.companyId}/support`, { headers })).json()).messages;
  await ctx.dispose();
  expect(saved, "pesan tersimpan di server").toHaveLength(2);
  await expect(log.locator(".bubble")).toHaveCount(2);
});

test("pesan lawan bicara yang masuk bersamaan tetap tampil, sekali, dan berurutan", async ({ page }) => {
  const s = await seedSteel("empty");
  await login(page, s.reviewer);
  await page.goto(`/pesan?c=${s.companyId}&ch=review`);
  const log = page.getByRole("log");
  const box = page.getByRole("textbox", { name: "Pesan" });
  await expect(box).toBeVisible();
  await polls(page, 1);

  // perusahaan mengirim lebih dulu; layar admin belum mengambilnya saat admin membalas
  const { ctx, headers } = await asCompany(s.company);
  expect((await ctx.post(`/api/messages/${s.companyId}/review`, { headers, data: { body: "Dari perusahaan" } })).status()).toBe(201);
  await ctx.dispose();
  await box.fill("Dari admin");
  await box.press("Enter");
  await polls(page, 2);
  await expect(log.locator(".bubble-text")).toHaveText(["Dari perusahaan", "Dari admin"]);
});

test("penerima bisa membuka PDF dan gambar yang dikirim", async ({ page }) => {
  const s = await seedSteel("empty");
  const { ctx, headers } = await asCompany(s.company);
  const ids: number[] = [];
  for (const [name, mimeType, buffer] of [["tagihan.pdf", "application/pdf", readFileSync(PDF)], ["meter.png", "image/png", await page.screenshot()]] as const) {
    const r = await ctx.post(`/api/messages/${s.companyId}/review/attachments`, { headers, multipart: { files: { name, mimeType, buffer } } });
    ids.push((await r.json())[0].id);
  }
  expect((await ctx.post(`/api/messages/${s.companyId}/review`, { headers, data: { attachment_ids: ids } })).status()).toBe(201);
  await ctx.dispose();

  await login(page, s.reviewer);
  await page.goto(`/pesan?c=${s.companyId}&ch=review`);
  const log = page.getByRole("log");
  const img = log.getByRole("img", { name: "meter.png" });
  await expect(img).toBeVisible();
  expect(await img.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
  const file = page.waitForResponse((r) => r.url().endsWith(`/attachments/${ids[0]}`) && r.request().method() === "GET");
  const tab = page.context().waitForEvent("page");
  await log.getByRole("button", { name: "Buka" }).click();
  expect((await file).status()).toBe(200);
  await tab;
});
