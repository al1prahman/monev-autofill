# RESUME — monev-autofill

Terakhir disentuh: 2026-12-01 ~18:0x WIB. Status: **siap dipakai, masih dry-run.**

## Yang sudah jalan & terverifikasi

- Login token (`sessionStorage['monev_access_token']`) → `GET /users/me` 200.
- Menu [1]–[7] + banner + `./monev` shim (dites `./monev --help`, exit 0).
- Sumber materi: `auto` / `git` / `github` / `file` / `manual` / `template`.
- **auto** = git lokal + GitHub API, dedupe, lalu LLM menyusun; jatuh ke composer lokal kalau LLM mati.
- GitHub: Events API cuma lihat branch default (itu sebabnya dulu selalu kosong) → ditambah sweep
  `commits?sha=<branch>` untuk semua branch remote, dedupe pakai SHA.
  `--github-test 2026-11-30` → 2 commit, `2026-11-26` → 2 commit. Hari kosong (12-01, 12-25) → pesan rapi, tanpa crash.
- `github.repos` keisi sendiri dari `git remote get-url origin` → `bdd-sks-digital/combo-agency-backend`.
- Token GitHub **tidak disimpan**: dipakai `gh auth token` (keyring) saat dibutuhkan.
- LLM: `deepseek-v4.1-flash`, `length: panjang`, `fallback_models: [beam-mod, claude-haiku-5-5]`,
  retry sekali untuk 408/409/425/429/5xx lalu pindah model. Uji 12-01: 3 bagian 112–117 kata.
- Pengisi kata (`_fill_distinct`) pakai kolam kalimat per bagian → tidak ada kalimat penutup
  yang sama muncul di dua bagian.
- Hari libur: `off_days` + Sabtu/Minggu → konfirmasi; `--force` untuk lewati.
- Config lama otomatis dimigrasi (deep-merge), backup di `~/.config/monev-autofill/config.json.bak-*`.

## Belum / tersisa

1. **Submit pertama masih dry-run.** `POST /attendances/with-daily-log` belum pernah ditembak.
   Rencana: menu [6] `--debug` → cek payload → matikan dry-run → submit 1x → cek di web.
2. Guard hari libur baru diuji lewat fungsi, belum lewat menu interaktif.
3. `PUT /daily-logs/{id}` (revisi dari mentor) belum pernah dipakai nyata.
4. Kalau server ternyata wajib `latitude`/`longitude`: mode `manual` sudah ada, tinggal isi.

## Catatan

- Jangan hapus `session.json` kalau malas login ulang.
- Arsip laporan: `~/Documents/monev-logs/{YYYY-MM}.md`.
- Repo pembanding (`xinnxz/monev-autofill`, TS/Node) cuma dibaca sebagai referensi ide di
  `~/.hermes/profiles/alip/cache/scratch/monev-ref/`; tidak ada kode yang di-vendor.
