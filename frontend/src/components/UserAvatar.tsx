"use client";

import { initials } from "@/lib/format";
import { getLang } from "@/lib/i18n";

/** Foto profil bulat; jatuh ke inisial bila belum ada foto. */
export function UserAvatar({ name, src, size = 34 }: { name?: string | null; src?: string | null; size?: number }) {
  return (
    <span className="avatar round user-av" style={{ width: size, height: size, fontSize: Math.round(size * 0.36) }}>
      {src ? <img src={src} alt="" /> : initials(name ?? "?")}
    </span>
  );
}

/** Kecilkan & potong tengah gambar menjadi persegi `size` px (JPEG) agar ringan disimpan. */
export function resizeImage(file: File, size = 256): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const s = Math.min(img.width, img.height);
      const c = document.createElement("canvas");
      c.width = c.height = size;
      const ctx = c.getContext("2d");
      if (!ctx) return reject(new Error(getLang() === "en" ? "Canvas is not available" : "Canvas tidak tersedia"));
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, size, size);
      ctx.drawImage(img, (img.width - s) / 2, (img.height - s) / 2, s, s, 0, 0, size, size);
      URL.revokeObjectURL(url);
      let q = 0.88, out = c.toDataURL("image/jpeg", q);
      while (out.length > 60000 && q > 0.4) out = c.toDataURL("image/jpeg", (q -= 0.12));
      resolve(out);
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error(getLang() === "en" ? "The image cannot be read" : "Gambar tidak bisa dibaca")); };
    img.src = url;
  });
}
