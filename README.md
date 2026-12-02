# MONEV AUTOFILL

Isi laporan harian monev MagangHub (`monev.maganghub.kemnaker.go.id`) langsung dari terminal —
materi laporannya diambil dari commit git dan aktivitas GitHub kamu sendiri.

**Satu file Python. Nol dependency. Tanpa `pip install` apa pun.**

![Menu utama monev-autofill](assets/menu.png)

```
Python 3.10+  ·  stdlib only  ·  dry-run default  ·  MIT
```

---

## Kenapa ini ada

Peserta magang Kemnaker wajib mengisi laporan harian: kehadiran, `activity_log`,
`lesson_learned`, `obstacles`, masing-masing minimal 100 karakter, plus koordinat perangkat
tiap submit. Padahal kerjaan hariannya sudah punya jejak yang jauh lebih akurat di git:
commit, branch, PR, review.

Alih-alih buka SPA tiap sore lalu ngetik ulang apa yang sudah kamu kerjakan, tool ini membaca
jejak itu, merangkainya jadi tiga paragraf, dan mengirimkannya lewat API yang sama dengan
yang dipakai web-nya.

---

## Fitur unggulan

| Fitur | Kenapa penting |
|---|---|
| **6 sumber materi** — `auto` / git / GitHub / manual / file / template | hari commit, hari meeting, hari kosong, semuanya ada jalannya |
| **Sapuan semua branch remote** | Events API GitHub cuma lihat default branch — kerja di branch fitur yang belum di-merge biasanya hilang. Ini tidak. |
| **Lokasi tidak pernah dikarang** | WiFi/BSSID → IP, dan setiap submit mencetak sumber + akurasi. Gagal deteksi = gagal keras, bukan diam-diam pakai koordinat default. |
| **LLM opsional + composer offline deterministik** | mau kalimat lebih natural pakai LLM lokal; kalau LLM mati, laporan tetap jadi 100+ kata |
| **Dry-run default nyala + preview payload `--debug`** | lihat persis body JSON yang akan dikirim sebelum benar-benar kirim |
| **Guard hari libur + batas status absen** | Sabtu/Minggu & `off_days` ditanya dulu; status "tidak hadir tanpa keterangan" dibatasi karena 5 hari berturut = peserta dinonaktifkan sistem |
| **Token tidak pernah disimpan sembarangan** | password tidak pernah diminta; token di `session.json` mode 600; GitHub pakai `gh auth token` tanpa menulis PAT ke disk |
| **Arsip lokal** | setiap laporan yang dikirim ikut tercatat di `~/Documents/monev-logs/YYYY-MM.md` |

---

## Quickstart

```bash
git clone https://github.com/al1prahman/monev-autofill.git
cd monev-autofill
./monev
```

Tiga langkah pertama kali:

1. **[4] Login / ganti token** — tempel token dari dashboard (cara ambilnya di bawah).
2. **[5] Pengaturan** — cek `dry_run` masih `true`, atur lokasi kalau perlu.
3. **[1] Isi laporan hari ini** — pilih sumber materi, review draft, kirim.

Perintah mentahnya juga bisa: `python3 monevautofill.py` (atau `python3 monevautofill.py --help`).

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
[0] Keluar
```

Alur menu **[1]**:

```
status kehadiran  →  Hadir / Tidak hadir (dengan keterangan) / Tidak hadir (tanpa keterangan)
sumber materi     →  auto / git / GitHub / manual / file / template
review draft      →  lihat jumlah kata, bisa edit / rangkai ulang
kirim
```

Semua teks disetel ke **minimal 25 kata** (default). Yang benar-benar diminta situs adalah
**100 karakter** per kolom — bukan 100 kata. Kalau ada kolom yang tetap di bawah 100 karakter,
program menambah kalimat penutup otomatis sebelum kirim, jadi validasi server tidak pernah kena.
Angka 25 bisa diubah di menu `[5] Pengaturan → minimal kata` (mau lebih panjang, tinggal naikkan).

---

## 3. Sumber materi — pilih yang mana?

| Sumber | Kapan dipakai | Kualitas |
|---|---|---|
| **Otomatis** (disarankan) | git lokal + GitHub API digabung, dedupe | paling lengkap |
| **git log lokal** | hari kamu benar-benar commit | paling jujur, isinya nyata |
| **GitHub API** | repo nggak ada di laptop / kerja lewat PR & review | bagus, butuh `gh` login |
| **ketik manual** | kerjaan non-commit (meeting, baca doc, bantu QA) | bagus, tapi ngetik |
| **file** | kamu sudah nulis catatan harian di `.md` | bagus kalau rajin |
| **template** | hari kosong / lupa / buru-buru | aman, generik |

Mode `file` otomatis nyari `~/Documents/monev-logs/catatan/YYYY-MM-DD.md` dulu, baru jatuh
ke `catatan.md`. Boleh juga isi path folder — nama berkas ikut tanggal.

### Kalau git lokal kosong

Bot tidak langsung nyerah, turun satu tingkat:

1. commit 7 hari terakhir (yang layak, `aimem:`/`Merge pull request`/`Release` dibuang);
2. jejak berkas dari `git log --name-only`, diubah jadi kalimat modul
   (`melakukan penyesuaian pada bagian service (17 berkas)`);
3. baru kalau dua-duanya kosong → pindah ke prompt ketik manual.

Commit `feat(x)`/`fix(x)` juga diterjemahkan jadi kalimat: `fix(user): let the owner …`
→ *memperbaiki bagian user: let the owner …*.

### GitHub API — buat branch yang belum di-merge

**Events API GitHub cuma melihat default branch**, jadi commit di branch fitur hilang.
Karena itu bot menyapu semua branch remote:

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
dari Indonesia, dan repo uji punya **35 branch**. Sapuan branch dijalankan berurutan →
35 × ~500 ms ≈ **17 detik**, ditambah events 1,2 s + branches 0,5 s + search fallback
1,3 s = **~20,7 detik / 38 request**.

| Perbaikan | Efek |
|---|---|
| Request branch dijalankan paralel (8 worker, `ThreadPoolExecutor`) | 20,7 s → **~5 s**, urutan teks tetap deterministik |
| Tip branch lebih tua dari tanggal target → branch di-skip | repo lain/tanggal lama jauh lebih murah |
| Hasil per tanggal di-cache 15 menit (`~/.config/monev-autofill/gh-cache.json`) | run kedua/ketiga **0,18 s, 0 request** |

Cache itu penting buat alur draft → regen → kirim: tanpa cache, tiap regen membayar
38 request lagi. Matikan kalau mau selalu segar: `config.json → github.cache: false`,
atau hapus `~/.config/monev-autofill/gh-cache.json`.

Cek tanpa masuk menu:

```bash
python3 monevautofill.py --github-test            # hari ini (WIB)
python3 monevautofill.py --github-test 2026-11-30
```

```
info  : @<user> · 2 commit · events 1 halaman
akses : gh auth token · sapu 2 commit lintas branch
  1. memperbaiki bagian user: let the owner set the password at activation
  2. memperbaiki bagian user: expire, rotate and hash activation/reset tokens
```

Repo lokal dipantau dari folder di `config.json → git_roots` (default `~/Projects`,
`~/Work`, `~/code` — ubah sesuai tempat repo kamu, lalu menu **[5] → Scan ulang repo**).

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

**Auto.** Tanpa GPS dan tanpa Geoclue, urutannya: `api.beacondb.net` (lookup BSSID WiFi
sekitar via `nmcli`) → kalau hasilnya lebih kasar dari 5 km dibuang → jatuh ke IP
(`ip-api` → `ipwho.is` → `ipinfo.io`). Hasilnya selalu ditampilkan beserta sumber & akurasi:

```
lokasi auto   : -6.9217, 107.6071  ±10000m  (ip (ip-api), Bandung)
lokasi auto   : -6.917054, 107.610685  ±34m  (wifi (beacondb))
```

Cek cepat tanpa masuk menu:

```bash
python3 monevautofill.py --geo
```

**Manual / titik tetap — pakai link, bukan angka.** Pilih `manual`, lalu tempel link
Google Maps apa saja:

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
Endpoint apa pun yang OpenAI-compatible bisa dipakai — termasuk llama.cpp / Ollama /
router lokal di `127.0.0.1`.

```bash
python3 monevautofill.py --llm-test    # cek base_url, model, key, daftar model, 1x generate
```

Catatan yang bikin gagal (semua sudah di-handle di kode):

| Gejala | Sebab | Solusi |
|---|---|---|
| `HTTP 403 error code: 1010` | Cloudflare di depan gateway nolak User-Agent `Python-urllib` | bot sudah kirim UA sendiri |
| `HTTP 401 authentication_failed` | key masih placeholder `sk-local` | isi api key di [5] → Toggle LLM |
| `model not found` | nama model pakai spasi (`DeepSeek 4.1 Flash 1m`) | pakai ID asli, mis. `deepseek-v4.1-flash` |

Key tidak wajib disimpan di config: isi `llm.api_key_env` (mis. `MY_LLM_KEY`),
bot baca dari environment atau `~/.hermes/.env`. Kalau dua-duanya kosong → balik ke `api_key`.

Kalau LLM gagal, bot **tidak** batal — dia nyebut alasannya (`LLM gagal (HTTP 401 …) → pakai
composer lokal.`) lalu lanjut offline.

### Yang bikin LLM-nya tahan banting

| Key di `config.json → llm` | Fungsi |
|---|---|
| `fallback_models` | daftar model cadangan; dicoba urut kalau model utama error |
| `min_chars` | tiap bagian minimal sekian karakter; kalau kurang, bot minta model nulis ulang sekali |
| `length` | `pendek` (110–160 char), `sedang` (180–280), `panjang` (300–450) |
| `context_file` | berkas konteks proyek (istilah, nama modul); default `<repo>/konteks.md` lalu `konteks.md` di folder bot |

Retry: HTTP `408/409/425/429/5xx` dicoba ulang sekali setelah jeda 3 detik; error lain
langsung lompat ke model berikutnya. Model yang akhirnya dipakai dicetak
(`disusun oleh deepseek-v4.1-flash`), dan label sumber draft berakhir `· llm` atau `· lokal`.

Draft disusun deterministik per tanggal (seed = tanggal), jadi `Rangkai ulang` tidak
mengacak isi seenaknya.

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

Bandingin `GET /system/time` (UTC) dengan jam lokal, hitung selisihnya. `tanggal` yang
dikirim ke API pakai **tanggal lokal** (WIB), jadi kalau laptop kamu zona waktunya bukan
WIB, ubah dulu sebelum submit.

---

## 7. Keamanan & dry-run

- `dry_run: true` **default**. Semua langkah jalan sampai nampilin payload, tapi
  **tidak ada yang dikirim** ke server.
- Lihat isi request tanpa mengirim apa pun:

  ```bash
  python3 monevautofill.py --debug
  ```

  ```
    · POST /attendances/with-daily-log
       {
         "date": "2026-12-02",
         "status": "PRESENT",
         "activity_log": "…",
         "lesson_learned": "…",
         "obstacles": "…",
         "latitude": -6.917054,
         "longitude": 107.610685
       }
    ! DRY-RUN aktif — tidak ada data yang dikirim.
  ```

  Kalau laporan tanggal itu **sudah ada** (misal mentor minta revisi), bot tidak bikin
  duplikat: dia memilih `PUT /daily-logs/{id}` alih-alih `POST`.

- Sudah cocok? Matikan di menu **[5] Pengaturan → [1] Toggle dry-run**, lalu kirim ulang.
- Bot menolak jalan kalau `participant_id` belum ada (diambil otomatis dari `/users/me`).
- Status **Tidak hadir tanpa keterangan** tetap disediakan, tapi ingat: 5 hari
  berturut-turut tanpa keterangan = peserta dinonaktifkan otomatis oleh sistem.
- Tidak ada telemetri, tidak ada server perantara. Yang keluar dari laptop kamu cuma:
  request ke API monev, panggilan `api.github.com`, lookup lokasi, dan (kalau LLM nyala)
  teks laporan yang sudah di-`redact()` ke endpoint LLM pilihanmu.

---

## 8. Yang sudah diverifikasi vs belum

Sudah diuji nyata:

- `GET /api/v1/system/time` — 401 tanpa token, 200 dengan token; `--clock` → selisih 0.0 detik
- `GET /api/v1/users/me` — validasi token saat login
- `GET /api/v1/attendances`, `GET /api/v1/daily-logs` — cek status & riwayat
- `POST /api/v1/attendances/with-daily-log` — **benar-benar dikirim dan diterima**:
  `HTTP 201`, lalu terbaca balik sebagai `PRESENT` / `approval_status: SUBMITTED`
  dengan `latitude`/`longitude` tersimpan apa adanya (jadi koordinat tidak ditolak server)
- pemilihan endpoint saat `--debug`: hari kosong → `POST /attendances/with-daily-log`,
  tanggal yang laporannya sudah ada → `PUT /daily-logs/{id}` (tidak bikin duplikat)
- composer offline (target 25 kata): 15–37 kata / 107–286 karakter di beberapa tanggal berbeda,
  deterministik per tanggal, tanpa kalimat pengisi yang sama di dua bagian
- jalur error: token palsu → `HTTP 401` + pesan jelas, tidak crash
- `--llm-test` → 36 model kebaca, `deepseek-v4.1-flash` balas 3 field valid (≥100 karakter)
- `--github-test 2026-11-30` → 2 commit (dari sapuan branch remote), `2026-11-26` → 2 commit;
  hari tanpa commit → pesan "tidak ada aktivitas", tanpa crash
- sumber **auto**: git 2 + github 2 → dedupe jadi 2, LLM menyusun, 3 bagian ≈25 kata
  (185–194 karakter di uji dry-run terakhir)
- latensi GitHub diukur per request: 37–38 request, rata-rata ~500 ms, total **20,7 s**
  sebelum perbaikan → **4,1–5,4 s** setelah paralel; tanggal yang sama run berikutnya
  **0,18 s / 0 request** lewat cache 15 menit

Belum diuji / batasan yang jujur:

- `PUT /daily-logs/{id}` (revisi laporan lama) belum pernah ditembak beneran
- guard hari libur di alur interaktif baru diuji lewat `_is_off_day()` langsung
- tool ini tidak mengakali apa pun di sisi server: dia pakai API resmi dengan token kamu
  sendiri, dan isi laporan tetap tanggung jawab kamu
- kalau situs monev mengubah bentuk API-nya, `api_base` + pemetaan field di `do_submit()`
  yang perlu disesuaikan

---

## 9. Konfigurasi

`~/.config/monev-autofill/config.json` — bisa diedit langsung atau lewat menu **[5]**.

| Key | Default | Arti |
|---|---|---|
| `dry_run` | `true` | `false` = benar-benar kirim ke server |
| `min_words` | `25` | target minimal kata per bagian (batas server sendiri 100 karakter) |
| `api_base` | `https://monev-api.maganghub.kemnaker.go.id/api/v1` | endpoint API |
| `git_roots` | `~/Projects`, `~/Work`, `~/code` | folder yang discan cari repo git |
| `repos` | `[]` | daftar repo lokal yang dipakai (auto-isi) |
| `github.user` / `github.repos` | `""` / `[]` | akun & repo GitHub yang dipantau |
| `github.cache` | `true` | cache hasil scan GitHub 15 menit |
| `location.mode` | `auto` | `auto` / `manual` / `off` |
| `off_days` | `[]` | daftar tanggal libur, `["2026-12-25"]` |
| `llm.enabled` | `false` | nyalakan LLM |
| `templates` | 12 aktivitas dev | bahan mode `template` |

---

## 10. File & lokasi data

```
monevautofill.py                        script utama (single file, ±2.2k baris)
monev                                   launcher (`./monev`)
assets/menu.png                         screenshot
~/.config/monev-autofill/config.json    pengaturan
~/.config/monev-autofill/session.json   token (chmod 600)
~/.config/monev-autofill/gh-cache.json  cache scan GitHub (15 menit)
~/Documents/monev-logs/YYYY-MM.md       arsip laporan yang sudah dikirim
```

---

## 11. Flag CLI

```bash
./monev                     # menu interaktif
./monev --help              # daftar flag
./monev --debug             # cetak payload walau dry-run nyala
./monev --geo               # tes deteksi lokasi
./monev --clock             # bandingkan jam server vs lokal
./monev --llm-test          # tes endpoint LLM
./monev --github-test [tgl] # tes scan aktivitas GitHub
./monev --force             # lewati guard hari libur
./monev --font slant        # ganti banner: ansi_shadow | slant | big | <pyfiglet>
```

Font lain (butuh `pyfiglet`: `pipx run pyfiglet`) bisa dipakai lewat `--font <nama>`,
misal `--font doom`.

---

## Lisensi

MIT — lihat [LICENSE](LICENSE). Pakai, ubah, sebarkan bebas.

Dibuat karena males ngetik ulang commit sendiri jadi laporan.
