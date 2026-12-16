import { expect, request, test } from "@playwright/test";
import { API, login, PASSWORD, seedSteel, SUPERADMIN, watch } from "./helpers";

const REASON = "Pabrik tidak memakai bahan bakar fosil";

test("TC-05 & TC-10: status kebutuhan, pengecualian, dan jejaknya di log audit", async ({ page }) => {
  const s = await seedSteel("empty");
  const problems = watch(page);
  await login(page, SUPERADMIN.email, SUPERADMIN.password);

  await test.step("Scope 1/2 menolak alasan < 15 karakter", async () => {
    await page.goto(`/superadmin/perusahaan/${s.companyId}`);
    const bbm = page.getByRole("radiogroup", { name: /^Status BBM/ });
    await bbm.getByRole("radio", { name: "Tidak berlaku" }).click();
    await page.getByRole("button", { name: "Tinjau dampak" }).click();
    const dialog = page.getByRole("dialog");
    const save = dialog.getByRole("button", { name: "Simpan perubahan" });
    await dialog.getByRole("textbox").fill("terlalu pendek"); // 14 karakter
    await expect(dialog.getByText(/minimal 15 karakter/).first()).toBeVisible();
    await expect(save).toBeDisabled();
    await dialog.getByRole("textbox").fill(REASON);
    await save.click();
    await expect(page.getByText("Perubahan disimpan")).toBeVisible();
    await expect(bbm.getByRole("radio", { name: "Tidak berlaku" })).toBeChecked();
  });

  await test.step("Pabrik & produksi tidak bisa Tidak berlaku", async () => {
    const row = page.getByRole("radiogroup", { name: /^Status Pabrik & produksi/ });
    await expect(row.getByRole("radio", { name: "Tidak berlaku" })).toHaveAttribute("aria-disabled", "true");
  });

  await test.step("permintaan pengecualian perusahaan disetujui", async () => {
    const ctx = await request.newContext({ baseURL: API });
    const op = await (await ctx.post("/api/auth/login", { data: { email: s.company, password: PASSWORD } })).json();
    const r = await ctx.post("/api/company/exception-requests", { headers: { Authorization: `Bearer ${op.access_token}` },
      data: { type_code: "transport", requested_status: "not_applicable", reason: "Pengiriman ditanggung pembeli (FOB)" } });
    expect(r.status()).toBe(201);
    await ctx.dispose();
    await page.goto("/superadmin/pengecualian");
    await page.getByRole("region", { name: new RegExp(s.name) }).getByRole("button", { name: "Setujui" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Setujui permintaan" }).click();
    await expect(page.getByText("Permintaan disetujui")).toBeVisible();
  });

  await test.step("log audit memuat pelaku, nilai lama → baru, dan alasan", async () => {
    await page.goto("/superadmin/audit");
    await page.getByLabel("Perusahaan", { exact: true }).selectOption({ label: s.name });
    const row = page.getByRole("row", { name: /Status BBM/ });
    await expect(row).toContainText("Wajib → Tidak berlaku");
    await expect(row).toContainText(REASON);
    await expect(page.getByRole("row", { name: /Menyetujui pengecualian/ })).toBeVisible();
  });
  expect(problems).toEqual([]);
});
