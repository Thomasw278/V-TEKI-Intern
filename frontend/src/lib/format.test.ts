import { beforeEach, describe, expect, it, vi } from "vitest";
import { checkCn } from "./cnSector";
import { num, toDecimal, toInput } from "./format";

const lang = vi.hoisted(() => ({ now: "id" as "id" | "en" }));
vi.mock("./i18n", () => ({ getLang: () => lang.now, locale: () => (lang.now === "en" ? "en-US" : "id-ID") }));
beforeEach(() => { lang.now = "id"; });

describe("toDecimal", () => {
  it.each([["12.000", "12000"], ["45,5", "45.5"], ["2,198", "2.198"], ["0,870", "0.870"], ["1.533.400,5", "1533400.5"], ["1,533,400.5", "1533400.5"], [" 9 500 ", "9500"]])(
    "Indonesia: %s → %s", (typed, api) => expect(toDecimal(typed)).toBe(api));
  it.each([["12,000", "12000"], ["45.5", "45.5"], ["2.198", "2.198"], ["1,533,400.5", "1533400.5"]])(
    "Inggris: %s → %s", (typed, api) => { lang.now = "en"; expect(toDecimal(typed)).toBe(api); });
  it.each(["", "   ", "abc", "1e5", "1,2,3.4.5", "<script>", "12 ton"])("menolak %j", (typed) => expect(toDecimal(typed)).toBeNull());
});

describe("toInput", () => {
  // formulir yang dibuka lalu disimpan tanpa diubah tidak boleh mengubah nilai
  for (const l of ["id", "en"] as const)
    it.each(["2.19800000", "1.367", "45.00000000", "0.00000273", "12000", "100"])(`${l}: %s bolak-balik tetap sama`, (api) => {
      lang.now = l;
      expect(Number(toDecimal(toInput(api)))).toBe(Number(api));
    });
  it("kosong tetap kosong", () => expect([toInput(null), toInput(undefined), toInput("")]).toEqual(["", "", ""]));
});

describe("num", () => {
  it("memakai pemisah sesuai bahasa", () => { expect(num(30778)).toBe("30.778"); lang.now = "en"; expect(num("30778.5", 1)).toBe("30,778.5"); });
  it("menampilkan strip untuk bukan angka", () => expect([num(null), num(""), num("x"), num(Infinity)]).toEqual(["—", "—", "—", "—"]));
});

describe("checkCn", () => {
  it.each([["7208 51 20", "Besi & baja"], ["2523 10 00", "Semen"], ["3102 10 10", "Pupuk"], ["7601 10 00", "Aluminium"], ["2804 10 00", "Hidrogen"], ["2716 00 00", "Listrik"]])(
    "%s adalah %s", (cn, sector) => expect(checkCn(cn)?.text).toBe(`Sektor CBAM: ${sector}`));
  it("mengenali sawit, pengecualian, dan format salah", () => {
    expect(checkCn("1511 10 90")?.text).toMatch(/Produk sawit/);
    expect(checkCn("7204 10 00")?.text).toMatch(/Dikecualikan/);
    expect(checkCn("72AB")?.ok).toBe(false);
    expect(checkCn("")).toBeNull();
  });
});
