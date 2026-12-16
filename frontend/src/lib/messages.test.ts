import { describe, expect, it } from "vitest";
import { mergeMessages } from "./messages";

const m = (id: number, body = `pesan ${id}`) => ({ id, body });

describe("mergeMessages", () => {
  it("pesan yang sudah tampil tidak ditambah lagi", () => {
    expect(mergeMessages([m(1), m(2)], [m(2)])).toEqual([m(1), m(2)]);
  });
  it("pesan lawan bicara yang lebih dulu disisipkan sebelum pesan sendiri", () => {
    expect(mergeMessages([m(1), m(3)], [m(2), m(3)]).map((x) => x.id)).toEqual([1, 2, 3]);
  });
  it("dua pesan berbeda dengan isi sama tetap dua pesan", () => {
    expect(mergeMessages([m(1, "ok")], [m(2, "ok")])).toHaveLength(2);
  });
  it("data terbaru dipakai, misalnya lampiran yang sudah jadi dokumen", () => {
    expect(mergeMessages([m(1, "lama")], [m(1, "baru")])).toEqual([m(1, "baru")]);
  });
});
