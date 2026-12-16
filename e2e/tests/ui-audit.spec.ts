import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { login, seedSteel, SUPERADMIN, watch } from "./helpers";

/**
 * Audit tampilan: overflow, teks terpotong, error browser, dan axe di 375/768/1280 px.
 * Yang menggagalkan tes: overflow horizontal dan error browser. Sisanya dicatat di ui-audit/report.json.
 */
const OUT = path.resolve(__dirname, "../ui-audit");
const WIDTHS = [375, 768, 1280];
const report: Record<string, unknown>[] = [];
const PUBLIC = ["/", "/login", "/register", "/verifikasi"];
const COMPANY = ["/dashboard", "/dokumen", "/validasi", "/data", "/faktor", "/kalkulasi", "/laporan", "/pernyataan", "/pengaturan", "/pesan"];
const ADMIN = ["/admin", "/dashboard", "/validasi", "/faktor", "/kalkulasi", "/laporan"];
const SUPER = ["/superadmin", "/superadmin/perusahaan", "/superadmin/perusahaan/1", "/superadmin/admin", "/superadmin/katalog", "/superadmin/pengecualian", "/superadmin/profil", "/superadmin/audit", "/pengaturan"];

async function audit(page: Page, who: string, urls: string[]) {
  const problems = watch(page);
  const overflow: string[] = [], browser: string[] = [], a11y: string[] = [];
  for (const url of urls) {
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
      problems.length = 0;
      await page.goto(url);
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(700);
      const layout = await page.evaluate(() => {
        // isi aplikasi digulir di .main-col yang ber-overflow-x: hidden, jadi luapannya tidak terlihat dari <html>
        const main = document.querySelector(".main-col"), html = document.documentElement;
        const root = main && main.scrollWidth > main.clientWidth ? main : html, vw = root.getBoundingClientRect().left + root.clientWidth;
        const label = (e: Element) => `${e.tagName.toLowerCase()}.${String((e as HTMLElement).className).trim().split(/\s+/).join(".")} "${(e.textContent ?? "").trim().slice(0, 40)}"`;
        const shown = (e: Element) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.opacity !== "0"; };
        const els = [...document.body.querySelectorAll("*")].filter(shown);
        return {
          scrollWidth: root.scrollWidth, clientWidth: root.clientWidth,
          outside: root.scrollWidth > root.clientWidth ? els.filter((e) => e.getBoundingClientRect().right > vw + 1).slice(0, 8).map(label) : [],
          clipped: els.filter((e) => {
            const s = getComputedStyle(e);
            return [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim()) && s.overflowX !== "visible" && s.overflowX !== "auto" && s.overflowX !== "scroll" && e.scrollWidth > e.clientWidth + 1;
          }).slice(0, 12).map((e) => `${label(e)} (${getComputedStyle(e).textOverflow})`),
          small: width(els),
        };
        function width(list: Element[]) {
          return list.filter((e) => e.matches("button, a.btn, input:not([type=hidden]), select")).filter((e) => { const r = e.getBoundingClientRect(); return r.width < 24 || r.height < 24; }).slice(0, 8).map(label);
        }
      });
      const errs = problems.filter((p) => !/^404 GET .*\/(calculation|statement)$/.test(p));
      const file = `${who}${url === "/" ? "_landing" : url.replace(/\//g, "_")}-${width}.png`;
      const inner = await page.evaluate(() => document.querySelector(".main-col")?.scrollHeight ?? 0);
      if (width === 1280 && inner > 900) await page.setViewportSize({ width, height: Math.min(inner + 40, 6000) }); // supaya seluruh isi ikut terpotret
      await page.screenshot({ path: path.join(OUT, file), fullPage: true });
      const axe = width === 768 ? null : await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).exclude("iframe").analyze();
      report.push({ who, url, width, ...layout, browser: errs, file,
        axe: axe?.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} :: ${n.any[0]?.message ?? n.all[0]?.message ?? ""}`) })) });
      if (layout.scrollWidth > layout.clientWidth) overflow.push(`${url} @${width}: ${layout.scrollWidth} > ${layout.clientWidth} ${layout.outside[0] ?? ""}`);
      a11y.push(...(axe?.violations ?? []).map((v) => `${url} @${width}: ${v.id} x${v.nodes.length} ${v.nodes[0].target.join(" ")}`));
      browser.push(...errs.map((e) => `${url} @${width}: ${e}`));
    }
  }
  expect.soft(overflow, "overflow horizontal").toEqual([]);
  expect.soft(browser, "error browser").toEqual([]);
  expect.soft(a11y, "pelanggaran WCAG 2.1 A/AA").toEqual([]);
}

test.beforeAll(() => { mkdirSync(OUT, { recursive: true }); });
test.afterEach(({}, info) => { writeFileSync(path.join(OUT, `report-${info.title}.json`), JSON.stringify(report.splice(0), null, 1)); });
test.setTimeout(400_000);

test("publik", async ({ page }) => audit(page, "publik", PUBLIC));
test("perusahaan", async ({ page }) => {
  const s = await seedSteel("locked");
  await login(page, s.company);
  await audit(page, "perusahaan", [...COMPANY, `/dokumen/${s.docId}`]);
});
test("admin", async ({ page }) => {
  const s = await seedSteel("submitted");
  await login(page, s.reviewer);
  await page.getByRole("row", { name: new RegExp(s.name) }).getByRole("button", { name: "Buka" }).click();
  await page.waitForURL("**/dashboard");
  await audit(page, "admin", [...ADMIN, `/dokumen/${s.docId}`]);
});
test("superadmin", async ({ page }) => {
  await login(page, SUPERADMIN.email, SUPERADMIN.password);
  await audit(page, "superadmin", SUPER);
});
