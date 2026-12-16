import { expect, test } from "@playwright/test";
import { login, PASSWORD, sectorFiles, seedSteel, SUPERADMIN, unique, watch } from "./helpers";

/** Skenario 1 di docs/Workflow Skenario Aplikasi.pdf, seluruhnya lewat antarmuka. */
test("alur lengkap: daftar → tugaskan admin → unggah → ajukan → setujui → hitung → kunci → verifikasi publik", async ({ page }) => {
  test.setTimeout(240_000);
  const id = unique(), name = `PT Baja E2E ${id}`, company = `op-${id}@example.com`, reviewer = `adm-${id}@example.com`;
  const problems = watch(page);
  const signOut = async () => {
    await page.waitForLoadState("networkidle"); // keluar saat dasbor masih memuat menghasilkan 401 yang tidak berarti
    await page.getByRole("button", { name: "Menu akun" }).click();
    await page.locator(".menu-pop").getByRole("button", { name: "Keluar" }).click(); // sidebar punya tombol Keluar sendiri
    await page.waitForURL("**/login");
  };
  const next = () => page.getByRole("button", { name: "Lanjut", exact: true }).click();

  await test.step("perusahaan mendaftar", async () => {
    await page.goto("/register");
    await page.getByLabel("Nama perusahaan").fill(name);
    await page.getByLabel("Alamat").fill("Jl. Raya Anyer Km 12");
    await page.getByLabel("Provinsi").fill("Banten");
    await page.getByLabel("Kabupaten / kota").fill("Cilegon");
    await next();
    await page.getByPlaceholder("Pabrik baja Cilegon").fill("Pabrik baja Cilegon");
    await page.getByRole("button", { name: "Tambah produk" }).click();
    const wr = page.locator(".repeat").last().locator("input");
    await wr.nth(0).fill("WR");
    await wr.nth(1).fill("Wire rod");
    await wr.nth(2).fill("7213 91 10");
    await next();
    await page.getByLabel("Periode pelaporan pertama").fill("2026");
    await next();
    await page.getByLabel("Nama penanggung jawab").fill("Andi Wijaya");
    await page.getByLabel("Email perusahaan").fill(company);
    await page.getByLabel("Kata sandi", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Ulangi kata sandi").fill(PASSWORD);
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Daftarkan perusahaan" }).click();
    await page.waitForURL("**/dashboard");
    await signOut();
  });

  await test.step("superadmin membuat & menugaskan admin peninjau", async () => {
    await login(page, SUPERADMIN.email, SUPERADMIN.password);
    await page.goto("/superadmin/admin");
    await page.locator("#a-name").fill(`Budi ${id}`);
    await page.locator("#a-email").fill(reviewer);
    await page.locator("#a-pw").fill(PASSWORD);
    await page.getByRole("button", { name: "Buat admin" }).click();
    const row = page.locator(".stack.tight", { hasText: reviewer });
    await row.locator("select").selectOption({ label: name });
    await row.getByRole("button", { name: "Tugaskan" }).click();
    await expect(row.getByRole("button", { name: `Cabut ${name}` })).toBeVisible();
    await signOut();
  });

  await test.step("perusahaan mengunggah 5 dokumen lalu mengajukan semuanya", async () => {
    await login(page, company);
    await page.goto("/dokumen");
    await page.locator("input[type=file]").setInputFiles(sectorFiles("baja"));
    await page.getByRole("tab", { name: "Semua dokumen (5)" }).click();
    await expect(page.locator("tbody tr").getByText("Perlu diperiksa")).toHaveCount(5, { timeout: 60_000 });
    await page.goto("/validasi");
    await page.getByLabel("Pilih semua").check();
    await page.getByRole("button", { name: "Ajukan 5 dokumen" }).click();
    await expect(page.getByRole("tab", { name: "Sudah diajukan (5)" })).toBeVisible({ timeout: 30_000 });
    await signOut();
  });

  await test.step("admin menyetujui dokumen & faktor, menghitung, lalu mengunci", async () => {
    await login(page, reviewer);
    await page.getByRole("row", { name: new RegExp(name) }).getByRole("button", { name: "Buka" }).click();
    await page.waitForURL("**/dashboard");
    await page.goto("/validasi");
    await page.getByLabel("Pilih semua").check();
    await page.getByRole("button", { name: "Setujui 5 dokumen" }).click();
    await expect(page.getByRole("tab", { name: "Sudah ditinjau (5)" })).toBeVisible({ timeout: 30_000 });
    await page.goto("/faktor");
    await page.getByRole("button", { name: "Buka semua" }).click();
    const approve = page.getByRole("button", { name: "Setujui", exact: true });
    for (let n = await approve.count(); n > 0; n--) {
      await approve.first().click();
      await expect(approve).toHaveCount(n - 1);
    }
    await page.goto("/kalkulasi");
    await page.getByRole("button", { name: "Jalankan kalkulasi" }).first().click();
    await expect(page.getByText("1,367").first()).toBeVisible({ timeout: 30_000 });
    await page.goto("/laporan");
    await page.getByRole("button", { name: "Setujui & kunci periode" }).click();
    await expect(page.getByRole("button", { name: "Buka revisi v2" })).toBeVisible({ timeout: 30_000 });
  });

  await test.step("pihak luar memeriksa kode verifikasi tanpa login", async () => {
    await page.goto("/pernyataan");
    const code = await page.locator(".stmt-code").innerText();
    expect(code).toMatch(/^[0-9A-F]{4}(-[0-9A-F]{4}){3}$/);
    await signOut();
    await page.goto(`/verifikasi?kode=${code}`);
    await expect(page.getByText("Pernyataan terdaftar dan berlaku")).toBeVisible();
    await expect(page.getByText(name)).toBeVisible();
  });

  // 404 /calculation = "belum ada kalkulasi": dipakai frontend sebagai keadaan kosong
  expect(problems.filter((p) => !/^404 GET .*\/(calculation|statement)$/.test(p))).toEqual([]);
});

test("admin mengembalikan dokumen dengan catatan, perusahaan melihatnya", async ({ page }) => {
  const s = await seedSteel("submitted");
  await login(page, s.reviewer);
  await page.getByRole("row", { name: new RegExp(s.name) }).getByRole("button", { name: "Buka" }).click();
  await page.waitForURL("**/dashboard");
  await page.goto(`/dokumen/${s.docId}`);
  await page.getByRole("button", { name: "Kembalikan" }).click();
  await page.getByLabel("Catatan untuk perusahaan").fill("Volume baris 2 tidak sesuai faktur");
  await page.getByRole("dialog").getByRole("button", { name: "Kembalikan" }).click();
  await expect(page.getByText("Dokumen dikembalikan")).toBeVisible();
  await page.evaluate(() => localStorage.clear());
  await login(page, s.company);
  await page.goto("/validasi");
  await expect(page.getByText("Volume baris 2 tidak sesuai faktur")).toBeVisible();
});

test("faktor emisi: angka tiga desimal tersimpan apa adanya, juga saat hanya sumbernya yang diganti", async ({ page }) => {
  const s = await seedSteel("submitted");
  await login(page, s.reviewer);
  await page.getByRole("row", { name: new RegExp(s.name) }).getByRole("button", { name: "Buka" }).click();
  await page.waitForURL("**/dashboard");
  await page.goto("/faktor");
  await page.getByRole("button", { name: "Buka semua" }).click();
  const row = page.getByRole("row", { name: /diesel_co2/ });
  const edit = async (value: string | null, source: string) => {
    await row.getByRole("button", { name: "Ubah" }).click();
    const dialog = page.getByRole("dialog");
    if (value) await dialog.getByLabel("Nilai").fill(value);
    await dialog.getByLabel("Sumber").fill(source);
    await dialog.getByRole("button", { name: "Simpan sebagai draf" }).click();
    await expect(dialog).toBeHidden();
    await expect(row).toContainText("2,198");
  };
  await edit("2,198", "Uji lab 2026");
  await edit(null, "Uji lab 2026 revisi");
});
