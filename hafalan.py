import os
import sys
import re
import json
import time
import asyncio
import webbrowser
import html as _html
import urllib.request
import urllib.error
from functools import lru_cache

try:
    import winsound          # bunyi peringatan (hanya ada di Windows)
except ImportError:
    winsound = None

# ============================================================
#  PENGATURAN
# ============================================================
API_KEY = os.environ.get("DEEPGRAM_API_KEY") or "6583050a882fe03f3a885048cef955c6c3069f68"
DEVICE = 1                 # nomor mic (lihat dengan: py -m sounddevice)
SAMPLE_RATE = 16000
ENDPOINTING_MS = 700       # jeda diam (ms) sebelum Deepgram menutup satu potongan; makin besar = potongan makin panjang

AMBANG_BENAR = 0.60        # kemiripan >= ini dianggap kata benar. Naikkan (mis. 0.75) agar lebih ketat
AMBANG_SALAH = 0.45        # kemiripan < ini dianggap kata salah; di antaranya = "ragu" (tidak dihitung salah)
KETAT = False              # True = lebih ketat: kata yang mirip tapi beda (mis. الرحمن vs الرحيم) ikut dianggap salah,
                           # tetapi lebih sering salah menuduh karena salah dengar mesin STT
if KETAT:
    AMBANG_BENAR, AMBANG_SALAH = 0.75, 0.70
ULANGI_OTOMATIS = True     # ayat yang ada kesalahan: kembali ke awal ayat untuk diulang
BUNYI_PERINGATAN = True    # bunyi "bip" saat ada kesalahan (Windows)

AMBANG_LOCK = 0.75         # mode bebas: kemiripan minimal untuk mengenali posisi bacaan
KATA_CARI = 6              # mode bebas: jumlah kata terakhir untuk mencari posisi
KUALITAS_MIN = 0.34        # mode target: potongan dengan kecocokan di bawah ini dianggap gangguan/noise
KUALITAS_BEBAS = 0.50      # mode bebas: harus lebih dari ini (mayoritas kata cocok), kalau tidak dianggap noise
GAGAL_SEGMEN_MAKS = 2      # mode bebas: potongan noise beruntun sebelum posisi dicari ulang

BASE = os.path.dirname(os.path.abspath(__file__))
QURAN_PATH = os.path.join(BASE, "quran.json")
HASIL_PATH = os.path.join(BASE, "hasil.txt")
HTML_PATH = os.path.join(BASE, "hasil.html")


# ============================================================
#  Data Al-Qur'an (diunduh otomatis sekali)
# ============================================================
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "application/json"}


def _ambil_halaman(surah, halaman):
    url = ("https://api.quran.com/api/v4/quran/verses/uthmani_tajweed"
           f"?chapter_number={surah}&per_page=300&page={halaman}")
    for percobaan in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  coba lagi ({percobaan + 1}/3): {e}")
            time.sleep(2)
    sys.exit(f"Gagal mengunduh surah {surah}. Cek internet lalu jalankan ulang.")


def pastikan_quran():
    if os.path.exists(QURAN_PATH):
        with open(QURAN_PATH, encoding="utf-8") as f:
            return json.load(f)
    print("quran.json belum ada, mengunduh 114 surah (sekitar 1-2 menit)...")
    semua = {}
    for n in range(1, 115):
        halaman = 1
        while True:
            data = _ambil_halaman(n, halaman)
            for v in data["verses"]:
                semua[v["verse_key"]] = v["text_uthmani_tajweed"]
            nxt = (data.get("pagination") or {}).get("next_page")
            if not nxt:
                break
            halaman = nxt
        print(f"  Surah {n}/114 selesai")
        time.sleep(0.3)
    daftar = [{"verse_key": k, "text_uthmani_tajweed": t} for k, t in semua.items()]
    with open(QURAN_PATH, "w", encoding="utf-8") as f:
        json.dump(daftar, f, ensure_ascii=False)
    print(f"Selesai: {len(daftar)} ayat tersimpan (seharusnya 6236).")
    return daftar


# ============================================================
#  Perbandingan kata
# ============================================================
def normalisasi(t):
    t = re.sub("[\u0671\u0672\u0673\u0622\u0623\u0625]", "\u0627", t)
    t = re.sub("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]", "", t)
    t = t.replace("\u0640", "").replace("\u0649", "\u064A").replace("\u0629", "\u0647")
    t = re.sub("[^\u0621-\u064A\\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


# Huruf yang sering tertukar oleh mesin STT (bunyi mirip) disamakan dulu
_FON = str.maketrans({"ث": "س", "ذ": "ز", "ظ": "ز", "ص": "س", "ض": "د", "ط": "ت",
                      "ق": "ك", "ع": "ا", "ء": "ا", "ح": "ه", "غ": "خ", "ؤ": "و", "ئ": "ي"})


def kerangka(w):
    return re.sub(r"(.)\1+", r"\1", w.translate(_FON))


def _lev_sim(a, b):
    m, n = len(a), len(b)
    maks = max(m, n)
    if maks == 0:
        return 0.0
    if abs(m - n) > maks * 0.5:
        return 0.0
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        cur = [i] + [0] * n
        for j in range(1, n + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
        prev = cur
    return 1 - prev[n] / maks


@lru_cache(maxsize=300000)
def kemiripan(a, b):
    return max(_lev_sim(a, b), _lev_sim(kerangka(a), kerangka(b)))


# ============================================================
#  Indeks Al-Qur'an
# ============================================================
ANGKA = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

W = []        # kata ternormalisasi, seluruh mushaf berurutan
TEKS = []     # kata lengkap dengan harakat (teks polos)
HTMLW = []    # kata lengkap dengan harakat dan tag warna tajwid
VIDX = []     # nomor urut ayat dari tiap kata
AKHIR = []    # nomor ayat (angka Arab) bila kata itu penutup ayat
VKEYS = []    # kunci ayat, mis. "112:1"
VSTART = []   # indeks kata pertama tiap ayat
VEND = []     # indeks kata terakhir tiap ayat


def bangun_indeks(verses):
    for lst in (W, TEKS, HTMLW, VIDX, AKHIR, VKEYS, VSTART, VEND):
        lst.clear()
    for v in verses:
        html = v["text_uthmani_tajweed"]
        bagian = re.sub(r" (?![^<]*>)", "\x01", html).split("\x01")   # spasi di luar tag = pemisah kata
        mulai = len(W)
        for b in bagian:
            if "class=end" in b:
                continue
            polos = re.sub(r"<[^>]*>", "", b)
            n = normalisasi(polos)
            if n:
                W.append(n); TEKS.append(polos); HTMLW.append(b)
                VIDX.append(len(VKEYS)); AKHIR.append(None)
        if len(W) > mulai:
            VKEYS.append(v["verse_key"]); VSTART.append(mulai); VEND.append(len(W) - 1)
            AKHIR[-1] = v["verse_key"].split(":")[1].translate(ANGKA)


def parse_target(t):
    """'112' | '2:255' | '112:1-3' -> (indeks ayat awal, indeks ayat akhir), atau None."""
    m = re.fullmatch(r"\s*(\d+)(?::(\d+)(?:-(\d+))?)?\s*", t)
    if not m:
        return None
    s, a1, a2 = m.group(1), m.group(2), m.group(3)
    if a1 is None:
        idx = [i for i, k in enumerate(VKEYS) if k.split(":")[0] == s]
    else:
        a2 = a2 or a1
        idx = [i for i, k in enumerate(VKEYS)
               if k.split(":")[0] == s and int(a1) <= int(k.split(":")[1]) <= int(a2)]
    return (idx[0], idx[-1]) if idx else None


# ============================================================
#  Penyejajaran bacaan dengan Al-Qur'an
# ============================================================
C_INS, C_DEL, C_GABUNG = 0.9, 1.0, 0.1


def sejajarkan(s, pos):
    """Sejajarkan kata terdengar s dengan Al-Qur'an mulai indeks pos.
    Hasil: daftar kejadian berurutan
      ('sub', i, k, sim)       kata terdengar i  <->  kata Qur'an k
      ('merge', i, [k1, k2], sim)  satu kata terdengar = dua kata Qur'an (STT menyambung kata)
      ('split', [i1, i2], k, sim)  dua kata terdengar = satu kata Qur'an (STT memecah kata)
      ('ins', i)               kata terdengar tidak ada di ayat (kelebihan)
      ('del', k)               kata Qur'an terlewat
    """
    n = len(s)
    m = min(2 * n + 4, len(W) - pos)
    if n == 0 or m <= 0:
        return []
    q = W[pos:pos + m]
    INF = 1e9
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    bp = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(1, m + 1):
        dp[0][j] = j * C_DEL
        bp[0][j] = ("del",)
    for i in range(1, n + 1):
        for j in range(m + 1):
            terbaik, jenis = INF, None
            c = dp[i - 1][j] + C_INS
            if c < terbaik:
                terbaik, jenis = c, ("ins",)
            if j >= 1:
                sim = kemiripan(s[i - 1], q[j - 1])
                c = dp[i - 1][j - 1] + (1 - sim)
                if c < terbaik:
                    terbaik, jenis = c, ("sub", sim)
                c = dp[i][j - 1] + C_DEL
                if c < terbaik:
                    terbaik, jenis = c, ("del",)
            if j >= 2:
                sim = kemiripan(s[i - 1], q[j - 2] + q[j - 1])
                if sim >= 0.75:
                    c = dp[i - 1][j - 2] + (1 - sim) + C_GABUNG
                    if c < terbaik:
                        terbaik, jenis = c, ("merge", sim)
            if i >= 2 and j >= 1:
                sim = kemiripan(s[i - 2] + s[i - 1], q[j - 1])
                if sim >= 0.75:
                    c = dp[i - 2][j - 1] + (1 - sim) + C_GABUNG
                    if c < terbaik:
                        terbaik, jenis = c, ("split", sim)
            dp[i][j], bp[i][j] = terbaik, jenis

    j = min(range(m + 1), key=lambda x: (dp[n][x], x))
    i, hasil = n, []
    while i > 0 or j > 0:
        b = bp[i][j]
        if b[0] == "ins":
            hasil.append(("ins", i - 1)); i -= 1
        elif b[0] == "del":
            hasil.append(("del", pos + j - 1)); j -= 1
        elif b[0] == "sub":
            hasil.append(("sub", i - 1, pos + j - 1, b[1])); i -= 1; j -= 1
        elif b[0] == "merge":
            hasil.append(("merge", i - 1, [pos + j - 2, pos + j - 1], b[1])); i -= 1; j -= 2
        else:
            hasil.append(("split", [i - 2, i - 1], pos + j - 1, b[1])); i -= 2; j -= 1
    hasil.reverse()
    return hasil


def kualitas(ev, s):
    cocok = sum(1 for e in ev if e[0] in ("sub", "merge", "split") and e[-1] >= AMBANG_SALAH)
    return cocok / max(1, len(s))


def status_dari(sim):
    if sim >= AMBANG_BENAR:
        return "ok"
    if sim >= AMBANG_SALAH:
        return "ragu"
    return "salah"


def cari_global(ws):
    """Mode bebas: cari di seluruh mushaf posisi yang paling mirip dengan kata-kata ws."""
    K = len(ws)
    terbaik, posisi = 0.0, -1
    for p in range(len(W) - K + 1):
        s = kemiripan(ws[0], W[p])
        if s < 0.5:
            continue
        cocok = True
        for i in range(1, K):
            r = kemiripan(ws[i], W[p + i])
            if r < 0.4:
                cocok = False
                break
            s += r
        if not cocok:
            continue
        s /= K
        if s > terbaik:
            terbaik, posisi = s, p
    return posisi if terbaik >= AMBANG_LOCK else -1


# ============================================================
#  Status bacaan dan penilaian per ayat
# ============================================================
S = {"pos": None, "pending": [], "gagal": 0, "blok": None, "target": None}
BLOK = []        # riwayat tampilan: ayat, kata tak dikenali, dan banner
PERCOBAAN = {}   # ayat -> jumlah percobaan pada putaran target ini


def reset_state(target=None):
    S.update(pos=None, pending=[], gagal=0, blok=None, target=target)
    BLOK.clear(); PERCOBAAN.clear()
    if target:
        S["pos"] = VSTART[target[0]]


def tambah_raw(kata):
    if BLOK and BLOK[-1]["tipe"] == "raw":
        BLOK[-1]["kata"].extend(kata)
    else:
        BLOK.append({"tipe": "raw", "kata": list(kata)})


def buka_blok(v, k):
    for x in reversed(BLOK):
        if x["tipe"] == "ayat":
            if x["v"] == v and x["verdict"] == "salah":
                x["lama"] = True      # percobaan sebelumnya diredupkan
            break
    b = {"tipe": "ayat", "v": v, "mulai": k, "kata": [], "verdict": None, "selesai": False}
    BLOK.append(b)
    S["blok"] = b
    return b


def tambah_extra(w):
    b = S["blok"]
    if b and not b["selesai"]:
        b["kata"].append({"k": None, "status": "extra", "heard": w})
    else:
        tambah_raw([w])


def tutup_blok(b, notif):
    """Nilai satu ayat. Return True bila pemrosesan potongan ini harus dihentikan."""
    b["selesai"] = True
    S["blok"] = None
    v = b["v"]
    PERCOBAAN[v] = PERCOBAAN.get(v, 0) + 1
    b["sebagian"] = b["mulai"] > VSTART[v]
    masalah = [x["k"] for x in b["kata"] if x["status"] in ("salah", "lewat")]
    if masalah:
        b["verdict"] = "salah"; b["masalah"] = masalah
        notif.append(("salah", b))
        if ULANGI_OTOMATIS:
            S["pos"] = VSTART[v]
            return True
    else:
        b["verdict"] = "benar"
        notif.append(("benar", b))
    t = S["target"]
    if t and v == t[1]:
        total = t[1] - t[0] + 1
        pertama = sum(1 for x in range(t[0], t[1] + 1) if PERCOBAAN.get(x) == 1)
        teks = f"Target selesai: {pertama} dari {total} ayat benar pada percobaan pertama."
        BLOK.append({"tipe": "banner", "teks": teks})
        notif.append(("selesai", teks))
        PERCOBAAN.clear()
        S["pos"] = VSTART[t[0]]
        return True
    return False


def proses_kata(k, status, heard, notif):
    v = VIDX[k]
    b = S["blok"]
    if b is None or b["selesai"] or b["v"] != v:
        b = buka_blok(v, k)
    b["kata"].append({"k": k, "status": status, "heard": heard})
    S["pos"] = k + 1
    if k == VEND[v]:
        return tutup_blok(b, notif)
    return False


def terapkan(ev, sp, notif):
    for e in ev:
        jenis = e[0]
        if jenis == "ins":
            tambah_extra(sp[e[1]]); continue
        if jenis == "del":
            item = [(e[1], "lewat", None)]
        elif jenis == "sub":
            item = [(e[2], status_dari(e[3]), sp[e[1]])]
        elif jenis == "merge":
            st = status_dari(e[3]); item = [(k, st, sp[e[1]]) for k in e[2]]
        else:
            item = [(e[2], status_dari(e[3]), " ".join(sp[i] for i in e[1]))]
        for k, st, heard in item:
            if proses_kata(k, st, heard, notif):
                return True
    return False


def proses_segmen(spoken):
    """Terima satu potongan transkrip FINAL (daftar kata ternormalisasi). Return daftar pemberitahuan."""
    notif = []
    if not spoken:
        return notif
    if S["pos"] is None:
        for idx, w in enumerate(spoken):
            S["pending"].append(w)
            pend = S["pending"]
            if len(pend) >= 3:
                p, K = -1, min(len(pend), KATA_CARI)
                while K >= 3 and p < 0:
                    p = cari_global(pend[-K:])
                    if p < 0:
                        K -= 1
                if p >= 0:
                    awal = pend[:len(pend) - K]
                    if awal:
                        tambah_raw(awal)
                    jendela = pend[-K:]
                    S["pending"] = []; S["gagal"] = 0
                    ev = [("sub", i, p + i, kemiripan(jendela[i], W[p + i])) for i in range(K)]
                    if not terapkan(ev, jendela, notif):
                        sisa = spoken[idx + 1:]
                        if sisa:
                            notif += proses_segmen(sisa)
                    return notif
            if len(pend) > 12:
                tambah_raw([pend.pop(0)])
        return notif

    ev = sejajarkan(spoken, S["pos"])
    kual = kualitas(ev, spoken)
    pos_pilih = S["pos"]
    if S["target"] is None:
        # mode bebas: bisa jadi kamu mengulang ayat terakhir (termasuk dengan sengaja salah),
        # jadi coba juga cocokkan dari awal ayat itu dan pakai yang lebih cocok
        v_last = next((x["v"] for x in reversed(BLOK) if x["tipe"] == "ayat"), None)
        if v_last is not None and VSTART[v_last] != S["pos"]:
            ev2 = sejajarkan(spoken, VSTART[v_last])
            k2 = kualitas(ev2, spoken)
            if k2 > kual:
                ev, kual, pos_pilih = ev2, k2, VSTART[v_last]
    if S["target"]:
        noise = kual < KUALITAS_MIN and len(spoken) < 3
    else:
        noise = kual <= KUALITAS_BEBAS
    if noise:
        tambah_raw(spoken)
        S["gagal"] += 1
        if S["target"] is None and S["gagal"] >= GAGAL_SEGMEN_MAKS:
            S.update(pos=None, pending=[], blok=None, gagal=0)
        return notif
    S["gagal"] = 0
    if pos_pilih != S["pos"]:
        S["pos"] = pos_pilih
        S["blok"] = None
    if S["target"] is None:
        # mode bebas: loncat ke depan (melewati 2 kata atau lebih di awal) dianggap pindah posisi, bukan kesalahan
        lead = 0
        while lead < len(ev) and ev[lead][0] == "del":
            lead += 1
        if lead >= 2:
            ev = ev[lead:]
            S["blok"] = None
    terapkan(ev, spoken, notif)
    return notif


# ============================================================
#  Halaman hasil (hasil.html)
# ============================================================
def _esc(x):
    return _html.escape(x or "")


def blok_ke_html(b):
    if b["tipe"] == "raw":
        return '<div class="raw">' + " ".join(_esc(w) for w in b["kata"]) + "</div>"
    if b["tipe"] == "banner":
        return '<div class="banner">' + _esc(b["teks"]) + "</div>"
    out = ['<div class="blok%s"><span class="label">%s</span> ' %
           (" lama" if b.get("lama") else "", VKEYS[b["v"]])]
    for x in b["kata"]:
        k, st, heard = x["k"], x["status"], x["heard"]
        if st == "extra":
            out.append('<span class="tak">%s</span> ' % _esc(heard))
            continue
        if st == "ok":
            out.append(HTMLW[k] + " ")
        elif st == "ragu":
            out.append('<span class="ragu" title="terdengar: %s">%s</span> ' % (_esc(heard), HTMLW[k]))
        elif st == "salah":
            out.append('<span class="salah" title="terdengar: %s">%s</span><small class="dengar">(%s)</small> '
                       % (_esc(heard), HTMLW[k], _esc(heard)))
        else:
            out.append('<span class="lewat" title="terlewat">%s</span> ' % HTMLW[k])
        if k == VEND[b["v"]]:
            out.append('<span class="end">\uFD3F%s\uFD3E</span> ' % AKHIR[k])
    if b["verdict"] == "benar":
        out.append('<div class="verdict benar">&#10003; Ayat %s benar%s</div>' %
                   (VKEYS[b["v"]], " (sebagian yang terbaca)" if b.get("sebagian") else ""))
    elif b["verdict"] == "salah":
        kata = "، ".join(TEKS[k] for k in b["masalah"])
        aksi = "Ulangi ayat ini dari awal." if ULANGI_OTOMATIS else "Lanjut ke ayat berikutnya."
        out.append('<div class="verdict salah">&#10007; Ayat %s ada kesalahan pada: <span class="arab">%s</span>. %s</div>'
                   % (VKEYS[b["v"]], kata, aksi))
    out.append("</div>")
    return "".join(out)


TEMPLATE = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="1">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hasil Hafalan</title>
<link href="https://fonts.googleapis.com/css2?family=Amiri+Quran&display=swap" rel="stylesheet">
<style>
  :root { --bg:#fbfaf7; --ink:#1b1b1b; --muted:#777; --line:#dcd8cf; --marker:#8a6d2b;
    --ok:#1a7f37; --bad:#c62828; --warn:#c77700;
    --ham_wasl:#8c8c8c; --laam_shamsiyah:#8c8c8c; --slnt:#8c8c8c; --madda_normal:#537fff;
    --madda_permissible:#4050ff; --madda_necessary:#000ebc; --madda_obligatory:#2144c1; --qalaqah:#dd0008;
    --ikhfa:#d500b7; --ikhfa_shafawi:#d500b7; --iqlab:#26bffd; --idgham_ghunnah:#169200;
    --idgham_wo_ghunnah:#169200; --idgham_shafawi:#58b800; --idgham_mutajanisayn:#a1a1a1;
    --idgham_mutaqaribayn:#a1a1a1; --ghunnah:#ff7e1e; }
  @media (prefers-color-scheme: dark) { :root { --bg:#15161a; --ink:#ecebe6; --muted:#9a9a9a;
    --line:#33353b; --marker:#d4b25f; --ok:#3fb950; --bad:#ff6b6b; --warn:#f0a030;
    --ham_wasl:#a8a8a8; --laam_shamsiyah:#a8a8a8; --slnt:#a8a8a8;
    --madda_normal:#7f9fff; --madda_permissible:#7a86ff; --madda_necessary:#6a78ff;
    --madda_obligatory:#6f8cf0; --qalaqah:#ff5a60; --ikhfa:#f04fd6; --ikhfa_shafawi:#f04fd6;
    --ghunnah:#ff9a4d; } }
  body { margin:0; background:var(--bg); color:var(--ink); font-family:system-ui,"Segoe UI",sans-serif; }
  main { max-width:54rem; margin:0 auto; padding:1.5rem 1.25rem 3rem; }
  .info { direction:ltr; color:var(--muted); font-size:.9rem; margin:0 0 1rem; line-height:1.6; }
  .arab, .blok, .raw { font-family:"Amiri Quran","KFGQPC Uthmanic Hafs","Traditional Arabic","Scheherazade New",serif; }
  .blok { font-size:2.1rem; line-height:2.6; text-align:justify; padding:.4rem 0; border-bottom:1px solid var(--line); }
  .blok.lama { opacity:.4; }
  .label { direction:ltr; unicode-bidi:isolate; font-family:system-ui,sans-serif; font-size:.75rem; color:var(--muted);
    border:1px solid var(--line); border-radius:4px; padding:0 .35rem; margin-inline-start:.5rem; vertical-align:middle; }
  .end { color:var(--marker); font-size:.8em; margin-inline:.15em; }
  .tak { color:var(--muted); font-size:.65em; }
  .raw { direction:rtl; color:var(--muted); font-size:1.1rem; padding:.3rem 0; }
  .salah { background:rgba(220,38,38,.2); box-shadow:inset 0 -2px 0 var(--bad); border-radius:5px; }
  .lewat { box-shadow:inset 0 -2px 0 var(--warn); background:rgba(245,158,11,.15); border-radius:5px; }
  .ragu { border-bottom:2px dotted var(--warn); }
  .dengar { color:var(--bad); font-size:.45em; margin-inline:.2em; }
  .verdict { direction:ltr; text-align:left; font-family:system-ui,sans-serif; font-size:.95rem; line-height:1.5; padding:.2rem 0 .4rem; }
  .verdict .arab { direction:rtl; unicode-bidi:isolate; font-size:1.3rem; }
  .verdict.benar { color:var(--ok); }
  .verdict.salah { color:var(--bad); font-weight:600; }
  .banner { direction:ltr; text-align:left; font-family:system-ui,sans-serif; font-weight:600; background:rgba(46,160,67,.18);
    border-radius:8px; padding:.7rem 1rem; margin:.8rem 0; }
  .kosong { direction:ltr; color:var(--muted); font-family:system-ui,sans-serif; }
  #legenda { direction:ltr; text-align:left; margin-top:2rem; font-family:system-ui,sans-serif; }
  #legenda h2 { font-size:1rem; margin:1rem 0 .5rem; }
  #legenda ul { list-style:none; margin:0; padding:0; display:grid; grid-template-columns:repeat(auto-fill,minmax(17rem,1fr)); gap:.4rem 1.2rem; }
  #legenda li { display:flex; align-items:center; gap:.55rem; font-size:.9rem; }
  .dot { width:.85rem; height:.85rem; border-radius:50%; flex:none; }
  .sw { width:1.6rem; height:.9rem; border-radius:3px; flex:none; }
  tajweed.ham_wasl{color:var(--ham_wasl)} tajweed.laam_shamsiyah{color:var(--laam_shamsiyah)}
  tajweed.slnt{color:var(--slnt)} tajweed.madda_normal{color:var(--madda_normal)}
  tajweed.madda_permissible{color:var(--madda_permissible)} tajweed.madda_necessary{color:var(--madda_necessary)}
  tajweed.madda_obligatory{color:var(--madda_obligatory)} tajweed.qalaqah{color:var(--qalaqah)}
  tajweed.ikhfa{color:var(--ikhfa)} tajweed.ikhfa_shafawi{color:var(--ikhfa_shafawi)}
  tajweed.iqlab{color:var(--iqlab)} tajweed.idgham_ghunnah{color:var(--idgham_ghunnah)}
  tajweed.idgham_wo_ghunnah{color:var(--idgham_wo_ghunnah)} tajweed.idgham_shafawi{color:var(--idgham_shafawi)}
  tajweed.idgham_mutajanisayn{color:var(--idgham_mutajanisayn)} tajweed.idgham_mutaqaribayn{color:var(--idgham_mutaqaribayn)}
  tajweed.ghunnah{color:var(--ghunnah)}
</style>
</head>
<body>
<main>
  <p class="info">__MODE__<br>Halaman ini diperbarui otomatis tiap detik selama hafalan.py berjalan. Terakhir: __WAKTU__</p>
  __KONTEN__
  <section id="legenda">
    <h2>Arti warna huruf (hukum tajwid, dari teks mushaf)</h2>
    <ul>
      <li><span class="dot" style="background:var(--ham_wasl)"></span>Abu-abu: hamzah wasl, lam syamsiyah, huruf tidak dibaca</li>
      <li><span class="dot" style="background:var(--madda_normal)"></span>Biru muda: mad thabi'i (2 harakat)</li>
      <li><span class="dot" style="background:var(--madda_permissible)"></span>Biru: mad jaiz (2, 4, atau 6 harakat)</li>
      <li><span class="dot" style="background:var(--madda_obligatory)"></span>Biru tua: mad wajib (4-5 harakat)</li>
      <li><span class="dot" style="background:var(--madda_necessary)"></span>Biru paling tua: mad lazim (6 harakat)</li>
      <li><span class="dot" style="background:var(--qalaqah)"></span>Merah: qalqalah</li>
      <li><span class="dot" style="background:var(--ghunnah)"></span>Oranye: ghunnah</li>
      <li><span class="dot" style="background:var(--ikhfa)"></span>Ungu: ikhfa'</li>
      <li><span class="dot" style="background:var(--iqlab)"></span>Biru langit: iqlab</li>
      <li><span class="dot" style="background:var(--idgham_ghunnah)"></span>Hijau: idgham</li>
    </ul>
    <h2>Arti penanda hasil bacaan</h2>
    <ul>
      <li><span class="sw" style="background:rgba(220,38,38,.35)"></span>Latar merah: kata salah (kata kecil di sebelahnya = yang terdengar)</li>
      <li><span class="sw" style="background:rgba(245,158,11,.35)"></span>Latar kuning: kata terlewat</li>
      <li><span class="sw" style="border-bottom:2px dotted var(--warn)"></span>Garis titik: terdengar mirip tapi kurang yakin (tidak dihitung salah)</li>
      <li><span class="sw" style="background:var(--line)"></span>Abu-abu kecil: kata terdengar yang tidak ada di ayat</li>
    </ul>
  </section>
</main>
<script>window.scrollTo(0, document.body.scrollHeight);</script>
</body>
</html>
"""


def tulis_html():
    konten = "".join(blok_ke_html(b) for b in BLOK) or \
        '<p class="kosong">Bacaan akan muncul di sini. Mulai membaca.</p>'
    t = S["target"]
    mode = ("Mode hafalan target: %s sampai %s" % (VKEYS[t[0]], VKEYS[t[1]])) if t else \
        "Mode bebas: ayat dikenali otomatis dari bacaanmu"
    isi = (TEMPLATE.replace("__KONTEN__", konten).replace("__MODE__", mode)
           .replace("__WAKTU__", time.strftime("%H:%M:%S")))
    tmp = HTML_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(isi)
    os.replace(tmp, HTML_PATH)


def catat(notif):
    with open(HASIL_PATH, "a", encoding="utf-8") as f:
        for n in notif:
            if n[0] in ("benar", "salah"):
                b = n[1]
                teks = " ".join(TEKS[x["k"]] for x in b["kata"] if x["k"] is not None)
                f.write("[%s] %s : %s\n" % (n[0].upper(), VKEYS[b["v"]], teks))
                if n[0] == "salah":
                    f.write("        kata bermasalah: %s\n" % "، ".join(TEKS[k] for k in b["masalah"]))
            else:
                f.write(n[1] + "\n")


# ============================================================
#  Mic -> Deepgram -> penilaian
# ============================================================
def pilih_target():
    print("Pilih mode:")
    print("  - UNTUK TES HAFALAN (disarankan): ketik target, contoh  112   atau   1   atau   2:255   atau   112:1-3")
    print("    Bacaan yang salah pasti dinilai karena program tahu apa yang seharusnya kamu baca.")
    print("  - Langsung tekan Enter = mode BEBAS (ayat dikenali otomatis, penilaian salah kurang tegas)")
    while True:
        t = input("Target: ").strip()
        if not t:
            return None
        r = parse_target(t)
        if r:
            return r
        print("Format tidak dikenali atau ayat tidak ditemukan. Coba lagi.")


async def main():
    import websockets
    import sounddevice as sd
    import arabic_reshaper
    from bidi.algorithm import get_display

    sys.stdout.reconfigure(encoding="utf-8")

    def tampil(teks):
        return get_display(arabic_reshaper.reshape(teks))

    if API_KEY.startswith("ISI_API_KEY"):
        sys.exit("Buka hafalan.py, lalu tempel API key Deepgram barumu pada baris API_KEY di bagian atas.")

    print("Memuat data Al-Qur'an...")
    bangun_indeks(pastikan_quran())
    print(f"Siap: {len(W)} kata Al-Qur'an dimuat.\n")

    reset_state(pilih_target())
    tulis_html()
    webbrowser.open("file:///" + HTML_PATH.replace("\\", "/"))
    print("\nHalaman hasil dibuka di browser (hasil.html).")

    url = ("wss://api.deepgram.com/v1/listen?model=nova-3&language=ar&encoding=linear16"
           f"&sample_rate={SAMPLE_RATE}&channels=1&interim_results=true&endpointing={ENDPOINTING_MS}")

    async with websockets.connect(url, additional_headers={"Authorization": f"Token {API_KEY}"}) as ws:
        print("Terhubung ke Deepgram. Mulai membaca... (Ctrl+C untuk berhenti)\n")

        loop = asyncio.get_running_loop()
        antrian = asyncio.Queue()

        def audio_callback(indata, frames, time_info, status):
            if status:
                print(f"\nAUDIO: {status}")
            loop.call_soon_threadsafe(antrian.put_nowait, bytes(indata))

        async def kirim_audio():
            with sd.RawInputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                   blocksize=800, device=DEVICE, callback=audio_callback):
                while True:
                    await ws.send(await antrian.get())

        async def terima_transkrip():
            async for pesan in ws:
                d = json.loads(pesan)
                if d.get("type") != "Results":
                    continue
                alts = d.get("channel", {}).get("alternatives", [])
                mentah = alts[0].get("transcript", "").strip() if alts else ""
                if not mentah:
                    continue
                if not d.get("is_final"):
                    print(f"\r[DENGAR]  {tampil(mentah):<80}", end="", flush=True)
                    continue

                print(f"\r[FINAL]   {tampil(mentah):<80}", flush=True)
                notif = proses_segmen(normalisasi(mentah).split())
                tulis_html()
                catat(notif)
                for n in notif:
                    if n[0] == "benar":
                        print(f"[BENAR] Ayat {VKEYS[n[1]['v']]}")
                    elif n[0] == "salah":
                        b = n[1]
                        kata = " ، ".join(W[k] for k in b["masalah"])
                        print(f"[SALAH] Ayat {VKEYS[b['v']]}: {len(b['masalah'])} kata bermasalah: {tampil(kata)}")
                        print("        " + ("Ulangi ayat ini dari awal." if ULANGI_OTOMATIS else "Lanjut."))
                        if winsound and BUNYI_PERINGATAN:
                            await asyncio.to_thread(winsound.Beep, 700, 300)
                    elif n[0] == "selesai":
                        print(f"[SELESAI] {n[1]}")

        await asyncio.gather(kirim_audio(), terima_transkrip())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBerhenti.")
    except Exception as e:
        print(f"\nERROR: {e}")
