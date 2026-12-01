# MONEV AUTOFILL

Isi laporan harian MagangHub (`monev.maganghub.kemnaker.go.id`) dari terminal.
Zero dependency — cukup Python 3.10+, tanpa `pip install` apa pun.

```bash
cd ~/ALIP/monev-autofill
./monev               # atau: python3 monevautofill.py
```

---

## 1. Login sekali saja

Token monev disimpan di **sessionStorage**, bukan localStorage — makanya
`localStorage.getItem(...)` hasilnya `null`.

1. Buka `https://monev.maganghub.kemnaker.go.id/dashboard`, pastikan sudah masuk.
   **Jangan tutup tab-nya** — sessionStorage hilang begitu tab ditutup.
2. `F12` → tab **Console** → tempel:

```js
copy(sessionStorage.getItem('monev_access_token'))
```

3. Kalau tetap `null`, pakai cara Network (anti-gagal):
   `F12` → **Network** → filter `monev-api` → klik salah satu request →
   **Headers** → **Request Headers** → `Authorization` → copy nilai setelah `Bearer `.

4. Jalankan `./monev` → menu **[4] Login / ganti token** → tempel.

Tempelan boleh mentah, boleh lengkap `Bearer eyJ...`, boleh JSON — dipotong otomatis.

Password **tidak pernah** diminta dan tidak disimpan. Yang disimpan cuma token,
di `~/.config/monev-autofill/session.json` (chmod 600).

Token bisa kedaluwarsa → muncul `HTTP 401` → ulangi langkah di atas.

---

## 2. Pemakaian harian

```
[1] Isi laporan hari ini     ← ini yang dipakai tiap hari
[2] Cek status hari ini
[3] Riwayat 7 hari
[4] Login / ganti token
[5] Pengaturan
[6] Debug API
[7] Bantuan
```

Alur menu [1]:

```
status kehadiran  →  Hadir / Tidak hadir (dengan keterangan) / Tidak hadir (tanpa keterangan)
sumber materi     →  git log / ketik manual / file / template
review draft      →  lihat jumlah kata, bisa edit / rangkai ulang
kirim
```

Semua teks dipaksa **minimal 105 kata** (syarat situs 100 karakter; kita pakai kata
biar aman di mata mentor).

---

## 3. Sumber materi — pilih yang mana?

| Sumber | Kapan dipakai | Kualitas |
|---|---|---|
| **Otomatis** (default baru) | git lokal + GitHub API digabung, dedupe | paling lengkap |
| **git log lokal** | hari kamu benar-benar commit | paling jujur, isinya nyata |
| **GitHub API** | repo nggak ada di laptop / kerja lewat PR & review | bagus, butuh `gh` login |
| **ketik manual** | kerjaan non-commit (meeting, baca doc, bantu QA) | bagus, tapi ngetik |
| **file** | kamu sudah nulis catatan harian di `.md` | bagus kalau rajin |
| **template** | hari kosong / lupa / buru-buru | aman, generik |

`file` sekarang otomatis nyari `~/Documents/monev-logs/catatan/YYYY-MM-DD.md` dulu,
baru jatuh ke `catatan.md`. Boleh juga isi path folder — nama berkas ikut tanggal.

### Kalau git lokal kosong

Bot tidak langsung nyerah, turun satu tingkat:

1. commit 7 hari terakhir (yang layak, `aimem:`/`Merge pull request`/`Release` dibuang);
2. jejak berkas dari `git log --name-only`, diubah jadi kalimat modul
   (`melakukan penyesuaian pada bagian service (17 berkas)`);
3. baru kalau dua-duanya kosong → pindah ke prompt ketik manual.

Commit `feat(x)`/`fix(x)` juga diterjemahkan jadi kalimat: `fix(user): let the owner …`
→ *memperbaiki bagian user: let the owner …*.

### GitHub API — buat branch yang belum di-merge

Ini yang bikin bot versi ini beda: **Events API GitHub cuma melihat default branch**,
jadi commit di branch fitur hilang. Karena itu bot menyapu semua branch remote:

```
GET /repos/{owner}/{repo}/branches                     → daftar branch
GET /repos/{owner}/{repo}/commits?sha={branch}
        &author={user}&since={tgl}T00:00:00+07:00&until={tgl}T23:59:59+07:00
```

Hasilnya di-dedupe per SHA, plus dari Events API ikut kehitung **PR dibuka/di-merge,
review PR, diskusi di PR, dan pembuatan branch**. Kalau Events kosong (feed telat),
fallback ke Search API (`type:pr author:… updated:>=…`).

Repo yang dipantau: `config.json → github.repos` (`owner/name`). Kalau kosong, bot
ambil otomatis dari `git remote get-url origin` repo lokal lalu simpan sendiri.

Token **tidak pernah disimpan**: `config.github.token` → env `GITHUB_TOKEN`/`GH_TOKEN`
→ `~/.hermes/.env` → `gh auth token` (pakai login keyring `gh` yang sudah ada).

#### Kenapa dulu 20 detik (sudah diperbaiki)

Diukur langsung, bukan dikira-kira: **1 request ≈ 470–590 ms** ke `api.github.com`
dari sini, dan repo `combo-agency-backend` punya **35 branch**. Sapuan branch
dijalankan berurutan → 35 × ~500 ms ≈ **17 detik**, ditambah events 1,2 s +
branches 0,5 s + search fallback 1,3 s = **~20,7 detik / 38 request**.

Tiga perbaikan:

| Perbaikan | Efek |
|---|---|
| Request branch dijalankan paralel (8 worker, `ThreadPoolExecutor`) | 20,7 s → **~5 s**, urutan teks tetap deterministik |
| Tip branch lebih tua dari tanggal target → branch di-skip | repo lain/tanggal lama jauh lebih murah |
| Hasil per tanggal di-cache 15 menit (`~/.config/monev-autofill/gh-cache.json`) | run kedua/ketiga **0,18 s, 0 request** |

Cache itu penting buat alur kerja draft → regen → kirim: tanpa cache, tiap regen
membayar 38 request lagi. Matikan kalau mau selalu segar: `config.json →
github.cache: false`. Hapus manual juga boleh: `rm ~/.config/monev-autofill/gh-cache.json`.

Sisa waktu yang masih wajar: hari yang ada commitnya tetap ~5 s karena 35 branch
memang harus dikonfirmasi kosong satu-satu. Kalau mau lebih cepat, turunkan
`max_requests` di `_gh_branch_commits()` — tapi branch di luar batas itu nggak diperiksa.

Cek tanpa masuk menu:

```bash
python3 monevautofill.py --github-test            # hari ini (WIB)
python3 monevautofill.py --github-test 2026-11-30
```

```
info  : @al1prahman · 2 commit · events 1 halaman
akses : gh auth token · sapu 2 commit lintas branch
  1. memperbaiki bagian user: let the owner set the password at activation
  2. memperbaiki bagian user: expire, rotate and hash activation/reset tokens
```

Repo lokal dipantau otomatis dari `~/ALIP` dan `~/Work` (bisa diubah di `config.json`
→ `git_roots`, lalu menu **[5] → Scan ulang repo**).

### Hari libur

`config.json → off_days` (`["2026-12-25", …]`) plus deteksi Sabtu/Minggu. Kalau tanggal
yang kamu isi bukan hari kerja, bot tanya dulu; lewati dengan `--force`:

```bash
python3 monevautofill.py --force
```

Isi laporan juga diarsipkan ke `~/Documents/monev-logs/YYYY-MM.md`.

---

## 4. Lokasi (latitude/longitude)

Situs minta koordinat perangkat saat submit. Ada 3 mode, atur di
`menu [5] Pengaturan → Lokasi`:

| Mode | Perilaku | Akurasi |
|---|---|---|
| `auto` (default) | deteksi tiap kali submit: WiFi/BSSID → IP | WiFi puluhan meter, IP ~10 km |
| `manual` | titik tetap yang kamu simpan sekali | presisi (dari Google Maps) |
| `off` | `latitude`/`longitude` tidak dikirim | — |

**Auto.** Laptop ini tidak punya GPS dan Geoclue tidak terpasang, jadi urutannya:
`api.beacondb.net` (lookup BSSID WiFi sekitar via `nmcli`) → kalau hasilnya
lebih kasar dari 5 km dibuang → jatuh ke IP (`ip-api` → `ipwho.is` → `ipinfo.io`).
Hasilnya selalu ditampilkan beserta sumber & akurasi:

```
lokasi auto   : -6.9217, 107.6071  ±10000m  (ip (ip-api), Bandung)
```

Cek cepat tanpa masuk menu:

```bash
python3 monevautofill.py --geo
```

**Manual / titik tetap — pakai link, bukan angka.** Pilih `manual`, lalu tempel
link Google Maps apa saja (klik kanan lokasi → copy koordinat, atau copy URL-nya):

```
-6.9147, 107.6098
https://www.google.com/maps/@-6.9147440,107.6098100,17z
https://maps.google.com/?q=-6.2297,106.8166
…/place/BDD/@-6.9,107.6,17z/data=!3d-6.914744!4d107.609810   ← !3d!4d diprioritaskan
```

Kalau `mode: off`, field `latitude`/`longitude` tidak dikirim sama sekali.

---

## 5. LLM (opsional) — nyusun kalimat lebih natural

Default **OFF**; tanpa LLM bot tetap jalan pakai composer offline yang deterministik.
Kalau mau LLM: menu **[5] Pengaturan → Toggle LLM** (tanya base url → model → api key).

```bash
python3 monevautofill.py --llm-test    # cek base_url, model, key, daftar model, 1x generate
```

Catatan yang bikin gagal (semua sudah di-handle di kode):

| Gejala | Sebab | Solusi |
|---|---|---|
| `HTTP 403 error code: 1010` | Cloudflare di depan gateway nolak User-Agent `Python-urllib` | bot sudah kirim UA sendiri |
| `HTTP 401 authentication_failed` | key masih placeholder `sk-local` | isi api key di [5] → Toggle LLM |
| `model not found` | nama model pakai spasi (`DeepSeek 4.1 Flash 1m`) | pakai ID asli, mis. `deepseek-v4.1-flash` |

Key tidak wajib disimpan di config: isi `llm.api_key_env` (mis. `HERMES_CUSTOM_BARUNA_DEV_API_KEY`),
bot baca dari environment atau `~/.hermes/.env`. Kalau dua-duanya kosong → balik ke `api_key`.

Kalau LLM gagal, bot **tidak** batal — dia nyebut alasannya (`LLM gagal (HTTP 401 …) → pakai
composer lokal.`) lalu lanjut offline.

### Yang bikin LLM-nya tahan banting

| Key di `config.json → llm` | Fungsi |
|---|---|
| `fallback_models` | daftar model cadangan; dicoba urut kalau model utama error |
| `min_chars` | tiap bagian minimal sekian karakter; kalau kurang, bot minta model nulis ulang sekali |
| `length` | `pendek` (110–160 char), `sedang` (180–280), `panjang` (300–450) |
| `context_file` | berkas konteks proyek (istilah, nama modul); default dicari di `<repo>/konteks.md` lalu `konteks.md` di folder bot |

Retry: HTTP `408/409/425/429/5xx` dicoba ulang sekali setelah jeda 3 detik; error lain
langsung lompat ke model berikutnya. Model yang akhirnya dipakai dicetak
(`disusun oleh deepseek-v4.1-flash`), dan label sumber draft berakhir `· llm` atau `· lokal`.

Sebelum teks dikirim keluar, `redact()` membuang token/API key/email/hex panjang — jadi
catatan commit yang kebetulan memuat rahasia tidak ikut terkirim ke provider.

Contoh `konteks.md` (taruh di root repo):

```markdown
# Konteks
Proyek: combo-agency-backend (FastAPI + PostgreSQL + Redis).
Modul: app/api, app/services, app/repository, app/models, alembic.
Istilah tim: "brief" = order konten, "combo" = paket layanan, "GMV" = omzet kotor.
Gaya laporan: orang pertama, tanpa istilah bahasa Inggris berlebihan.
```

---

## 6. Jam & tanggal

```bash
python3 monevautofill.py --clock
```
Bandingin `GET /system/time` (UTC) dengan jam lokal, hitung selisihnya. `tanggal` yang dikirim
ke API pakai **tanggal lokal** (WIB), jadi kalau laptop kamu zona waktunya bukan WIB, ubah dulu
sebelum submit.

---

## 7. Keamanan & dry-run

- `dry_run: true` **default**. Artinya semua langkah jalan sampai nampilin payload,
  tapi **tidak ada yang dikirim** ke server.
- Setelah kamu yakin, matikan di menu **[5] Pengaturan → [1] Toggle dry-run**.
- Bot menolak jalan kalau `participant_id` belum ada (ambil otomatis dari `/users/me`).
- Status **Tidak hadir tanpa keterangan** tetap disediakan, tapi ingat: 5 hari
  berturut-turut tanpa keterangan = peserta dinonaktifkan otomatis oleh sistem.

---

## 8. Yang sudah diverifikasi vs belum

Sudah diuji nyata:

- `GET /api/v1/system/time` — 401 tanpa token, 200 dengan token
- `GET /api/v1/users/me` — validasi token saat login
- `GET /api/v1/attendances`, `GET /api/v1/daily-logs` — cek status & riwayat
- composer offline: 118 / 122 / 114 kata di 5 tanggal berbeda, deterministik per tanggal,
  tanpa kalimat berulang
- jalur error: token palsu → `HTTP 401` + pesan jelas, tidak crash
- `--clock` → selisih server vs lokal 0.0 detik
- `--llm-test` → baruna.dev/v1: 36 model kebaca, `deepseek-v4.1-flash` balas 3 field ≥100 kata
- `--github-test 2026-11-30` → 2 commit (dari sweep 7 branch remote), `2026-11-26` → 2 commit;
  hari tanpa commit (2026-12-01, 2026-12-25) → pesan "tidak ada aktivitas", tanpa crash
- sumber **auto**: git 2 + github 2 → dedupe jadi 2, LLM menyusun, 3 bagian 112–117 kata,
  tanpa kalimat pengisi yang sama di dua bagian
- `gh auth token` dipakai tanpa menyimpan token ke disk; `github.repos` keisi otomatis
  `bdd-sks-digital/combo-agency-backend` dari remote git lokal
- latensi GitHub diukur per request (bukan ditebak): 37–38 request, rata-rata 531–587 ms,
  total **20,7 s** sebelum perbaikan → **4,1–5,4 s** setelah request branch diparalelkan;
  run berikutnya untuk tanggal sama **0,18 s / 0 request** lewat cache 15 menit
- jumlah branch remote terbaca **35**, bukan 7 seperti dugaan awal (repo aktif sekali)
- `--debug` sekarang mencetak body payload walau dry-run masih nyala (sebelumnya flag itu
  cuma berefek pada request yang benar-benar dikirim)

Belum diuji (butuh token asli kamu):

- `POST /attendances/with-daily-log` — bentuk payload dari source code SPA, belum
  pernah ditembak beneran
- `PUT /daily-logs/{id}` — dipakai kalau laporan sudah ada dan mentor minta revisi
- apakah server menolak kalau `latitude`/`longitude` kosong
- guard hari libur di alur interaktif (baru diuji lewat `_is_off_day()` langsung)

→ Karena itu **dry-run default nyala**. Submit pertama: nyalakan `--debug` di menu [6],
cek payload, baru matikan dry-run.

---

## 9. File

```
monevautofill.py                  script utama (single file)
monev                             launcher
~/.config/monev-autofill/config.json    pengaturan
~/.config/monev-autofill/session.json   token (chmod 600)
~/Documents/monev-logs/2026-12.md       arsip laporan
```

## 10. Banner

```bash
./monev                      # ansi_shadow (default)
./monev --font slant
./monev --font big
MONEV_FONT=slant ./monev
```

Font lain (butuh `pyfiglet`: `pipx run pyfiglet` atau venv sendiri) bisa dipakai
lewat `--font <nama>`, misal `--font doom`.
