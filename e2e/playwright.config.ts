import { defineConfig } from "@playwright/test";

/** Backend (:8000) dan frontend (:3000) harus sudah berjalan dengan database uji. Lihat e2e/README.md. */
export default defineConfig({
  testDir: "./tests",
  timeout: 120_000,
  expect: { timeout: 10_000 },
  workers: 1, // satu backend & batas login per IP dipakai bersama
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    locale: "id-ID",
    contextOptions: { reducedMotion: "reduce" }, // melewati film pembuka
    actionTimeout: 15_000,
    navigationTimeout: 20_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1280, height: 800 } }, testIgnore: /ui-audit/ },
    { name: "mobile", use: { viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true }, testIgnore: /ui-audit/ },
    { name: "audit", testMatch: /ui-audit/ },
  ],
});
