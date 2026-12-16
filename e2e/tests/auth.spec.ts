import { expect, test } from "@playwright/test";
import { API, login, PASSWORD, seedSteel, unique } from "./helpers";

for (const url of ["/dashboard", "/dokumen", "/laporan", "/admin", "/superadmin", "/superadmin/audit"]) {
  test(`tanpa login, ${url} mengarah ke /login`, async ({ page }) => {
    await page.goto(url);
    await page.waitForURL("**/login");
  });
}

test("login salah menampilkan pesan, bukan masuk", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(`tidak-ada-${unique()}@example.com`);
  await page.locator("input[autocomplete=current-password]").fill("salah");
  await page.getByRole("button", { name: "Masuk", exact: true }).click();
  await expect(page.getByText("Email atau kata sandi salah")).toBeVisible();
  await expect(page).toHaveURL(/login/);
});

test("akun perusahaan tidak bisa membuka halaman admin & superadmin", async ({ page }) => {
  const s = await seedSteel("empty");
  await login(page, s.company);
  for (const url of ["/superadmin", "/superadmin/admin"]) {
    await page.goto(url);
    await page.waitForURL("**/dashboard");
  }
  await page.goto("/admin");
  await expect(page.getByText("Halaman ini untuk admin peninjau")).toBeVisible();
});

test("nama perusahaan berisi HTML ditampilkan sebagai teks", async ({ page, request }) => {
  const email = `xss-${unique()}@example.com`, name = `PT <img src=x onerror="window.__xss=1"> 🌱`;
  const r = await request.post(`${API}/api/auth/register`, { data: {
    company: { name, sector: "Besi & baja", address: "<script>window.__xss=1</script>" }, facilities: [],
    products: [{ code: "HRC", name: "<b>Coil</b>", price_per_kg: "1" }], account: { name: "Op", email, password: PASSWORD }, first_year: 2026 } });
  expect(r.status()).toBe(201);
  await login(page, email);
  for (const url of ["/dashboard", "/pengaturan", "/laporan"]) {
    await page.goto(url);
    await page.waitForLoadState("networkidle");
    expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
  }
});

test("registrasi: fasilitas Kebun mengirim jenis tanah yang tampil di layar", async ({ page }) => {
  await page.goto("/register");
  const next = () => page.getByRole("button", { name: "Lanjut", exact: true }).click();
  await next(); // isian kosong ditahan
  await expect(page.getByText("Nama perusahaan minimal 3 karakter")).toBeVisible();
  await page.getByLabel("Nama perusahaan").fill("PT Kebun Uji");
  await page.getByLabel("Alamat").fill("Jl. Uji");
  await page.getByLabel("Provinsi").fill("Riau");
  await page.getByLabel("Kabupaten / kota").fill("Siak");
  await next();
  await page.getByPlaceholder("Pabrik baja Cilegon").fill("Kebun A");
  await page.locator(".repeat select").first().selectOption("kebun");
  await expect(page.locator(".repeat select").nth(1)).toHaveValue("mineral");
  await next();
  await next();
  await page.getByLabel("Nama penanggung jawab").fill("Op Kebun");
  await page.getByLabel("Email perusahaan").fill(`kebun-${unique()}@example.com`);
  await page.getByLabel("Kata sandi", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Ulangi kata sandi").fill(PASSWORD);
  await page.getByRole("checkbox").check();
  const sent = page.waitForRequest((r) => r.url().endsWith("/api/auth/register") && r.method() === "POST");
  await page.getByRole("button", { name: "Daftarkan perusahaan" }).click();
  expect((await sent).postDataJSON().facilities[0].soil_type).toBe("mineral");
  await page.waitForURL("**/dashboard");
});

test("ganti kata sandi: sesi ini tetap masuk, sesi lain berakhir", async ({ page, browser }) => {
  const s = await seedSteel("empty");
  const other = await (await browser.newContext()).newPage();
  for (const p of [page, other]) await login(p, s.company);
  await page.goto("/pengaturan#akun");
  await page.getByLabel("Kata sandi saat ini").fill(PASSWORD);
  await page.getByLabel("Kata sandi baru", { exact: true }).fill(`${PASSWORD}-x`);
  await page.getByLabel("Ulangi kata sandi baru").fill(`${PASSWORD}-x`);
  await page.getByRole("button", { name: /kata sandi/i }).last().click();
  await expect(page.getByText("Kata sandi diganti")).toBeVisible();
  await page.goto("/dokumen");
  await expect(page).toHaveURL(/\/dokumen/);
  await other.goto("/dokumen");
  await expect(other).toHaveURL(/\/login/);
  await other.context().close();
});
