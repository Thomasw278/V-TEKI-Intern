/** Gabungkan pesan baru ke daftar yang tampil: satu pesan per id, urut id.
 *  Pesan yang baru dikirim datang dua kali (balasan kirim & pengecekan berkala), jadi id yang sama diganti, bukan ditambah. */
export function mergeMessages<T extends { id: number }>(shown: T[], incoming: T[]): T[] {
  const byId = new Map(shown.map((m) => [m.id, m]));
  incoming.forEach((m) => byId.set(m.id, m));
  return [...byId.values()].sort((a, b) => a.id - b.id);
}
