#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MONEV AUTOFILL — isi laporan harian MagangHub (monev.maganghub.kemnaker.go.id)
dari terminal. Zero dependency, Python 3.10+.

    python monevautofill.py

API   : https://monev-api.maganghub.kemnaker.go.id/api/v1
Payload: {activity_log, lesson_learned, obstacles, status, leave_reason, latitude, longitude}

Cek cepat dari CLI:
    --clock        bandingin jam server vs jam lokal kamu
    --llm-test     tes base_url / model / api key LLM (daftar model + 1x generate)
    --geo          deteksi lokasi (wifi → IP)
    --github-test  [YYYY-MM-DD] lihat aktivitas GitHub yang bakal dipakai laporan
    --force        abaikan penanda hari libur (off_days / Sabtu-Minggu)
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# ─────────────────────────── konstanta ───────────────────────────
APP = "monev-autofill"
VERSION = "0.1.0"
API_BASE = "https://monev-api.maganghub.kemnaker.go.id/api/v1"
SITE = "https://monev.maganghub.kemnaker.go.id"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CFG_DIR = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / APP
CFG_FILE = CFG_DIR / "config.json"
SESS_FILE = CFG_DIR / "session.json"
LOG_DIR = pathlib.Path.home() / "Documents" / "monev-logs"

# Situs cuma mewajibkan 100 KARAKTER per kolom (~18 kata); angka 100 itu karakter,
# bukan kata. 25 kata = buffer aman di atas batas karakter tanpa bikin laporan kepanjangan.
MIN_WORDS = 25
MIN_CHARS = 100          # validasi asli frontend

WIB = dt.timezone(dt.timedelta(hours=7))
GH_API = "https://api.github.com"

STATUS_MAP = {"PRESENT": "Hadir", "ON_LEAVE": "Tidak hadir (dengan keterangan)",
              "ABSENT": "Tidak hadir (tanpa keterangan)", "DAYOFF": "Hari libur"}

# ─────────────────────────── warna ───────────────────────────
_TTY = sys.stdout.isatty()


def _c(code: str) -> str:
    return code if _TTY else ""


DIM, BOLD, RESET = _c("\033[2m"), _c("\033[1m"), _c("\033[0m")
CYAN, GREEN, YELLOW, RED, MAGENTA = _c("\033[36m"), _c("\033[32m"), _c("\033[33m"), _c("\033[31m"), _c("\033[35m")


def ok(msg):    print(f"  {GREEN}✔{RESET} {msg}")
def warn(msg):  print(f"  {YELLOW}!{RESET} {msg}")
def err(msg):   print(f"  {RED}✘{RESET} {msg}")
def info(msg):  print(f"  {CYAN}·{RESET} {msg}")
def rule(ch="─", n=64): print(f"{DIM}{ch * n}{RESET}")


# ─────────────────────────── banner ───────────────────────────
BANNERS = {
    "ansi_shadow": r"""
███╗   ███╗ ██████╗ ███╗   ██╗███████╗██╗   ██╗
████╗ ████║██╔═══██╗████╗  ██║██╔════╝██║   ██║
██╔████╔██║██║   ██║██╔██╗ ██║█████╗  ██║   ██║
██║╚██╔╝██║██║   ██║██║╚██╗██║██╔══╝  ╚██╗ ██╔╝
██║ ╚═╝ ██║╚██████╔╝██║ ╚████║███████╗ ╚████╔╝
╚═╝     ╚═╝ ╚═════╝ ╚═╝  ╚═══╝╚══════╝  ╚═══╝
""",
    "slant": r"""
    __  _______  _   _________    __
   /  |/  / __ \/ | / / ____/ |  / /
  / /|_/ / / / /  |/ / __/  | | / /
 / /  / / /_/ / /|  / /___  | |/ /
/_/  /_/\____/_/ |_/_____/  |___/
""",
    "big": r"""
 __  __  ____  _   _ ________      __
|  \/  |/ __ \| \ | |  ____\ \    / /
| \  / | |  | |  \| | |__   \ \  / /
| |\/| | |  | | . ` |  __|   \ \/ /
| |  | | |__| | |\  | |____   \  /
|_|  |_|\____/|_| \_|______|   \/
""",
}
FONT = os.environ.get("MONEV_FONT", "ansi_shadow")


def banner():
    art = BANNERS.get(FONT)
    if art is None:                                 # font lain → butuh pyfiglet
        try:
            import pyfiglet
            art = "\n" + pyfiglet.figlet_format("MONEV", font=FONT).rstrip("\n") + "\n"
        except Exception:                                          # noqa: BLE001
            art = BANNERS["ansi_shadow"]
    print(f"{MAGENTA}{art}{RESET}")
    print(f"{DIM}   auto-fill laporan harian maganghub  ·  v{VERSION}{RESET}")
    print(f"{DIM}   {SITE}{RESET}")
    print()


def header(title: str):
    print()
    rule("═")
    print(f" {BOLD}{title}{RESET}")
    rule("═")


# ─────────────────────────── util ───────────────────────────
def today_str() -> str:
    return dt.date.today().isoformat()


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def ensure_dirs():
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path: pathlib.Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: pathlib.Path, data, secret=False):
    ensure_dirs()
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if secret:
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass


DEFAULT_CFG = {
    "api_base": API_BASE,
    "dry_run": True,                 # False setelah submit pertama terbukti sukses
    "verified": False,
    "min_words": MIN_WORDS,
    "participant_id": None,
    "location": {"mode": "auto", "latitude": None, "longitude": None},
    "git_roots": [
        str(pathlib.Path.home() / "Projects"),
        str(pathlib.Path.home() / "Work"),
        str(pathlib.Path.home() / "code"),
    ],
    "repos": [],
    "github": {"user": "", "token_env": "GITHUB_TOKEN", "repos": []},
    "off_days": [],                  # tanggal libur, mis. ["2026-12-25"]
    "llm": {"enabled": False, "base_url": "http://127.0.0.1:8686/v1", "model": "deepseek-v3.2",
            "api_key": "sk-local", "fallback_models": [], "context_file": "",
            "min_chars": MIN_CHARS, "length": "sedang"},
    "templates": [
        "mengerjakan modul reporting pada backend",
        "melakukan code review perubahan rekan tim",
        "menulis dan memperbaiki unit test",
        "melakukan debugging pada endpoint API",
        "berdiskusi dengan mentor mengenai rancangan fitur",
        "membaca dokumentasi teknis dan referensi internal",
        "melakukan refactor kode agar lebih mudah dipelihara",
        "menguji alur fitur secara manual sebelum rilis",
        "memperbarui dokumentasi teknis proyek",
        "mengikuti rapat koordinasi tim pengembang",
        "menyusun query basis data untuk kebutuhan laporan",
        "mengintegrasikan layanan internal dengan API pihak ketiga",
    ],
}


def load_cfg() -> dict:
    """Gabung config tersimpan dengan default — dict di-merge, bukan ditimpa mentah."""
    cfg = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in DEFAULT_CFG.items()}
    stored = load_json(CFG_FILE, {})
    if isinstance(stored, dict):
        for k, v in stored.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


def save_cfg(cfg: dict):
    save_json(CFG_FILE, cfg)


def load_session() -> dict:
    s = load_json(SESS_FILE, {})
    return s if isinstance(s, dict) else {}


def save_session(sess: dict):
    save_json(SESS_FILE, sess, secret=True)


def mask(t: str) -> str:
    if not t:
        return "(kosong)"
    return t[:12] + "…" + t[-6:] if len(t) > 24 else t[:6] + "…"


def ask(prompt: str, default: str = "") -> str:
    try:
        suffix = f" {DIM}[{default}]{RESET}" if default else ""
        raw = input(f"  {CYAN}›{RESET} {prompt}{suffix}: ").strip()
        return raw or default
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)
    except OSError:
        return default


def ask_multiline(prompt: str) -> str:
    print(f"  {CYAN}›{RESET} {prompt}")
    print(f"    {DIM}(ketik beberapa baris, akhiri dengan satu baris kosong){RESET}")
    lines = []
    while True:
        try:
            line = input(f"    {DIM}|{RESET} ")
        except (EOFError, KeyboardInterrupt, OSError):
            break
        if not line.strip():
            break
        lines.append(line.rstrip())
    return "\n".join(lines)


def pick(options: list[tuple[str, str]], title: str = "") -> str | None:
    if title:
        print()
        print(f"  {BOLD}{title}{RESET}")
    for i, (key, label) in enumerate(options, 1):
        print(f"   {DIM}[{i}]{RESET} {label}")
    raw = ask("pilih", "1")
    try:
        idx = int(raw) - 1
        if 0 <= idx < len(options):
            return options[idx][0]
    except ValueError:
        pass
    return options[0][0] if options else None


def confirm(prompt: str, default: bool = True) -> bool:
    d = "y" if default else "n"
    raw = ask(f"{prompt} (y/n)", d).lower()
    return raw.startswith("y")


# ─────────────────────────── HTTP ───────────────────────────
_last_debug = {}


def _try_refresh() -> str | None:
    """Coba POST /auth/refresh pakai cookie yang disimpan. Balikin token baru / None."""
    sess = load_session()
    cookie = sess.get("cookie")
    if not cookie:
        return None
    base = load_cfg().get("api_base", API_BASE).rstrip("/")
    req = urllib.request.Request(base + "/auth/refresh", data=b"", method="POST")
    req.add_header("Accept", "application/json, text/plain, */*")
    req.add_header("User-Agent", UA)
    req.add_header("Origin", SITE)
    req.add_header("Referer", SITE + "/")
    req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8", "replace") or "{}")
    except Exception:                                              # noqa: BLE001
        return None
    tok = data.get("access_token") or (data.get("data") or {}).get("access_token")
    if tok:
        sess["token"] = tok
        sess["saved_at"] = dt.datetime.now().isoformat(timespec="seconds")
        save_session(sess)
        return tok
    return None


def http(method: str, path: str, body=None, params=None, token=None, timeout=30, _retry=True):
    base = load_cfg().get("api_base", API_BASE).rstrip("/")
    url = base + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json, text/plain, */*")
    req.add_header("User-Agent", UA)
    req.add_header("Origin", SITE)
    req.add_header("Referer", SITE + "/")
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    _ck = (load_session() or {}).get("cookie")
    if _ck:
        req.add_header("Cookie", _ck)

    _last_debug.clear()
    _last_debug.update({"method": method, "url": url, "body": body})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw) if raw.strip() else None
            except json.JSONDecodeError:
                parsed = raw
            st = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            parsed = raw
        st = e.code
    except Exception as e:                                         # noqa: BLE001
        st, parsed = 0, {"error": str(e)}

    # 401 + ada cookie tersimpan → coba refresh sekali, lalu ulangi request
    if st == 401 and _retry and token:
        fresh = _try_refresh()
        if fresh:
            info("token kedaluwarsa → berhasil di-refresh otomatis via cookie")
            return http(method, path, body=body, params=params, token=fresh,
                        timeout=timeout, _retry=False)

    _last_debug.update({"status": st, "response": parsed})
    return st, parsed


def requirement_token() -> str:
    """Token Bearer kalau ada. Kalau cuma cookie, balikin '' (header Cookie otomatis)."""
    sess = load_session()
    token = sess.get("token") or ""
    if token:
        return token
    if sess.get("cookie"):
        return ""
    err("Belum login. Pilih menu [4] Login / ganti token.")
    raise SystemExit(1)


# ─────────────────────────── API wrapper ───────────────────────────
def api_me(token) -> tuple[int, dict | None]:
    return http("GET", "/users/me", token=token)


def api_server_time(token):
    return http("GET", "/system/time", token=token)


def api_attendances(token, start, end):
    return http("GET", "/attendances", params={"start_date": start, "end_date": end}, token=token)


def api_daily_logs(token, date):
    return http("GET", "/daily-logs", params={"date": date}, token=token)


def api_post_attendance(token, payload):
    return http("POST", "/attendances", body=payload, token=token)


def api_post_with_log(token, payload):
    return http("POST", "/attendances/with-daily-log", body=payload, token=token)


def api_put_log(token, log_id, payload):
    return http("PUT", f"/daily-logs/{log_id}", body=payload, token=token)


def pick_list(resp):
    """API kadang balikin list langsung, kadang {data: [...]} / {data: {data:[...]}}."""
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict):
        d = resp.get("data", resp)
        if isinstance(d, list):
            return d
        if isinstance(d, dict):
            for key in ("data", "items", "results", "records"):
                if isinstance(d.get(key), list):
                    return d[key]
            return [d] if d.get("id") else []
    return []


def find_for_date(items, date):
    for it in items:
        if not isinstance(it, dict):
            continue
        d = str(it.get("date") or it.get("attendance_date") or "")[:10]
        if d == date:
            return it
    return None


# ─────────────────────────── login ───────────────────────────
HOWTO_TOKEN = f"""
  {BOLD}Cara ambil sesi (token ada di sessionStorage, BUKAN localStorage):{RESET}
  1. Buka tab monev yang {BOLD}sudah login{RESET} — {YELLOW}jangan tutup tab-nya{RESET},
     sessionStorage ikut hilang kalau tab ditutup.
  2. F12 → tab {BOLD}Console{RESET} → tempel:

     {CYAN}copy(sessionStorage.getItem('monev_access_token')){RESET}

  3. Kalau hasilnya {BOLD}null{RESET}, dua jalan lain:
     a) {CYAN}copy(document.cookie){RESET}  → cari bagian {DIM}monev-access-token=…{RESET}
     b) F12 → {BOLD}Network{RESET} → filter {DIM}monev-api{RESET} → klik request →
        Headers → Request Headers → {BOLD}Authorization{RESET} → copy setelah "Bearer "

  4. Tempel di bawah. Boleh mentah, boleh "Bearer …", boleh JSON, boleh cookie —
     dipotong otomatis.
"""

DUMP_SNIPPET = """  // cari token otomatis di semua storage + cookie tab ini:
  (()=>{const j=v=>(String(v||'').match(/eyJ[\\w-]+\\.[\\w-]+\\.[\\w-]+/)||[])[0];
  let o=[];for(const s of [sessionStorage,localStorage])
    for(let i=0;i<s.length;i++)o.push(s.key(i)+'='+s.getItem(s.key(i)));
  o.push(document.cookie);
  const h=o.map(j).find(Boolean);
  console.log(h?'KETEMU':'tidak ketemu — kamu belum login di tab ini');
  h&&copy(h);})()"""

JWT_RE = re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")


def extract_token(blob: str) -> str:
    """Terima apa pun yang dicopas: token mentah, header Bearer, JSON, atau cookie."""
    blob = (blob or "").strip().strip('"').strip("'")
    if not blob:
        return ""
    m = re.search(r'"access_token"\s*:\s*"([^"]+)"', blob)
    if m:
        return m.group(1).strip()
    m = re.search(r"[Bb]earer\s+([A-Za-z0-9._\-]{20,})", blob)
    if m:
        return m.group(1).strip()
    m = JWT_RE.search(blob)
    if m:
        return m.group(0)
    if blob.lower().startswith("bearer "):
        blob = blob[7:].strip()
    return blob.split()[0] if blob.split() else ""


def extract_cookie(blob: str) -> str:
    """Kalau yang dicopas berupa document.cookie, simpan buat auto-refresh."""
    blob = (blob or "").strip().strip('"').strip("'")
    if "=" in blob and (";" in blob or "monev-access-token" in blob):
        return blob
    return ""


def cmd_login(cfg):
    header("LOGIN / GANTI TOKEN")
    sess = load_session()
    if sess.get("token") or sess.get("cookie"):
        info(f"token tersimpan : {mask(sess['token']) if sess.get('token') else '(tidak ada)'}")
        info(f"cookie tersimpan: {'ya' if sess.get('cookie') else 'tidak'}")
        info(f"disimpan pada  : {sess.get('saved_at', '-')}")
        if not confirm("ganti sesi?", False):
            return
    print(HOWTO_TOKEN)
    token = ""
    cookie = ""
    while not token:
        raw = ask("tempel token")
        if not raw:
            warn("dibatalkan.")
            return
        if raw.strip().lower() in ("null", "undefined", "none", ""):
            warn("yang ketempel 'null' — berarti key-nya kosong di tab itu.")
            print(DUMP_SNIPPET)
            print()
            continue
        cookie = extract_cookie(raw)
        token = extract_token(raw)
        if not token:
            warn("tidak ada token yang bisa dipotong dari tempelan itu. coba lagi.")

    if len(token) < 20:
        warn(f"token cuma {len(token)} karakter — kelihatannya bukan token valid, tapi dicoba dulu.")

    if not cookie:
        info("opsional: tempel juga isi document.cookie biar token bisa di-refresh otomatis.")
        raw2 = ask("tempel cookie (Enter = lewat)")
        cookie = extract_cookie(raw2 or "")

    print()
    info("memvalidasi sesi ke server…")
    save_session({"token": token, "cookie": cookie} if cookie else {"token": token})
    status, me = api_me(token)

    if status != 200 and cookie:
        info("token gagal, nyoba mode cookie-only…")
        st2, me2 = api_me("")
        if st2 == 200:
            status, me, token = st2, me2, ""

    if status == 200:
        user = (me or {}).get("data", me) or {}
        name = user.get("name") or user.get("full_name") or user.get("username") or "?"
        pid = user.get("id") or user.get("participant_id")
        ok(f"login valid — {BOLD}{name}{RESET}" + ("  (mode cookie)" if not token else ""))
        if pid:
            info(f"participant_id : {pid}")
            cfg["participant_id"] = pid
            save_cfg(cfg)
        sess_data = {"token": token, "saved_at": dt.datetime.now().isoformat(timespec="seconds"),
                     "user": {"id": pid, "name": name}}
        if cookie:
            sess_data["cookie"] = cookie
            info("cookie disimpan → token bisa di-refresh otomatis, gak perlu copas tiap hari.")
        save_session(sess_data)
        ok(f"sesi disimpan di {SESS_FILE}")
    elif status == 401:
        save_session({})
        err("sesi tidak valid / sudah kedaluwarsa. Ambil ulang dari browser.")
    else:
        err(f"gagal validasi (HTTP {status})")
        print(textwrap.indent(json.dumps(me, indent=2, ensure_ascii=False)[:800], "     "))


# ─────────────────────────── status ───────────────────────────
def cmd_status(cfg):
    header("STATUS HARI INI")
    token = requirement_token()
    today = today_str()

    st, srv = api_server_time(token)
    if st == 200:
        d = (srv or {}).get("data", srv) or {}
        info(f"tanggal server : {d.get('datetime', '?')}  ({d.get('timezone', '?')})")
    else:
        warn(f"/system/time → HTTP {st}")

    st, me = api_me(token)
    if st == 200:
        u = (me or {}).get("data", me) or {}
        info(f"peserta        : {u.get('name') or u.get('full_name') or '-'}")
        info(f"periode        : {u.get('internship_start_date', '?')} → {u.get('internship_end_date', '?')}")
        if not cfg.get("participant_id") and u.get("id"):
            cfg["participant_id"] = u["id"]
            save_cfg(cfg)

    st, att = api_attendances(token, today, today)
    rec = find_for_date(pick_list(att), today) if st == 200 else None
    st2, logs = api_daily_logs(token, today)
    log = find_for_date(pick_list(logs), today) if st2 == 200 else None

    print()
    if rec:
        state = rec.get("status", "?")
        ok(f"kehadiran      : {BOLD}{STATUS_MAP.get(state, state)}{RESET}")
        if rec.get("approval_status"):
            info(f"approval       : {rec['approval_status']}")
        if rec.get("leave_reason"):
            info(f"alasan         : {str(rec['leave_reason'])[:70]}")
    else:
        warn("kehadiran      : belum ada")

    if log:
        ok(f"laporan        : sudah ada (state: {log.get('state', '?')})")
        info(f"uraian         : {word_count(log.get('activity_log', ''))} kata")
        if log.get("reviewer_notes"):
            warn(f"catatan mentor : {log['reviewer_notes']}")
    else:
        warn("laporan        : belum diisi")
    print()
    if not rec and not log:
        info("→ jalankan menu [1] untuk isi laporan hari ini.")


def cmd_history(cfg):
    header("RIWAYAT 7 HARI")
    token = requirement_token()
    end = dt.date.today()
    start = end - dt.timedelta(days=6)
    st, att = api_attendances(token, start.isoformat(), end.isoformat())
    if st != 200:
        err(f"gagal ambil riwayat (HTTP {st})")
        return
    items = pick_list(att)
    if not items:
        warn("tidak ada data.")
        return
    print(f"  {'tanggal':<12} {'kehadiran':<16} {'approval':<12} laporan")
    rule()
    for d in reversed(items):
        if not isinstance(d, dict):
            continue
        date = str(d.get("date") or d.get("attendance_date") or "")[:10]
        state = STATUS_MAP.get(d.get("status", ""), d.get("status", "-"))
        appr = d.get("approval_status", "-")
        log = d.get("daily_log") or d.get("log") or {}
        wc = word_count(log.get("activity_log", "")) if isinstance(log, dict) else 0
        print(f"  {date:<12} {state:<16} {appr:<12} {wc if wc else '-'}")


# ─────────────────────────── sumber ───────────────────────────
def git_repos_from_roots(roots) -> list[str]:
    found = []
    for root in roots:
        p = pathlib.Path(root).expanduser()
        if not p.is_dir():
            continue
        try:
            out = subprocess.run(["find", str(p), "-maxdepth", "6", "-name", ".git", "-type", "d"],
                                 capture_output=True, text=True, timeout=25).stdout
        except Exception:
            continue
        for line in out.splitlines():
            repo = str(pathlib.Path(line).parent)
            if repo not in found:
                found.append(repo)
    return sorted(found)


_NOISE_SUBJECT = re.compile(
    r"(?i)(^merge |^revert |^aimem:|^release|^bump |^wip\b|\bhandoff\b|→|#\d{2,}|\bv?\d+\.\d+\.\d+\b)")

_MODULE_LABEL = {
    "services": "service", "service": "service", "api": "endpoint API",
    "repository": "repository data", "repositories": "repository data",
    "models": "model data", "schemas": "skema validasi", "utils": "utilitas",
    "tests": "pengujian", "unit": "pengujian unit", "integration": "pengujian integrasi",
    "alembic": "migrasi basis data", "workers": "worker/queue", "jobs": "worker/queue",
    "core": "konfigurasi inti", "config": "konfigurasi", "docs": "dokumentasi",
}


_COMMIT_VERB = {"feat": "menambahkan", "fix": "memperbaiki", "refactor": "merapikan",
                "test": "menulis pengujian untuk", "docs": "memperbarui dokumentasi",
                "perf": "mengoptimalkan", "chore": "merapikan", "style": "merapikan format",
                "build": "menyesuaikan proses build", "ci": "menyesuaikan pipeline integrasi"}


def _clean_commit(m: str) -> str:
    raw = (m or "").strip().rstrip(".")
    mm = re.match(r"^(feat|fix|chore|docs|refactor|test|style|perf|build|ci)"
                  r"(?:\(([^)]*)\))?!?:\s*(.+)$", raw, flags=re.I)
    if mm:
        verb = _COMMIT_VERB.get(mm.group(1).lower(), "mengerjakan")
        scope = (mm.group(2) or "").strip()
        rest = mm.group(3).strip()
        rest = rest[0].lower() + rest[1:] if rest else ""
        return f"{verb} bagian {scope}: {rest}" if scope else f"{verb} {rest}"
    if re.match(r"^(meng|mem|meny|mempe|men|di|ber|ter|me)", raw, re.I):
        return raw[0].lower() + raw[1:]
    return "mengerjakan " + (raw[0].lower() + raw[1:] if len(raw) > 1 else raw)


def _good_subject(m: str) -> str:
    """Saring commit yang layak masuk laporan (buang merge/aimem/release/noise)."""
    m = (m or "").strip()
    if not m or len(m) > 80 or _NOISE_SUBJECT.search(m):
        return ""
    return _clean_commit(m)


def _path_activities(repos: list[str], since: str = "1 day ago") -> list[str]:
    """Turunkan aktivitas dari direktori file yang berubah — selalu bisa dibaca manusia."""
    counts: dict[str, int] = {}
    for repo in repos:
        if not (pathlib.Path(repo) / ".git").exists():
            continue
        try:
            out = subprocess.run(["git", "-C", repo, "log", f"--since={since}", "--name-only",
                                  "--pretty=format:"],
                                 capture_output=True, text=True, timeout=25).stdout
        except Exception:                                          # noqa: BLE001
            continue
        for path in (p.strip() for p in out.splitlines()):
            if not path or "/" not in path or path.startswith("."):
                continue
            parts = path.split("/")
            if len(parts) < 2:
                continue
            if parts[0] in ("tests", "test"):
                key = parts[1] if len(parts) > 2 else "tests"
                key = "integration" if key == "integration" else "unit"
            else:
                key = parts[1]
            counts[key] = counts.get(key, 0) + 1
    acts = []
    for key, n in sorted(counts.items(), key=lambda kv: -kv[1])[:4]:
        label = _MODULE_LABEL.get(key, key)
        acts.append(f"melakukan penyesuaian pada bagian {label} ({n} berkas)")
    return acts


def _git_author(repo: str) -> str:
    """Email git user di repo itu — dipakai buat filter commit milik sendiri."""
    try:
        return subprocess.run(["git", "-C", repo, "config", "user.email"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:                                             # noqa: BLE001
        return ""


def git_activities(repos: list[str], date: str) -> tuple[list[str], list[str]]:
    """Balikin (daftar aktivitas manusiawi, daftar repo yang ada commit)."""
    acts, used = [], []
    for repo in repos:
        if not (pathlib.Path(repo) / ".git").exists():
            continue
        cmd = ["git", "-C", repo, "log", "--all",
               f"--since={date} 00:00:00 +0700", f"--until={date} 23:59:59 +0700",
               "--pretty=format:%s", "--no-merges"]
        author = _git_author(repo)
        if author:                        # kerja di branch mana pun tetap kehitung
            cmd.append(f"--author={author}")
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        except Exception:                                         # noqa: BLE001
            continue
        msgs = [m.strip() for m in out.stdout.splitlines() if m.strip()]
        if not msgs:
            continue
        used.append(f"{pathlib.Path(repo).name} ({len(msgs)} commit, semua branch)")
        good = [c for c in (_good_subject(m) for m in msgs) if c][:4]
        acts += good
        if len(good) < 2:                       # commit-nya noise → pakai jejak file
            acts += _path_activities([repo], f"{date} 00:00:00 +0700")
    return acts, used


def git_fallback_activities(repos: list[str]) -> tuple[list[str], str]:
    """Kalau hari ini nggak ada commit: pakai perubahan working tree + commit 7 hari terakhir."""
    acts, notes = [], []
    for repo in repos:
        if not (pathlib.Path(repo) / ".git").exists():
            continue
        name = pathlib.Path(repo).name
        try:
            st = subprocess.run(["git", "-C", repo, "status", "--porcelain"],
                                capture_output=True, text=True, timeout=20).stdout
        except Exception:
            st = ""
        files = [ln[3:].strip() for ln in st.splitlines() if ln.strip()]
        files = [f for f in files if f and not f.endswith("/")][:6]
        if files:
            notes.append(f"{name}: {len(files)} file berubah (belum commit)")
            acts += [f"menyesuaikan {f.split('/')[-1]}" for f in files]
        try:
            lg_cmd = ["git", "-C", repo, "log", "--all", "--since=7 days ago",
                      "--pretty=format:%s", "--no-merges", "-5"]
            author = _git_author(repo)
            if author:
                lg_cmd.append(f"--author={author}")
            lg = subprocess.run(lg_cmd, capture_output=True, text=True, timeout=20).stdout
        except Exception:                                         # noqa: BLE001
            lg = ""
        msgs = [m.strip() for m in lg.splitlines() if m.strip()]
        good = [c for c in (_good_subject(m) for m in msgs) if c][:3]
        if good:
            notes.append(f"{name}: {len(msgs)} commit dalam 7 hari terakhir")
            acts += good
        paths = _path_activities([repo], "7 days ago")
        if paths:
            notes.append(f"{name}: jejak berkas 7 hari terakhir")
            acts += paths
    seen, uniq = set(), []
    for a in acts:
        if a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq[:8], " · ".join(notes)


# ─────────────── sumber GitHub API: branch apa pun, tanpa perlu clone ───────────────
def _wib_date(iso: str) -> str:
    """ISO8601 dari GitHub (UTC) → tanggal WIB (YYYY-MM-DD)."""
    try:
        s = str(iso or "").strip().replace("Z", "+00:00")
        if not s:
            return ""
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(WIB).date().isoformat()
    except Exception:                                             # noqa: BLE001
        return ""


def _gh_token(cfg) -> tuple[str, str]:
    """Token GitHub: config → env → `gh auth token`. Balikin (token, sumber)."""
    gc = cfg.get("github") if isinstance(cfg.get("github"), dict) else {}
    tok = str(gc.get("token") or "").strip()
    if tok:
        return tok, "config"
    for name in [str(gc.get("token_env") or "GITHUB_TOKEN"), "GH_TOKEN", "MONEV_GITHUB_TOKEN"]:
        got = (os.environ.get(name) or "").strip() or _env_from_file(name)
        if got:
            return got, f"env {name}"
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip(), "gh auth token"
    except Exception:                                             # noqa: BLE001
        pass
    return "", ""


def _gh(path: str, token: str, params: dict | None = None) -> tuple[int, object]:
    """GET ke api.github.com. Balikin (status, json | {"message": ...})."""
    url = GH_API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url)
    for k, v in {"Accept": "application/vnd.github+json",
                 "User-Agent": "monev-autofill/0.1",
                 "X-GitHub-Api-Version": "2022-11-28"}.items():
        req.add_header(k, v)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "null")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:200]
        except Exception:                                         # noqa: BLE001
            body = ""
        return e.code, {"message": body or str(e.reason)}
    except Exception as e:                                        # noqa: BLE001
        return 0, {"message": f"{type(e).__name__}: {str(e)[:150]}"}


def _gh_user(cfg, token: str) -> str:
    gc = cfg.get("github") if isinstance(cfg.get("github"), dict) else {}
    user = str(gc.get("user") or "").strip()
    if user:
        return user
    st, me = _gh("/user", token)
    if st == 200 and isinstance(me, dict) and me.get("login"):
        gc = dict(gc)
        gc["user"] = me["login"]
        cfg["github"] = gc
        try:
            save_cfg(cfg)
        except Exception:                                         # noqa: BLE001
            pass
        return str(me["login"])
    return ""


def _clean_title(t: str, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", str(t or "")).strip().rstrip(".")
    return (s[:n] + "…") if len(s) > n else s


GH_CACHE = pathlib.Path.home() / ".config" / "monev-autofill" / "gh-cache.json"
GH_CACHE_TTL = 900          # detik — cukup untuk draft → regen → kirim dalam satu sesi


def _gh_cache_read(date: str, user: str):
    """Hasil scan GitHub per tanggal, supaya regen draft nggak nembak 38 request lagi."""
    try:
        data = json.loads(GH_CACHE.read_text())
        keys = [f"{user}|{date}"] if user else [k for k in data if k.endswith(f"|{date}")]
        for k in keys:
            item = data.get(k)
            if item and time.time() - float(item.get("at") or 0) <= GH_CACHE_TTL:
                return item["acts"], item["note"], item["stats"]
        return None
    except Exception:                                             # noqa: BLE001
        return None


def _gh_cache_write(date: str, user: str, acts: list, note: str, stats: dict) -> None:
    try:
        data = {}
        if GH_CACHE.exists():
            data = json.loads(GH_CACHE.read_text() or "{}")
        data = {k: v for k, v in data.items()
                if time.time() - float((v or {}).get("at") or 0) <= GH_CACHE_TTL}
        data[f"{user}|{date}"] = {"at": time.time(), "acts": acts, "note": note, "stats": stats}
        GH_CACHE.parent.mkdir(parents=True, exist_ok=True)
        GH_CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    except Exception:                                             # noqa: BLE001
        pass


def github_activities(cfg, date: str) -> tuple[list[str], str, dict]:
    """Aktivitas GitHub pada satu tanggal (WIB) lewat Events API, fallback Search API.

    Lebih tahan banting daripada `git log`: kerja di branch yang belum di-merge tetap
    kebaca, repo yang nggak ada di laptop ini tetap kebaca, dan PR/review/diskusi PR
    ikut kehitung sebagai aktivitas.

    Hasil disimpan 15 menit di `~/.config/monev-autofill/gh-cache.json` — sekali jalan
    biayanya 1 events + 1 branches + N branch + 1 search; kalau draft di-regen tiga
    kali, run kedua dan ketiga gratis.
    """
    token, src = _gh_token(cfg)
    cache_on = bool((cfg.get("github") or {}).get("cache", True))
    if token and cache_on:
        hit = _gh_cache_read(date, str((cfg.get("github") or {}).get("user") or ""))
        if hit:
            acts, note, stats = hit
            stats = dict(stats)
            stats["sumber"] = (stats.get("sumber") or src) + " · cache"
            return list(acts), note + " · cache", stats
    acts, note, stats = _gh_scan(cfg, date, token, src)
    if token and cache_on and stats.get("user"):
        _gh_cache_write(date, stats["user"], acts, note, stats)
    return acts, note, stats


def _gh_scan(cfg, date: str, token: str, src: str) -> tuple[list[str], str, dict]:
    stats = {"user": "", "commit": 0, "pr": 0, "review": 0, "comment": 0,
             "branch": 0, "sumber": ""}
    if not token:
        return [], "token GitHub nggak ketemu — jalankan `gh auth login` atau isi [5] → GitHub", stats
    user = _gh_user(cfg, token)
    if not user:
        return [], "username GitHub nggak kebaca — isi [5] → GitHub", stats
    stats["user"], stats["sumber"] = user, src

    acts, seen = [], set()
    seen_shas: set[str] = set()

    def add(txt: str):
        t = str(txt or "").strip()
        if t and t not in seen:
            seen.add(t)
            acts.append(t)

    pages = 0
    for page in (1, 2, 3):
        st, ev = _gh(f"/users/{user}/events", token, {"per_page": 100, "page": page})
        if st != 200:
            if page == 1:
                stats["sumber"] = f"{src} · events HTTP {st}"
            break
        if not isinstance(ev, list) or not ev:
            break
        pages += 1
        older = False
        for e in ev:
            ts = _wib_date(e.get("created_at"))
            if ts and ts > date:
                continue
            if ts and ts < date:
                older = True                     # events urut terbaru → sisanya lebih lama
                continue
            typ = e.get("type") or ""
            pl = e.get("payload") if isinstance(e.get("payload"), dict) else {}
            repo = str((e.get("repo") or {}).get("name") or "")
            short = repo.split("/")[-1] or "repo"
            if typ == "PushEvent":
                for c in (pl.get("commits") or []):
                    sha = str(c.get("sha") or "")
                    if sha:
                        seen_shas.add(sha)
                    lines = str(c.get("message") or "").splitlines()
                    good = _good_subject(lines[0] if lines else "")
                    if good:
                        stats["commit"] += 1
                        add(good)
            elif typ == "PullRequestEvent":
                pr = pl.get("pull_request") if isinstance(pl.get("pull_request"), dict) else {}
                action, title = str(pl.get("action") or ""), _clean_title(pr.get("title") or "")
                if action in ("opened", "reopened"):
                    stats["pr"] += 1
                    add(f"membuka pull request {short}: {title}")
                elif action == "closed" and pr.get("merged"):
                    stats["pr"] += 1
                    add(f"menggabungkan pull request {short}: {title}")
            elif typ == "PullRequestReviewEvent" and str(pl.get("action")) == "created":
                pr = pl.get("pull_request") if isinstance(pl.get("pull_request"), dict) else {}
                stats["review"] += 1
                add(f"melakukan review pull request {short}: {_clean_title(pr.get('title') or '')}")
            elif typ == "IssueCommentEvent":
                issue = pl.get("issue") if isinstance(pl.get("issue"), dict) else {}
                if issue.get("pull_request"):
                    stats["comment"] += 1
                    add(f"mendiskusikan pull request {short}: {_clean_title(issue.get('title') or '')}")
            elif typ == "CreateEvent" and str(pl.get("ref_type")) == "branch":
                stats["branch"] += 1
        if older:
            break

    if stats["commit"] == 0:              # events nggak lihat branch non-default → sapu semua branch
        before = len(acts)
        _gh_branch_commits(cfg, token, user, date, stats, add, seen_shas)
        if len(acts) > before:
            stats["sumber"] = f"{src} · sapu {len(seen_shas)} commit lintas branch"

    if not acts:                              # events kosong/telat → cari lewat Search API
        st, res = _gh("/search/issues", token,
                      {"q": f"type:pr author:{user} updated:>={date}",
                       "per_page": 20, "sort": "updated", "order": "desc"})
        items = (res or {}).get("items") if st == 200 and isinstance(res, dict) else []
        for it in items or []:
            num = it.get("number")
            full = str(it.get("repository_url") or "").rsplit("/repos/", 1)[-1]
            short = full.split("/")[-1] or "repo"
            title = _clean_title(it.get("title") or "")
            if _wib_date(it.get("created_at")) == date:
                stats["pr"] += 1
                add(f"membuka pull request {short}: {title}")
            pr = it.get("pull_request") if isinstance(it.get("pull_request"), dict) else {}
            if _wib_date(pr.get("merged_at") or "") == date:
                stats["pr"] += 1
                add(f"menggabungkan pull request {short}: {title}")
            if not full or not num:
                continue
            st2, commits = _gh(f"/repos/{full}/pulls/{num}/commits", token, {"per_page": 100})
            for c in (commits if st2 == 200 and isinstance(commits, list) else []):
                meta = c.get("commit") if isinstance(c.get("commit"), dict) else {}
                author = meta.get("author") if isinstance(meta.get("author"), dict) else {}
                if _wib_date(author.get("date") or "") != date:
                    continue
                login = str((c.get("author") or {}).get("login") or "")
                email = str(author.get("email") or "")
                if login and login.lower() != user.lower():
                    continue
                if not login and user.lower() not in email.lower():
                    continue
                lines = str(meta.get("message") or "").splitlines()
                good = _good_subject(lines[0] if lines else "")
                if good:
                    stats["commit"] += 1
                    add(good)
        stats["sumber"] = f"{src} · search fallback"

    detail = ", ".join(f"{n} {k}" for k, n in
                       (("commit", stats["commit"]), ("PR", stats["pr"]),
                        ("review", stats["review"]), ("diskusi", stats["comment"]))
                       if n)
    note = f"@{user} · {detail or 'nggak ada aktivitas'}"
    if pages:
        note += f" · events {pages} halaman"
    return acts, note, stats


def _gh_repos(cfg) -> list[str]:
    """Repo `owner/name` buat query commit: dari config, kalau kosong ambil dari remote git lokal."""
    gc = cfg.get("github") if isinstance(cfg.get("github"), dict) else {}
    repos = [str(x).strip() for x in (gc.get("repos") or []) if str(x).strip()]
    if repos:
        return repos[:8]
    found, seen = [], set()
    for local in (cfg.get("repos") or [])[:10]:
        try:
            url = subprocess.run(["git", "-C", str(local), "remote", "get-url", "origin"],
                                 capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:                                         # noqa: BLE001
            continue
        m = re.search(r"github\.com[:/]+([\w.\-]+)/([\w.\-]+?)(?:\.git)?/?$", url)
        if not m:
            continue
        full = f"{m.group(1)}/{m.group(2)}"
        if full not in seen:
            seen.add(full)
            found.append(full)
    if found:
        gc = dict(gc)
        gc["repos"] = found
        cfg["github"] = gc
        try:
            save_cfg(cfg)
        except Exception:                                         # noqa: BLE001
            pass
    return found


def _gh_branch_commits(cfg, token: str, user: str, date: str,
                       stats: dict, add, seen_shas: set, max_requests: int = 60) -> None:
    """Commit hari itu dari SEMUA branch di remote — termasuk yang belum di-merge.

    Events API & Search API cuma lihat default branch, jadi kerja di branch fitur
    hilang. Ini menutup lubang itu tanpa perlu clone repo-nya.

    Satu request per branch itu mahal: ~470 ms/request dari Jakarta, dan repo ini
    punya 35+ branch → 17 detik kalau dijalankan berurutan. Karena itu request
    branch dijalankan paralel (8 worker) lalu hasilnya digabung berurutan supaya
    urutan teks tetap deterministik.
    """
    since = f"{date}T00:00:00+07:00"
    until = f"{date}T23:59:59+07:00"
    for full in _gh_repos(cfg):
        st, brs = _gh(f"/repos/{full}/branches", token, {"per_page": 100})
        if st != 200 or not isinstance(brs, list):
            continue
        names = []
        for b in brs:
            name = str((b or {}).get("name") or "")
            if not name:
                continue
            # Tip branch yang lebih tua dari tanggal target = mustahil ada commit
            # hari itu di branch tersebut → nggak perlu request sama sekali.
            tip = (((b.get("commit") or {}).get("commit") or {}).get("author") or {}).get("date")
            if tip and str(tip)[:10] < date:
                continue
            names.append(name)
        names = sorted(set(names))[:max(0, max_requests - 1)]
        if not names:
            continue

        def one(name: str, full: str = full):
            st2, cs = _gh(f"/repos/{full}/commits", token,
                          {"sha": name, "author": user, "since": since,
                           "until": until, "per_page": 100})
            return cs if st2 == 200 and isinstance(cs, list) else []

        with ThreadPoolExecutor(max_workers=min(8, len(names))) as ex:
            buckets = list(ex.map(one, names))

        for cs in buckets:
            for c in cs:
                sha = str(c.get("sha") or "")
                if sha and sha in seen_shas:
                    continue
                if sha:
                    seen_shas.add(sha)
                msg = (c.get("commit") or {}).get("message") or ""
                lines = str(msg).splitlines()
                good = _good_subject(lines[0] if lines else "")
                if good:
                    stats["commit"] += 1
                    add(good)


def _is_off_day(cfg, date: str) -> str:
    """Balikin alasan kalau tanggal itu bukan hari kerja, '' kalau hari kerja."""
    if date in [str(x) for x in (cfg.get("off_days") or [])]:
        return f"{date} ada di daftar libur (config off_days)"
    try:
        wd = dt.date.fromisoformat(date).weekday()
    except Exception:                                             # noqa: BLE001
        return ""
    if wd >= 5:
        return f"{date} hari {'Sabtu' if wd == 5 else 'Minggu'} — biasanya bukan hari kerja"
    return ""


LLM_LAST_ERROR = ""


def _env_from_file(name: str) -> str:
    """Baca variabel dari ~/.hermes/.env (tempat Hermes nyimpen key provider)."""
    p = pathlib.Path.home() / ".hermes" / ".env"
    if not p.exists():
        return ""
    try:
        for line in p.read_text(errors="ignore").splitlines():
            s = line.strip()
            if s.startswith(f"export {name}=") or s.startswith(f"{name}="):
                return s.split("=", 1)[1].strip().strip("\"'")
    except Exception:                                             # noqa: BLE001
        return ""
    return ""


def _llm_key(lc: dict) -> str:
    """Ambil API key: config → env var → ~/.hermes/.env."""
    key = str(lc.get("api_key") or "").strip()
    if key and key != "sk-local" and len(key) >= 20:
        return key
    env = str(lc.get("api_key_env") or "").strip()
    if env:
        for got in ((os.environ.get(env) or "").strip(), _env_from_file(env)):
            if got:
                return got
    return key


def _llm_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + str(api_key or "sk-local"),
        # Cloudflare di depan gateway API nolak user-agent python-urllib (error 1010)
        "User-Agent": "monev-autofill/0.1 (curl-compatible)",
        "Accept": "application/json",
    }


def redact(text: str) -> str:
    """Buang pola rahasia sebelum teks dikirim keluar (defense in depth)."""
    if not text:
        return ""
    t = str(text)
    t = re.sub(r"(?i)\b(sk|pk|ghp|gho|ghs|ghu|github_pat|xox[baprs])[-_][A-Za-z0-9_\-]{8,}",
               "[REDACTED]", t)
    t = re.sub(r"(?i)\b(Bearer\s+)[A-Za-z0-9._\-]{10,}", r"\1[REDACTED]", t)
    t = re.sub(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*[^\s,;]{4,}",
               r"\1=[REDACTED]", t)
    t = re.sub(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", "[EMAIL]", t)
    t = re.sub(r"\b[A-Za-z0-9_\-]{32,}\b", "[REDACTED]", t)
    return t


def _llm_context(cfg) -> str:
    """Konteks proyek (konteks.md) supaya LLM tahu istilah & modul yang dipakai."""
    lc = cfg.get("llm") if isinstance(cfg.get("llm"), dict) else {}
    cands = []
    custom = str(lc.get("context_file") or "").strip()
    if custom:
        cands.append(custom)
    for repo in (cfg.get("repos") or [])[:1]:
        cands.append(str(pathlib.Path(str(repo)).expanduser() / "konteks.md"))
    cands.append(str(pathlib.Path(__file__).resolve().parent / "konteks.md"))
    for path in cands:
        try:
            f = pathlib.Path(path).expanduser()
            if f.is_file():
                txt = f.read_text(encoding="utf-8", errors="ignore").strip()
                if txt:
                    return f"[konteks dari {f.name}]\n{txt[:4000]}"
        except Exception:                                         # noqa: BLE001
            continue
    return ""


def _parse_llm_json(txt: str) -> dict | None:
    """Ambil objek JSON pertama dari balasan model (kadang dibungkus ```json)."""
    m = re.search(r"\{.*\}", str(txt or ""), re.S)
    if not m:
        return None
    try:
        got = json.loads(m.group(0))
    except Exception:                                             # noqa: BLE001
        return None
    if not isinstance(got, dict):
        return None
    for k in ("activity_log", "lesson_learned", "obstacles"):
        v = got.get(k)
        if isinstance(v, list):
            got[k] = " ".join(str(x) for x in v)
        elif v is not None and not isinstance(v, str):
            got[k] = str(v)
    if not any(str(got.get(k) or "").strip() for k in ("activity_log", "lesson_learned", "obstacles")):
        return None
    return got


_LLM_BAD_HTTP = {408, 409, 425, 429, 500, 502, 503, 504, 529}
LLM_MODEL_USED = ""
LAST_SEED = ""


def llm_compose(cfg, seed_text: str) -> dict | None:
    """Minta LLM nyusun 3 field. Retry + fallback model + pass-2 kalau kependekan."""
    global LLM_LAST_ERROR, LLM_MODEL_USED
    LLM_LAST_ERROR, LLM_MODEL_USED = "", ""
    lc = cfg.get("llm") if isinstance(cfg.get("llm"), dict) else {}
    if not lc.get("enabled"):
        return None
    base = str(lc.get("base_url") or "").rstrip("/")
    if not base:
        LLM_LAST_ERROR = "base_url kosong — isi di [5] → LLM"
        return None
    url = base + "/chat/completions"
    key = _llm_key(lc)

    models = []
    for m in [str(lc.get("model") or "").strip()] + [str(x).strip() for x in (lc.get("fallback_models") or [])]:
        if m and m not in models:
            models.append(m)
    if not models:
        models = ["deepseek-v4.1-flash"]

    length = str(lc.get("length") or "sedang").lower()
    mw = int(cfg.get("min_words") or MIN_WORDS)
    target_chars = {"pendek": "110-160 karakter", "sedang": "180-280 karakter",
                    "panjang": "300-450 karakter"}.get(length, "180-280 karakter")
    if mw * 7 < 180:          # min_words kecil → jangan suruh LLM nulis 180-280 karakter
        target_chars = f"{max(MIN_CHARS, mw * 5)}-{max(MIN_CHARS, mw * 8)} karakter"
    min_chars = int(lc.get("min_chars") or MIN_CHARS)
    ctx = _llm_context(cfg)
    seed = redact(seed_text)
    prompt = (
        "Kamu asisten penulisan laporan magang (internship) di Indonesia. "
        "Dari CATATAN KERJA berikut, tulis laporan harian dalam bahasa Indonesia baku, "
        "orang pertama, bentuk paragraf (bukan bullet, tanpa numbering), tanpa emoji, "
        "tanpa menyebut AI atau chatbot, tanpa mengarang pekerjaan yang tidak ada di catatan.\n\n"
        "Balas HANYA JSON valid dengan tiga key:\n"
        '{"activity_log": "...", "lesson_learned": "...", "obstacles": "..."}\n\n'
        f"Aturan isi: activity_log = apa yang dikerjakan hari ini; "
        f"lesson_learned = hal yang dipelajari/dipahami; "
        f"obstacles = kendala nyata dan cara mengatasinya (kalau tidak ada kendala, "
        f"tulis kendala teknis kecil yang wajar). "
        f"Panjang tiap bagian sekitar {target_chars} (sekitar {mw} kata) "
        f"dan minimal {min_chars} karakter.\n\n"
        + (ctx + "\n\n" if ctx else "")
        + f"CATATAN KERJA:\n{seed}"
    )

    last_err = ""

    def gen(model: str, text: str) -> dict | None:
        nonlocal last_err
        body = {"model": model,
                "messages": [{"role": "user", "content": text}],
                "temperature": 0.7, "stream": False}
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        for k, v in _llm_headers(key).items():
            req.add_header(k, v)
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(req, timeout=95) as r:
                    data = json.loads(r.read().decode())
                got = _parse_llm_json(data["choices"][0]["message"]["content"])
                if got:
                    return got
                last_err = f"{model}: balasan bukan JSON"
            except urllib.error.HTTPError as e:
                try:
                    detail = e.read().decode()[:180]
                except Exception:                                 # noqa: BLE001
                    detail = ""
                last_err = f"{model}: HTTP {e.code} {detail}".strip()
                if e.code in _LLM_BAD_HTTP and attempt == 1:
                    time.sleep(3)
                    continue
                return None
            except Exception as e:                                # noqa: BLE001
                last_err = f"{model}: {type(e).__name__}: {str(e)[:120]}"
                if attempt == 1:
                    time.sleep(2)
                    continue
                return None
        return None

    for model in models:
        got = gen(model, prompt)
        if not got:
            continue
        short = [k for k in ("activity_log", "lesson_learned", "obstacles")
                 if len(str(got.get(k) or "")) < min_chars]
        if short:
            got2 = gen(model, prompt + "\n\nBagian berikut masih terlalu pendek: "
                       + ", ".join(short)
                       + f". Tulis ulang JSON yang sama, tiap bagian minimal {min_chars + 60} karakter, "
                         "tetap hanya berdasarkan catatan di atas.")
            if got2:
                got = got2
        LLM_MODEL_USED = model
        return got

    LLM_LAST_ERROR = last_err or "LLM nggak balikin apa-apa"
    return None


# ── composer offline: deterministik per tanggal, dijamin ≥ min_words ──
_OPENERS = [
    "Pada hari kerja ini saya memulai aktivitas dengan",
    "Agenda hari ini saya awali dengan",
    "Kegiatan pada hari ini diawali dengan",
]
_LINKERS = [
    "Setelah itu saya melanjutkan dengan",
    "Pekerjaan berikutnya adalah",
    "Berikutnya saya",
    "Kemudian saya melanjutkan dengan",
]
_CLOSERS = [
    "Seluruh rangkaian pekerjaan tersebut saya lakukan dengan berkoordinasi bersama rekan tim agar hasilnya sesuai dengan target yang telah disepakati bersama pada awal pekan.",
    "Dalam pelaksanaannya saya berusaha menjaga kualitas hasil kerja serta memastikan setiap perubahan tidak mengganggu fitur yang sudah berjalan sebelumnya.",
    "Pekerjaan ditutup dengan pemeriksaan ulang terhadap hasil yang sudah dibuat, pencatatan hal-hal yang perlu ditindaklanjuti, serta penyampaian progres kepada mentor pendamping.",
    "Secara keseluruhan seluruh agenda dapat diselesaikan sesuai rencana, meskipun terdapat beberapa penyesuaian kecil pada urutan pengerjaan agar waktu yang tersedia dapat dimanfaatkan dengan lebih efektif.",
]


def _pad(text: str, target: int, pool: list[str], rng: random.Random, shuffle: bool = True) -> str:
    """Tambah kalimat sampai jumlah kata memenuhi target — tanpa mengulang kalimat."""
    def sents(t): return {s.strip() for s in re.split(r"(?<=\.)\s+", t) if s.strip()}
    used = sents(text)
    cand = [p.strip() for p in pool if p.strip() not in used]
    if shuffle:
        rng.shuffle(cand)
    for c in cand:
        if word_count(text) >= target:
            break
        text += " " + c
    if word_count(text) < target:                    # jaring terakhir
        filler = ("Pekerjaan tersebut saya kerjakan secara bertahap sambil memastikan setiap "
                  "bagian sudah berjalan sesuai kebutuhan sebelum melanjutkan ke bagian berikutnya, "
                  "sehingga hasil akhirnya dapat diperiksa dengan lebih mudah.")
        while word_count(text) < target:
            text += " " + filler
    return re.sub(r"\s+", " ", text).strip()


_LLM_FILLERS = {
    "activity_log": [
        "Saya mengerjakan bagian ini secara bertahap, mulai dari membaca alur yang sudah ada, menyiapkan perubahan, lalu mengujinya pada lingkungan pengembangan sebelum dianggap selesai.",
        "Selain bagian utama, saya juga merapikan beberapa detail pendukung agar hasil akhirnya konsisten dengan cara kerja yang sudah dipakai di proyek.",
        "Progres pekerjaan saya catat pada issue terkait supaya rekan tim bisa melihat bagian mana yang sudah selesai dan mana yang masih menunggu.",
    ],
    "lesson_learned": [
        "Dari pekerjaan ini saya belajar bahwa perubahan kecil pada alur autentikasi perlu dipikirkan dampaknya ke semua jalur yang memakainya, bukan hanya jalur yang sedang diuji.",
        "Saya juga jadi lebih paham pentingnya menulis pengujian untuk kasus batas, karena kesalahan biasanya muncul justru di kondisi yang jarang dipakai.",
        "Pelajaran lain adalah membaca ulang kode yang sudah ada sebelum menambah fitur baru, supaya penyesuaian yang dibuat tidak berbenturan dengan aturan yang sudah berjalan.",
    ],
    "obstacles": [
        "Kendala utamanya adalah memastikan perubahan tidak merusak bagian lain yang sudah berjalan, jadi saya menambahkan pengujian untuk kasus yang paling mungkin terdampak.",
        "Saya sempat perlu menelusuri ulang alur data untuk memastikan penyebabnya, karena gejala yang muncul tidak selalu menunjuk ke bagian yang sebenarnya bermasalah.",
        "Waktu pengerjaan agak mepet, sehingga saya memilih menyelesaikan bagian inti lebih dulu lalu mencatat sisa penyempurnaan untuk dikerjakan berikutnya.",
    ],
}


def _fill_distinct(data: dict, target: int) -> dict:
    """Penuhi minimal kata tiap bagian tanpa memakai kalimat pengisi yang sama dua kali."""
    def sents(t): return {s.strip() for s in re.split(r"(?<=\.)\s+", t) if s.strip()}
    used: set[str] = set()
    for k in ("activity_log", "lesson_learned", "obstacles"):
        v = str(data.get(k) or "")
        if word_count(v) >= target:
            used |= sents(v)
            continue
        pool = [p for p in (_LLM_FILLERS.get(k, []) + _CLOSERS + _ACTIVITY_DETAIL) if p.strip() not in used]
        rng = random.Random(int(hashlib.sha256(k.encode()).hexdigest()[:8], 16))
        v = _pad(v, target, pool, rng)
        data[k] = v
        used |= sents(v)
    return data


def _guard_chars(data: dict) -> dict:
    """Server menolak kolom < MIN_CHARS karakter. Jaga itu tetap terpenuhi walau min_words kecil."""
    for k in ("activity_log", "lesson_learned", "obstacles"):
        v = re.sub(r"\s+", " ", str(data.get(k) or "")).strip()
        if len(v) >= MIN_CHARS:
            data[k] = v
            continue
        warn(f"{k}: {len(v)} karakter (< {MIN_CHARS} syarat server) — ditambah kalimat penutup.")
        pool = [c for c in (_CLOSERS + _ACTIVITY_DETAIL) if c not in v] or _CLOSERS
        i = 0
        while len(v) < MIN_CHARS and i < 6:
            v = (v + " " + pool[i % len(pool)]).strip()
            i += 1
        data[k] = v
    return data


_ACTIVITY_DETAIL = [
    "Pekerjaan saya lakukan dengan mengacu pada kebutuhan yang sudah disepakati pada awal pekan, sehingga arah pengembangan tidak melenceng dari prioritas tim.",
    "Setiap perubahan saya periksa kembali pada lingkungan pengembangan sebelum dianggap selesai, agar kesalahan kecil tidak terbawa ke tahap berikutnya.",
    "Saya mencatat bagian-bagian yang masih perlu disempurnakan agar dapat dilanjutkan pada hari kerja berikutnya tanpa kehilangan konteks.",
    "Hasil pekerjaan hari ini sudah saya sampaikan kepada rekan tim terkait untuk mendapatkan masukan sebelum dilanjutkan ke tahap penyempurnaan.",
    "Dalam prosesnya saya memanfaatkan waktu yang tersedia secara bertahap, memulai dari bagian yang paling mendasar lalu beranjak ke bagian yang lebih rinci.",
    "Seluruh pekerjaan dilakukan dengan tetap memperhatikan standar penulisan kode yang berlaku di dalam tim agar hasilnya konsisten.",
]


def compose_offline(cfg, activities: list[str], date: str, extra: str = "") -> dict:
    rng = random.Random(int(hashlib.sha256(date.encode()).hexdigest()[:8], 16))
    target = int(cfg.get("min_words", MIN_WORDS))

    acts = activities[:] or [rng.choice(cfg.get("templates", DEFAULT_CFG["templates"]))]
    parts = [f"{rng.choice(_OPENERS)} {acts[0]}."]
    for i, a in enumerate(acts[1:]):
        parts.append(f"{_LINKERS[i % len(_LINKERS)]} {a}.")
    activity = " ".join(parts)
    if extra.strip():
        activity += " " + extra.strip()

    lesson_pool = [
        "Dari kegiatan tersebut saya memperoleh pemahaman yang lebih mendalam mengenai alur kerja pengembangan perangkat lunak, khususnya pentingnya memecah pekerjaan besar menjadi bagian yang lebih kecil agar mudah diperiksa.",
        "Saya juga belajar bahwa komunikasi dengan rekan tim sangat menentukan ketika terdapat ketidakjelasan kebutuhan, sehingga pertanyaan singkat di awal dapat menghemat banyak waktu perbaikan di kemudian hari.",
        "Pengalaman ini menambah wawasan saya mengenai cara membaca struktur kode yang sudah ada sebelum melakukan perubahan, sehingga risiko kesalahan dapat ditekan sejak awal.",
        "Selain aspek teknis, saya memahami pentingnya mencatat setiap perubahan secara rapi agar proses penelusuran masalah menjadi lebih cepat ketika terjadi kendala.",
        "Saya menyadari bahwa ketelitian pada tahap pengujian tidak kalah penting dibandingkan kecepatan menulis kode, karena hasil akhir yang dapat dipertanggungjawabkan adalah tujuan utama.",
    ]
    obstacle_pool = [
        "Secara umum tidak terdapat kendala yang benar-benar menghambat jalannya pekerjaan pada hari ini, meskipun terdapat beberapa hal kecil yang memerlukan penyesuaian.",
        "Kendala yang muncul lebih bersifat teknis dan bersifat sementara, misalnya perbedaan konfigurasi pada lingkungan kerja yang membuat hasil pengujian belum seragam.",
        "Terdapat sedikit hambatan ketika menyesuaikan perubahan dengan kode yang sudah ada, sehingga diperlukan waktu tambahan untuk memahami bagian tersebut sebelum melanjutkan.",
        "Waktu pengerjaan sedikit berkurang karena adanya diskusi dan koordinasi dengan rekan tim, namun hal tersebut tetap memberi manfaat karena keputusan akhir menjadi lebih matang.",
    ]
    lesson_seed = rng.choice([
        "Dari kegiatan hari ini saya memperoleh beberapa pembelajaran yang cukup berarti bagi perkembangan kemampuan saya.",
        "Ada beberapa hal baru yang saya pahami dari pekerjaan hari ini dan menurut saya penting untuk dicatat.",
        "Pekerjaan hari ini memberi saya pengalaman yang menambah pemahaman saya mengenai proses kerja di dalam tim.",
    ])
    if target <= 30:
        # target kecil → satu kalimat terpendek (yang tetap ≥100 karakter) per bagian
        short_lesson = [s for s in lesson_pool + [lesson_seed] if len(s) >= MIN_CHARS] or lesson_pool
        short_obst = [s for s in obstacle_pool if len(s) >= MIN_CHARS] or obstacle_pool
        lesson = min(short_lesson, key=word_count)
        obstacle = min(short_obst, key=word_count)
        activity = _pad(activity, target, sorted(_CLOSERS + _ACTIVITY_DETAIL, key=word_count),
                        rng, shuffle=False)
    else:
        lesson = _pad(f"{lesson_seed} {rng.choice(lesson_pool)}", target, lesson_pool, rng)
        obstacle = _pad(rng.choice(obstacle_pool), target, obstacle_pool, rng)
        activity = _pad(activity, target, _CLOSERS + _ACTIVITY_DETAIL, rng)

    return {"activity_log": activity, "lesson_learned": lesson, "obstacles": obstacle}


def collect_source(cfg, date: str) -> tuple[str, dict | None]:
    """Balikin (status_sumber, data_log) — data_log None kalau bukan PRESENT."""
    choice = pick([
        ("auto", "Otomatis  (git lokal + GitHub API digabung — paling lengkap)"),
        ("git", "Git log lokal  (commit hari ini, semua branch)"),
        ("github", "GitHub API  (commit/PR/review — tanpa perlu clone)"),
        ("manual", "Ketik poin manual  (3-5 baris singkat, nanti dirangkai)"),
        ("file", "Ambil dari file    (.md / .txt catatan harian)"),
        ("template", "Template cepat     (pilih aktivitas dari daftar)"),
    ], "SUMBER MATERI LAPORAN")

    activities, seed, notes = [], "", []
    auto_modes = ("git", "auto", "github")
    if choice in auto_modes:
        acts: list[str] = []
        if choice in ("git", "auto"):
            repos = cfg.get("repos") or []
            if not repos:
                info("scan repo…")
                repos = git_repos_from_roots(cfg.get("git_roots", []))
                cfg["repos"] = repos
                save_cfg(cfg)
            if not repos:
                warn("tidak ada repo git lokal — lanjut ke sumber lain.")
            else:
                got, used = git_activities(repos, date)
                if used:
                    info(f"commit hari ini: {', '.join(used)}")
                if not got:
                    warn("tidak ada commit hari ini — cek working tree & commit 7 hari terakhir.")
                    fb, note = git_fallback_activities(repos)
                    if note:
                        info(f"jejak ditemukan: {note}")
                    got = fb
                if got:
                    notes.append(f"git {len(got)}")
                    acts += got
        if choice in ("github", "auto"):
            info("baca GitHub API…")
            gh_acts, gh_note, _gh_stats = github_activities(cfg, date)
            if gh_acts:
                ok(gh_note)
                notes.append(f"github {len(gh_acts)}")
                acts += gh_acts
            else:
                warn(gh_note)

        def _akey(s: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", str(s).lower())[:60]

        uniq, seen = [], set()
        for a in acts:
            key = _akey(a)
            if key and key not in seen:
                seen.add(key)
                uniq.append(a)
        acts = uniq
        if acts:
            print()
            for i, a in enumerate(acts[:8], 1):
                print(f"    {DIM}{i}.{RESET} {a}")
            if not confirm("pakai daftar ini?", True):
                acts = []
        else:
            warn("semua sumber otomatis kosong.")
        activities = acts
        seed = "\n".join(acts)

    if choice in auto_modes and not activities:
        txt = ask_multiline("tulis poin kegiatan hari ini")
        activities = [l.strip(" -•\t") for l in txt.splitlines() if l.strip()]
        seed = "\n".join(activities)
    elif choice == "file":
        today_note = LOG_DIR / "catatan" / f"{date}.md"
        default_path = str(today_note) if today_note.exists() else str(LOG_DIR / "catatan.md")
        path = ask("path file (atau folder catatan/)", default_path)
        f = pathlib.Path(path).expanduser()
        if f.is_dir():
            f = f / f"{date}.md"
        try:
            seed = f.read_text(encoding="utf-8")
            activities = [l.strip(" -•\t") for l in seed.splitlines() if l.strip()][:8]
            ok(f"{len(activities)} baris dibaca dari {f}")
        except Exception as e:                                    # noqa: BLE001
            err(f"gagal baca file: {e}")
            return choice, None
    elif choice == "template":
        templates = cfg.get("templates", DEFAULT_CFG["templates"])
        print()
        for i, t in enumerate(templates, 1):
            print(f"    {DIM}{i}.{RESET} {t}")
        raw = ask("pilih nomor (boleh beberapa, pisah koma)", "1,3")
        idxs = []
        for part in raw.split(","):
            try:
                idxs.append(int(part.strip()) - 1)
            except ValueError:
                continue
        activities = [templates[i] for i in idxs if 0 <= i < len(templates)]
        seed = "\n".join(activities)

    extra = ask("tambahan konteks (boleh kosong)", "")
    if extra:
        seed += "\n" + extra
    global LAST_SEED
    LAST_SEED = seed

    cfg_min = int(cfg.get("min_words", MIN_WORDS))
    data = None
    used_llm = False
    if (cfg.get("llm") or {}).get("enabled") and seed:
        info("minta LLM nyusun…")
        data = llm_compose(cfg, seed)
        if data:
            used_llm = True
            ok(f"disusun oleh {LLM_MODEL_USED or 'model LLM'}")
        else:
            warn(f"LLM gagal ({LLM_LAST_ERROR or 'tanpa keterangan'}) → pakai composer lokal.")
    if not data:
        data = compose_offline(cfg, activities, date, extra)

    _fill_distinct(data, cfg_min)

    label = " · ".join(notes) if notes else choice
    label += " · llm" if used_llm else " · lokal"
    return label, data


# ─────────────────────────── tampil & submit ───────────────────────────
def show_draft(data: dict, min_words: int):
    print()
    rule("═")
    labels = [("activity_log", "URAIAN AKTIVITAS"), ("lesson_learned", "PEMBELAJARAN YANG DIPEROLEH"),
              ("obstacles", "KENDALA YANG DIALAMI")]
    for key, label in labels:
        text = data.get(key, "")
        n = word_count(text)
        c = len(text)
        color = GREEN if (n >= min_words and c >= MIN_CHARS) else RED
        print(f"\n {BOLD}{label}{RESET}  {color}({n} kata · {c} karakter){RESET}")
        for line in textwrap.wrap(text, 92):
            print(f"   {line}")
    rule("═")


def do_submit(cfg, date: str, status: str, data: dict | None, leave_reason: str | None,
              debug=None) -> bool:
    if debug is None:
        debug = "--debug" in sys.argv
    token = requirement_token()
    loc = cfg.get("location", {})
    latlng = {}
    mode = loc.get("mode", "off")
    if mode == "auto":
        got = detect_location()
        if got:
            latlng = {"latitude": got["latitude"], "longitude": got["longitude"]}
            info(f"lokasi auto   : {got['latitude']}, {got['longitude']}  "
                 f"±{got['accuracy']}m  {DIM}({got['source']}){RESET}")
        elif loc.get("latitude") is not None:
            latlng = {"latitude": loc["latitude"], "longitude": loc["longitude"]}
            warn(f"deteksi gagal → pakai titik tersimpan {loc['latitude']}, {loc['longitude']}")
        else:
            warn("deteksi lokasi gagal & belum ada titik tersimpan → dikirim tanpa lat/lng")
    elif mode == "manual" and loc.get("latitude") is not None:
        latlng = {"latitude": loc["latitude"], "longitude": loc["longitude"]}
        info(f"lokasi manual : {loc['latitude']}, {loc['longitude']}")
    else:
        info("lokasi        : tidak dikirim (mode off)")

    # cari rekaman yang sudah ada
    st, att = api_attendances(token, date, date)
    existing_att = find_for_date(pick_list(att), date) if st == 200 else None
    st, logs = api_daily_logs(token, date)
    existing_log = find_for_date(pick_list(logs), date) if st == 200 else None

    dlog = data or {"activity_log": "", "lesson_learned": "", "obstacles": ""}
    if status == "PRESENT":
        dlog = _guard_chars(dict(dlog))     # jaga syarat 100 karakter server

    if status == "PRESENT":
        if existing_log and existing_log.get("id"):
            payload = {**existing_log, **dlog,
                       "state": "REVISION_SUBMITTED" if existing_log.get("state") == "NEEDS_REVISION"
                       else "SUBMITTED",
                       "date": date}
            plan = ("PUT", f"/daily-logs/{existing_log['id']}", payload)
        else:
            payload = {"date": date, "status": "PRESENT", **dlog, **latlng}
            plan = ("POST", "/attendances/with-daily-log", payload)
    else:
        if not existing_att:
            payload = {"status": status, "leave_reason": leave_reason or "", "date": date,
                       "participant_id": cfg.get("participant_id")}
            plan = ("POST", "/attendances", payload)
        else:
            payload = {"date": date, "status": status, **dlog, **latlng}
            plan = ("POST", "/attendances/with-daily-log", payload)

    method, path, payload = plan
    print()
    info(f"{method} {path}")
    if debug:
        print(textwrap.indent(json.dumps(payload, indent=2, ensure_ascii=False)[:1500], "     "))

    if cfg.get("dry_run", True):
        warn("DRY-RUN aktif — tidak ada data yang dikirim.")
        info("matikan lewat menu [5] Pengaturan setelah alur ini terbukti benar.")
        return False

    st_code, resp = http(method, path, body=payload, token=token)
    if st_code in (200, 201, 204):
        ok(f"terkirim (HTTP {st_code})")
        archive(date, status, data, leave_reason)
        cfg["verified"] = True
        save_cfg(cfg)
        return True
    err(f"gagal (HTTP {st_code})")
    print(textwrap.indent(json.dumps(resp, indent=2, ensure_ascii=False)[:1200], "     "))
    if st_code == 401:
        warn("token kedaluwarsa → menu [5]")
    return False


def archive(date, status, data, leave_reason):
    ensure_dirs()
    path = LOG_DIR / f"{date[:7]}.md"
    lines = [f"\n## {date} — {STATUS_MAP.get(status, status)}\n"]
    if data:
        lines += [f"**Uraian aktivitas**\n{data.get('activity_log','')}\n",
                  f"**Pembelajaran**\n{data.get('lesson_learned','')}\n",
                  f"**Kendala**\n{data.get('obstacles','')}\n"]
    if leave_reason:
        lines.append(f"**Alasan tidak hadir**\n{leave_reason}\n")
    if not path.exists():
        path.write_text(f"# Laporan Monev {date[:7]}\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines))
    info(f"arsip: {path}")


# ─────────────────────────── alur isi laporan ───────────────────────────
def cmd_fill(cfg):
    header("ISI LAPORAN HARI INI")
    token = requirement_token()
    date = ask("tanggal (YYYY-MM-DD)", today_str())
    off_reason = _is_off_day(cfg, date)
    if off_reason and "--force" not in sys.argv:
        warn(off_reason)
        if not confirm("tetap isi laporan untuk tanggal ini?", False):
            return

    st, srv = api_server_time(token)
    if st == 200:
        d = (srv or {}).get("data", srv) or {}
        info(f"jam server: {d.get('datetime', '?')} ({d.get('timezone', '?')})")

    status = pick([
        ("PRESENT", "Hadir"),
        ("ON_LEAVE", "Tidak hadir — dengan keterangan"),
        ("ABSENT", "Tidak hadir — tanpa keterangan"),
    ], "STATUS KEHADIRAN")
    print()
    info(f"status: {BOLD}{STATUS_MAP[status]}{RESET}  ·  tanggal: {date}")

    if status == "ABSENT":
        if cfg.get("dry_run", True):
            warn("DRY-RUN — payload: POST /attendances {status:ABSENT, date:%s}" % date)
            return
        do_submit(cfg, date, status, None, None)
        return

    if status == "ON_LEAVE":
        print()
        print(f"  {DIM}alasan minimal {cfg.get('min_words', MIN_WORDS)} kata "
              f"(mis. sakit, keperluan keluarga, izin kampus){RESET}")
        reason = ask_multiline("tulis alasan tidak hadir")
        if word_count(reason) < int(cfg.get("min_words", MIN_WORDS)):
            warn(f"baru {word_count(reason)} kata — dirangkai ulang otomatis.")
            rng = random.Random(int(hashlib.sha256(date.encode()).hexdigest()[:8], 16))
            reason = _pad(reason, int(cfg.get("min_words", MIN_WORDS)),
                          _CLOSERS + ["Saya sudah menyampaikan informasi ini kepada mentor "
                                      "pendamping agar tidak mengganggu jadwal pekerjaan tim."], rng)
        print()
        for line in textwrap.wrap(reason, 92):
            print(f"   {line}")
        info(f"{word_count(reason)} kata")
        if not confirm("kirim keterangan ini?", True):
            warn("dibatalkan.")
            return
        do_submit(cfg, date, status, None, reason)
        return

    # ── PRESENT ──
    src, data = collect_source(cfg, date)
    if data is None:
        warn("dibatalkan.")
        return
    show_draft(data, int(cfg.get("min_words", MIN_WORDS)))
    info(f"sumber materi: {src}")

    while True:
        act = pick([
            ("send", "Kirim sekarang"),
            ("edit", "Edit salah satu bagian"),
            ("regen", "Rangkai ulang (variasi lain)"),
            ("cancel", "Batal"),
        ], "LANJUT?")
        if act == "send":
            if not confirm("benar kirim ke server?", True):
                continue
            do_submit(cfg, date, "PRESENT", data, None)
            return
        if act == "edit":
            which = pick([("activity_log", "Uraian aktivitas"),
                          ("lesson_learned", "Pembelajaran"),
                          ("obstacles", "Kendala")], "bagian mana?")
            data[which] = ask_multiline(f"teks baru untuk {which}")
            n = word_count(data[which])
            (ok if n >= int(cfg.get("min_words", MIN_WORDS)) else warn)(f"{n} kata")
            show_draft(data, int(cfg.get("min_words", MIN_WORDS)))
            continue
        if act == "regen":
            data = None
            seed_now = LAST_SEED
            if seed_now and (cfg.get("llm") or {}).get("enabled"):
                info("minta variasi baru dari LLM…")
                data = llm_compose(cfg, seed_now)
                if data:
                    ok(f"disusun oleh {LLM_MODEL_USED or 'model LLM'}")
                else:
                    warn(f"LLM gagal ({LLM_LAST_ERROR or 'tanpa keterangan'}) → variasi lokal.")
            if not data:                      # variasi lokal, aktivitas hari ini tetap dipakai
                acts_now = [l.strip(" -•\t") for l in seed_now.splitlines() if l.strip()]
                data = compose_offline(cfg, acts_now, date, "")
            _fill_distinct(data, int(cfg.get("min_words", MIN_WORDS)))
            show_draft(data, int(cfg.get("min_words", MIN_WORDS)))
            continue
        return


# ─────────────────────── lokasi / geolocation ───────────────────────
def _wifi_points(limit: int = 12):
    """Ambil BSSID WiFi sekitar via nmcli (buat lookup WiFi, bukan IP)."""
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "BSSID,SIGNAL", "dev", "wifi", "list"],
                             capture_output=True, text=True, timeout=15).stdout
    except Exception:                                              # noqa: BLE001
        return []
    rows = []
    for line in out.splitlines():
        if ":" not in line:
            continue
        mac, _, sig = line.rpartition(":")
        mac = mac.replace("\\", "").strip().lower()
        if mac.count(":") != 5 or mac == "00:00:00:00:00:00":
            continue
        try:
            rows.append((mac, int(float(sig or 0))))
        except ValueError:
            continue
    seen, pts = set(), []
    for mac, sig in sorted(rows, key=lambda x: -x[1]):
        if mac in seen:
            continue
        seen.add(mac)
        pts.append({"macAddress": mac, "signalStrength": max(-100, min(0, sig - 100))})
    return pts[:limit]


def detect_location(max_accuracy_m: int = 5000):
    """Deteksi lokasi: WiFi/BSSID dulu (akurat), kalau meleset jatuh ke IP.

    Balikin {latitude, longitude, accuracy, source} atau None.
    """
    pts = _wifi_points()
    if pts:
        try:
            body = json.dumps({"wifiAccessPoints": pts}).encode()
            req = urllib.request.Request(
                "https://api.beacondb.net/v1/geolocate", data=body, method="POST",
                headers={"Content-Type": "application/json", "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            loc, acc = d.get("location") or {}, float(d.get("accuracy") or 9e9)
            if loc.get("lat") is not None and acc <= max_accuracy_m:
                return {"latitude": round(float(loc["lat"]), 6),
                        "longitude": round(float(loc["lng"]), 6),
                        "accuracy": int(acc), "source": "wifi (beacondb)"}
        except Exception:                                          # noqa: BLE001
            pass

    for url, tag in (("http://ip-api.com/json/?fields=status,lat,lon,accuracy,city", "ip-api"),
                     ("https://ipwho.is/", "ipwho.is"),
                     ("https://ipinfo.io/json", "ipinfo.io")):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
        except Exception:                                          # noqa: BLE001
            continue
        lat = lon = None
        acc = 10000
        city = ""
        if tag == "ip-api" and d.get("status") == "success":
            lat, lon = d.get("lat"), d.get("lon")
            acc = int((d.get("accuracy") or 10) * 1000)
            city = d.get("city") or ""
        elif tag == "ipwho.is" and d.get("success"):
            lat, lon, city = d.get("latitude"), d.get("longitude"), d.get("city") or ""
        elif tag == "ipinfo.io" and d.get("loc"):
            try:
                a, b = str(d["loc"]).split(",")
                lat, lon = float(a), float(b)
            except Exception:                                      # noqa: BLE001
                pass
            city = d.get("city") or ""
        if lat is not None and lon is not None:
            return {"latitude": round(float(lat), 6), "longitude": round(float(lon), 6),
                    "accuracy": acc, "source": f"ip ({tag})" + (f", {city}" if city else "")}
    return None


_COORD_RE = re.compile(r"(-?\d{1,3}\.\d{3,})\s*[,;\s]\s*(-?\d{1,3}\.\d{3,})")


def parse_coords(text: str):
    """Terima 'lat,lon' ATAU link Google Maps. Balikin (lat, lon) atau None."""
    if not text:
        return None
    t = text.strip().replace("%2C", ",").replace(" ", "")
    for pat in (r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)",
                r"@(-?\d+\.\d+),(-?\d+\.\d+)",
                r"[?&](?:q|query|ll|center|daddr)=(-?\d+\.\d+),(-?\d+\.\d+)"):
        m = re.search(pat, t)
        if m:
            return float(m.group(1)), float(m.group(2))
    m = _COORD_RE.search(t)
    if m:
        return float(m.group(1)), float(m.group(2))
    return None


def save_location(cfg, lat, lon, accuracy=None, source=None):
    loc = cfg.setdefault("location", {})
    loc.update({"latitude": lat, "longitude": lon})
    if accuracy is not None:
        loc["accuracy"] = accuracy
    if source is not None:
        loc["source"] = source
    save_cfg(cfg)


# ─────────────────────────── menu lain ───────────────────────────
def cmd_settings(cfg):
    while True:
        header("PENGATURAN")
        print(f"  dry-run       : {BOLD}{'ON' if cfg.get('dry_run', True) else 'OFF'}{RESET}")
        print(f"  min kata      : {cfg.get('min_words', MIN_WORDS)}")
        print(f"  LLM           : {'ON' if cfg.get('llm', {}).get('enabled') else 'OFF'}"
              f"  {DIM}({cfg.get('llm', {}).get('base_url', '-')}){RESET}")
        _loc = cfg.get("location", {})
        _acc = f" ±{_loc['accuracy']}m" if _loc.get("accuracy") else ""
        print(f"  lokasi        : {_loc.get('mode')}{_acc}"
              f"  {DIM}{_loc.get('latitude')}, {_loc.get('longitude')}"
              f"{(' · ' + _loc['source']) if _loc.get('source') else ''}{RESET}")
        print(f"  repo terpantau: {len(cfg.get('repos', []))}")
        print()
        act = pick([("dry", "Toggle dry-run"),
                    ("words", "Ubah minimal kata"),
                    ("llm", "Toggle LLM"),
                    ("loc", "Lokasi (auto / titik tetap)"),
                    ("repos", "Scan ulang repo"),
                    ("back", "Kembali")], "PILIH")
        if act == "back":
            return
        if act == "dry":
            cfg["dry_run"] = not cfg.get("dry_run", True)
            save_cfg(cfg)
            (warn if cfg["dry_run"] else ok)(f"dry-run = {cfg['dry_run']}")
        elif act == "words":
            try:
                cfg["min_words"] = max(1, int(ask("minimal kata", str(cfg["min_words"]))))
                if cfg["min_words"] * 6 < MIN_CHARS:
                    warn(f"di bawah ~18 kata server bisa tolak (<{MIN_CHARS} karakter); "
                         f"kolom pendek akan dipanjangkan otomatis saat kirim.")
            except ValueError:
                warn("angka tidak valid")
            save_cfg(cfg)
        elif act == "llm":
            cfg.setdefault("llm", {})["enabled"] = not cfg.get("llm", {}).get("enabled", False)
            if cfg["llm"]["enabled"]:
                cfg["llm"]["base_url"] = ask("base url OpenAI-compatible", cfg["llm"]["base_url"])
                cfg["llm"]["model"] = ask("model", cfg["llm"]["model"])
                cur = str(cfg["llm"].get("api_key") or "")
                already = bool(cur) and cur != "sk-local"
                key = ask("api key" + (" (enter = tetap pakai yang lama)" if already else " (sk-…)"),
                          "").strip()
                if key:
                    cfg["llm"]["api_key"] = key
                final = str(cfg["llm"].get("api_key") or "")
                if not final or final == "sk-local" or len(final) < 12:
                    warn("api key belum valid (masih placeholder / kepotong) — server bakal balas 401.")
            save_cfg(cfg)
            ok(f"LLM = {cfg['llm']['enabled']}")
        elif act == "loc":
            mode = pick([("auto", "Auto-deteksi (WiFi → IP, tiap kali submit)"),
                         ("manual", "Titik tetap (tempel link Google Maps)"),
                         ("off", "Matikan (tidak kirim lat/lng)")], "MODE LOKASI")
            if mode == "auto":
                info("mendeteksi lokasi…")
                got = detect_location()
                if got:
                    save_location(cfg, got["latitude"], got["longitude"],
                                  got["accuracy"], got["source"])
                    cfg["location"]["mode"] = "auto"
                    save_cfg(cfg)
                    ok(f"{got['latitude']}, {got['longitude']}  ±{got['accuracy']}m  ({got['source']})")
                    if got["accuracy"] > 1000:
                        warn("akurasi kasar (IP) — kalau mau presisi, pakai 'Titik tetap' dari Maps.")
                else:
                    warn("deteksi gagal. Pakai 'Titik tetap' + tempel link Maps.")
            elif mode == "manual":
                raw = ask("tempel link Google Maps (atau lat,lon)")
                c = parse_coords(raw)
                if c:
                    save_location(cfg, c[0], c[1], None, "manual")
                    cfg["location"]["mode"] = "manual"
                    save_cfg(cfg)
                    ok(f"titik tetap: {c[0]}, {c[1]}")
                    info("buka https://maps.google.com → cari lokasi → klik kanan → 'Ada di sini'"
                         " → copy koordinat / link-nya.")
                else:
                    warn("tidak nemu koordinat di tempelan itu, dibatalkan")
            else:
                cfg.setdefault("location", {})["mode"] = "off"
                save_cfg(cfg)
                ok("lokasi dimatikan")
        elif act == "repos":
            info("scan…")
            cfg["repos"] = git_repos_from_roots(cfg.get("git_roots", []))
            save_cfg(cfg)
            ok(f"{len(cfg['repos'])} repo ditemukan")


def cmd_debug(cfg):
    header("DEBUG API")
    token = requirement_token()
    info("cek endpoint satu per satu…")
    for label, fn in [
        ("/system/time", lambda t: http("GET", "/system/time", token=t)),
        ("/users/me", lambda t: http("GET", "/users/me", token=t)),
        ("/attendances?today", lambda t: http("GET", "/attendances",
                                              params={"start_date": today_str(),
                                                      "end_date": today_str()}, token=t)),
        ("/daily-logs?today", lambda t: http("GET", "/daily-logs",
                                             params={"date": today_str()}, token=t)),
    ]:
        st, resp = fn(token)
        (ok if st == 200 else err)(f"{label} → HTTP {st}")
        if st != 200:
            print(textwrap.indent(json.dumps(resp, indent=2, ensure_ascii=False)[:400], "     "))
    print()
    info("payload terakhir yang disiapkan:")
    print(textwrap.indent(json.dumps(_last_debug, indent=2, ensure_ascii=False)[:1200], "     "))


# ─────────────────────────── menu utama ───────────────────────────
MENU = [
    ("1", "Isi laporan hari ini"),
    ("2", "Cek status hari ini"),
    ("3", "Riwayat 7 hari"),
    ("4", "Login / ganti token"),
    ("5", "Pengaturan"),
    ("6", "Debug API"),
    ("7", "Bantuan"),
    ("0", "Keluar"),
]


def help_screen():
    header("BANTUAN")
    print("""  Alur normal:
    1. menu [4] sekali saja, tempel token dari browser
    2. tiap hari: menu [1] → pilih status → materi → kirim

  Token:
    sessionStorage: monev_access_token   (BUKAN localStorage — tab jangan ditutup)
    Console browser: copy(sessionStorage.getItem('monev_access_token'))
    Kalau null → F12 Network → filter monev-api → Headers → Authorization
    Token kedaluwarsa = HTTP 401 → ambil ulang, ulangi menu [4]

  File:
    config  : {CFG}
    sesi    : {SESS}   (chmod 600)
    arsip   : {LOGS}
""".format(CFG=CFG_FILE, SESS=SESS_FILE, LOGS=LOG_DIR))


def main():
    global FONT
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        print(f"\n  --font ansi_shadow|slant|big|<pyfiglet font>   MONEV_FONT=slant\n")
        return
    if "--geo" in args:
        print("  mendeteksi lokasi…")
        got = detect_location()
        if not got:
            print("  ✘ gagal deteksi (offline / diblokir)")
            return
        print(f"  latitude  : {got['latitude']}")
        print(f"  longitude : {got['longitude']}")
        print(f"  akurasi   : ±{got['accuracy']} m")
        print(f"  sumber    : {got['source']}")
        return
    if "--llm-test" in args:
        cfg = load_cfg()
        lc = cfg.get("llm", {})
        key = _llm_key(lc)
        src = "config" if str(lc.get("api_key") or "") == key else f"env {lc.get('api_key_env')}"
        print(f"  base_url : {lc.get('base_url') or '-'}")
        print(f"  model    : {lc.get('model') or '-'}")
        print(f"  api_key  : {(key[:6] + '…' + key[-4:]) if key else '(kosong)'} ({len(key)} char, dari {src})")
        print(f"  enabled  : {lc.get('enabled')}")
        if not key:
            print("  ✘ api key kosong — isi dulu di [5] Pengaturan → LLM")
            return
        if len(key) < 12:
            print("  ! key cuma %d karakter — kemungkinan kepotong / placeholder" % len(key))
        base = str(lc.get("base_url") or "").rstrip("/")
        try:
            req = urllib.request.Request(base + "/models", headers=_llm_headers(key))
            with urllib.request.urlopen(req, timeout=25) as r:
                ids = [m.get("id") for m in (json.loads(r.read().decode()).get("data") or [])]
            print(f"  ✔ /models OK — {len(ids)} model, contoh: {', '.join(map(str, ids[:6]))}")
            if lc.get("model") not in ids and ids:
                print(f"  ! model '{lc.get('model')}' tidak ada di daftar — mungkin harus salah satu di atas")
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()[:160]
            except Exception:                                      # noqa: BLE001
                pass
            print(f"  ✘ /models HTTP {e.code} {body}")
        except Exception as e:                                     # noqa: BLE001
            print(f"  ✘ /models {type(e).__name__}: {str(e)[:120]}")
        print("  mengirim tes…")
        got = llm_compose({**cfg, "llm": {**lc, "enabled": True}}, "menambah endpoint laporan")
        if got:
            print("  ✔ LLM merespons, hasil:")
            for k in ("activity_log", "lesson_learned", "obstacles"):
                v = str(got.get(k) or "")
                print(f"    {k}: {word_count(v)} kata — {v[:110]}…")
        else:
            print(f"  ✘ gagal: {LLM_LAST_ERROR or 'tanpa keterangan'}")
            print("    cek: base_url harus berakhir /v1, model harus ID yang valid di provider itu")
        return
    if "--github-test" in args:
        cfg = load_cfg()
        i = args.index("--github-test")
        nxt = args[i + 1] if len(args) > i + 1 else ""
        date = nxt if re.match(r"^\d{4}-\d{2}-\d{2}$", nxt) else today_str()
        print(f"\n  tanggal : {date} (WIB)\n")
        acts, note, stats = github_activities(cfg, date)
        print(f"  info    : {note}")
        if stats.get("sumber"):
            print(f"  akses   : {stats['sumber']}")
        if not acts:
            print("  (tidak ada aktivitas GitHub yang bisa dipakai)")
        for n, a in enumerate(acts, 1):
            print(f"  {n:2}. {a}")
        if acts:
            print(f"\n  total kata materi: {word_count(' '.join(acts))}")
        return
    if "--clock" in args:
        cfg = load_cfg()
        token = requirement_token()
        st, srv = api_server_time(token)
        if st != 200:
            print(f"  ✘ /system/time → HTTP {st}")
            return
        d = (srv or {}).get("data", srv) or {}
        raw = str(d.get("datetime") or "")
        print(f"  server    : {raw}  ({d.get('timezone')})")
        print(f"  lokal     : {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} WIB")
        print(f"  lokal UTC : {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}")
        try:
            sdt = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if sdt.tzinfo is None:
                sdt = sdt.replace(tzinfo=dt.timezone.utc)
            skew = (dt.datetime.now(dt.timezone.utc) - sdt).total_seconds()
            print(f"  selisih   : {skew:+.1f} detik — {'OK' if abs(skew) < 60 else 'JAM KAMU MELESET'}")
        except Exception:                                          # noqa: BLE001
            print("  selisih   : tidak bisa dihitung (format waktu tak dikenal)")
        return
    if "--font" in args:
        try:
            FONT = args[args.index("--font") + 1]
        except IndexError:
            pass

    ensure_dirs()
    cfg = load_cfg()
    banner()

    sess = load_session()
    if sess.get("token"):
        user = sess.get("user", {}).get("name", "?")
        info(f"sesi aktif: {BOLD}{user}{RESET}  {DIM}{mask(sess['token'])}{RESET}")
        if cfg.get("dry_run", True):
            warn("mode DRY-RUN (belum pernah submit sukses)")
    else:
        warn("belum login — mulai dari menu [4]")

    while True:
        print()
        rule()
        for key, label in MENU:
            print(f"   {DIM}[{key}]{RESET} {label}")
        rule()
        choice = ask("menu", "0")
        try:
            if choice in ("0", "q", "exit"):
                print(f"\n  {DIM}sampai jumpa.{RESET}\n")
                return
            elif choice == "1":
                cmd_fill(cfg)
            elif choice == "2":
                cmd_status(cfg)
            elif choice == "3":
                cmd_history(cfg)
            elif choice == "4":
                cmd_login(cfg)
            elif choice == "5":
                cmd_settings(cfg)
            elif choice == "6":
                cmd_debug(cfg)
            elif choice == "7":
                help_screen()
            else:
                warn("pilihan tidak dikenal")
        except SystemExit:
            raise
        except KeyboardInterrupt:
            print()
            warn("dibatalkan")
        except Exception as e:                                     # noqa: BLE001
            err(f"error: {e}")
        cfg = load_cfg()          # reload biar menu selalu sinkron


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  dibatalkan.\n")
