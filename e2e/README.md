# E2E KarbonLens (Playwright)

Prasyarat: backend di :8000 dan frontend di :3000 berjalan dengan **database uji** yang sudah diisi
`python -m app.seed_skenario`. Test membuat akun `@example.com` baru setiap kali jalan; jangan arahkan ke data asli.

```
npm install
npx playwright install chromium
npx playwright test                       # desktop, mobile, dan audit UI
npx playwright test --project=desktop     # satu ukuran saja
```

- `tests/main-flow.spec.ts`: daftar sampai verifikasi publik, seluruhnya lewat antarmuka.
- `tests/auth.spec.ts`: halaman terproteksi, peran, XSS, registrasi.
- `tests/ui-audit.spec.ts`: overflow, error browser, dan axe di 375/768/1280 px. Screenshot dan `report-*.json` ada di `ui-audit/`.

Variabel opsional: `E2E_BASE_URL`, `E2E_API_URL`, `E2E_SUPERADMIN_EMAIL`, `E2E_SUPERADMIN_PASSWORD`.
