import os
import sys
import re
import json
import time
import asyncio
import urllib.request
import urllib.error
import webbrowser
from functools import lru_cache

# ============================================================
#  PENGATURAN: tempel API key Deepgram BARU kamu di sini
# ============================================================
API_KEY = os.environ.get("DEEPGRAM_API_KEY") or "6583050a882fe03f3a885048cef955c6c3069f68"
DEVICE = 1            # nomor mic (lihat dengan: py -m sounddevice)
SAMPLE_RATE = 16000

AMBANG_LOCK = 0.75    # kemiripan minimal untuk mengenali posisi bacaan di Al-Qur'an
AMBANG_KATA = 0.65    # kemiripan minimal per kata saat mengikuti bacaan
JENDELA = 3           # toleransi melompati kata
GAGAL_MAKS = 4        # kata beruntun tidak cocok sebelum posisi dicari ulang
KATA_CARI = 6         # jumlah kata terakhir untuk mencari posisi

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
#  Inti: mencocokkan transkrip ke Al-Qur'an
# ============================================================
def normalisasi(t):
    t = re.sub("[\u0671\u0672\u0673\u0622\u0623\u0625]", "\u0627", t)
    t = re.sub("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]", "", t)
    t = t.replace("\u0640", "").replace("\u0649", "\u064A").replace("\u0629", "\u0647")
    t = re.sub("[^\u0621-\u064A\\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


@lru_cache(maxsize=None)
def mirip(a, b):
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


ANGKA = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

W = []        # kata ternormalisasi, seluruh mushaf berurutan
TEKS = []     # kata yang sama lengkap dengan harakat (teks polos)
HTMLW = []    # kata yang sama lengkap dengan harakat dan tag warna tajwid
VKEY = []     # kunci ayat tiap kata, misalnya "112:1"
AKHIR = []    # nomor ayat bila kata itu penutup ayat, selain itu None


def bangun_indeks(verses):
    for lst in (W, TEKS, HTMLW, VKEY, AKHIR):
        lst.clear()
    for v in verses:
        html = v["text_uthmani_tajweed"]
        # spasi di luar tag = pemisah kata (spasi di dalam tag tidak ikut)
        bagian = re.sub(r" (?![^<]*>)", "\x01", html).split("\x01")
        mulai = len(W)
        for b in bagian:
            if "class=end" in b:
                continue
            polos = re.sub(r"<[^>]*>", "", b)
            n = normalisasi(polos)
            if n:
                W.append(n); TEKS.append(polos); HTMLW.append(b)
                VKEY.append(v["verse_key"]); AKHIR.append(None)
        if len(W) > mulai:
            AKHIR[-1] = v["verse_key"].split(":")[1].translate(ANGKA)


def cari_global(ws):
    K = len(ws)
    terbaik, posisi = 0.0, -1
    for p in range(len(W) - K + 1):
        s = mirip(ws[0], W[p])
        if s < 0.5:
            continue
        cocok = True
        for i in range(1, K):
            r = mirip(ws[i], W[p + i])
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


state = {"lock": None, "pending": [], "gagal": 0}


def reset_state():
    state.update(lock=None, pending=[], gagal=0)


def langkah(teks):
    """Mengembalikan daftar aksi: ('q', i) kata Qur'an ke-i, ('r', kata) kata tak dikenali, ('pisah',)"""
    aksi = []
    for w in normalisasi(teks).split():
        if state["lock"] is not None:
            terbaik, skor = -1, 0.0
            lock = state["lock"]
            for j in range(lock + 1, min(lock + JENDELA, len(W) - 1) + 1):
                r = mirip(w, W[j])
                if r > skor:
                    skor, terbaik = r, j
            if terbaik >= 0 and skor >= AMBANG_KATA:
                state["lock"] = terbaik; state["gagal"] = 0
                aksi.append(("q", terbaik))
            else:
                aksi.append(("r", w))
                state["gagal"] += 1
                if state["gagal"] >= GAGAL_MAKS:
                    state.update(lock=None, pending=[], gagal=0)
        else:
            state["pending"].append(w)
            pend = state["pending"]
            if len(pend) >= 3:
                p, K = -1, min(len(pend), KATA_CARI)
                while K >= 3 and p < 0:
                    p = cari_global(pend[-K:])
                    if p < 0:
                        K -= 1
                if p >= 0:
                    aksi.append(("pisah",))
                    for x in pend[:len(pend) - K]:
                        aksi.append(("r", x))
                    for i in range(K):
                        aksi.append(("q", p + i))
                    state.update(lock=p + K - 1, pending=[], gagal=0)
                    continue
            if len(pend) > 12:
                aksi.append(("r", pend.pop(0)))
    return aksi


def susun_teks(aksi):
    """Ubah aksi menjadi satu baris teks Arab berharakat (untuk hasil.txt)."""
    bagian = []
    for a in aksi:
        if a[0] == "q":
            bagian.append(TEKS[a[1]])
            if AKHIR[a[1]]:
                bagian.append("\uFD3F" + AKHIR[a[1]] + "\uFD3E")
        elif a[0] == "r":
            bagian.append("[" + a[1] + "]")
    return " ".join(bagian)


def aksi_ke_html(aksi):
    """Ubah aksi menjadi potongan HTML (harakat + warna tajwid)."""
    out = []
    for a in aksi:
        if a[0] == "pisah":
            out.append('<span class="pisah"></span>')
        elif a[0] == "r":
            out.append('<span class="tak">' + a[1] + "</span> ")
        elif a[0] == "q":
            out.append(HTMLW[a[1]] + " ")
            if AKHIR[a[1]]:
                out.append('<span class="end">\uFD3F' + AKHIR[a[1]] + "\uFD3E</span> ")
    return "".join(out)


def info_ayat(aksi):
    """Teks latin singkat: ayat mana yang dikenali (mis. 112:1 - 112:2)."""
    kunci = [VKEY[a[1]] for a in aksi if a[0] == "q"]
    if not kunci:
        return ""
    n = sum(1 for a in aksi if a[0] == "q")
    return f"{kunci[0]}" + (f" sampai {kunci[-1]}" if kunci[-1] != kunci[0] else "") + f" ({n} kata)"


TEMPLATE = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="1">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hasil Transkripsi Hafalan</title>
<link href="https://fonts.googleapis.com/css2?family=Amiri+Quran&display=swap" rel="stylesheet">
<style>
  :root { --bg:#fbfaf7; --ink:#1b1b1b; --muted:#777; --line:#dcd8cf; --marker:#8a6d2b;
    --ham_wasl:#8c8c8c; --laam_shamsiyah:#8c8c8c; --slnt:#8c8c8c; --madda_normal:#537fff;
    --madda_permissible:#4050ff; --madda_necessary:#000ebc; --madda_obligatory:#2144c1; --qalaqah:#dd0008;
    --ikhfa:#d500b7; --ikhfa_shafawi:#d500b7; --iqlab:#26bffd; --idgham_ghunnah:#169200;
    --idgham_wo_ghunnah:#169200; --idgham_shafawi:#58b800; --idgham_mutajanisayn:#a1a1a1;
    --idgham_mutaqaribayn:#a1a1a1; --ghunnah:#ff7e1e; }
  @media (prefers-color-scheme: dark) { :root { --bg:#15161a; --ink:#ecebe6; --muted:#9a9a9a;
    --line:#33353b; --marker:#d4b25f; --ham_wasl:#a8a8a8; --laam_shamsiyah:#a8a8a8; --slnt:#a8a8a8;
    --madda_normal:#7f9fff; --madda_permissible:#7a86ff; --madda_necessary:#6a78ff;
    --madda_obligatory:#6f8cf0; --qalaqah:#ff5a60; --ikhfa:#f04fd6; --ikhfa_shafawi:#f04fd6;
    --ghunnah:#ff9a4d; } }
  body { margin:0; background:var(--bg); color:var(--ink); font-family:system-ui,"Segoe UI",sans-serif; }
  main { max-width:52rem; margin:0 auto; padding:1.5rem 1.25rem 3rem; }
  .info { direction:ltr; color:var(--muted); font-size:.9rem; margin:0 0 1rem; }
  #hasil { font-family:"Amiri Quran","KFGQPC Uthmanic Hafs","Traditional Arabic","Scheherazade New",serif;
    font-size:2.2rem; line-height:2.6; text-align:justify; padding:1rem 0; border-block:1px solid var(--line); }
  .end { color:var(--marker); font-size:.8em; margin-inline:.15em; }
  .tak { color:var(--muted); font-size:.7em; }
  .pisah { display:block; height:.5rem; }
  .kosong { direction:ltr; color:var(--muted); font-family:system-ui,sans-serif; font-size:1rem; }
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
  <p class="info">Halaman ini diperbarui otomatis setiap detik selama hafalan.py berjalan. Terakhir: __WAKTU__</p>
  <section id="hasil">__KONTEN__</section>
</main>
<script>window.scrollTo(0, document.body.scrollHeight);</script>
</body>
</html>
"""

html_bagian = []


def tulis_html():
    konten = "".join(html_bagian) or '<span class="kosong">Bacaan akan muncul di sini. Mulai membaca.</span>'
    isi = TEMPLATE.replace("__KONTEN__", konten).replace("__WAKTU__", time.strftime("%H:%M:%S"))
    tmp = HTML_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(isi)
    os.replace(tmp, HTML_PATH)


# ============================================================
#  Mic -> Deepgram -> tampil di terminal + simpan hasil.txt
# ============================================================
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
    tulis_html()
    webbrowser.open("file:///" + HTML_PATH.replace("\\", "/"))
    print("Halaman hasil dibuka di browser (hasil.html). Lihat bacaan berharakat di sana.")

    url = ("wss://api.deepgram.com/v1/listen?model=nova-3&language=ar&encoding=linear16"
           f"&sample_rate={SAMPLE_RATE}&channels=1&interim_results=true")

    async with websockets.connect(url, additional_headers={"Authorization": f"Token {API_KEY}"}) as ws:
        print("Terhubung ke Deepgram.")
        print("Mulai membaca... (Ctrl+C untuk berhenti)")
        print(f"Teks hasil juga disimpan ke: {HASIL_PATH}\n")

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

                if d.get("is_final"):
                    aksi = langkah(mentah)
                    baris = susun_teks(aksi)
                    if baris:
                        html_bagian.append(aksi_ke_html(aksi))
                        tulis_html()
                        with open(HASIL_PATH, "a", encoding="utf-8") as f:
                            f.write(baris + "\n")
                    ayat = info_ayat(aksi)
                    if ayat:
                        print(f"\r[AYAT] {ayat:<90}", flush=True)
                    else:
                        print(f"\r[MENUNGGU] terdengar: {tampil(mentah):<80}", flush=True)
                else:
                    print(f"\r[DENGAR]  {tampil(mentah):<80}", end="", flush=True)

        await asyncio.gather(kirim_audio(), terima_transkrip())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBerhenti.")
    except Exception as e:
        print(f"\nERROR: {e}")
