import json
import time
import urllib.request
import urllib.error

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json",
}


def ambil_halaman(surah, halaman):
    url = (
        "https://api.quran.com/api/v4/quran/verses/uthmani_tajweed"
        f"?chapter_number={surah}&per_page=300&page={halaman}"
    )
    for percobaan in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  coba lagi ({percobaan + 1}/3): {e}")
            time.sleep(2)
    raise SystemExit(f"Gagal mengambil surah {surah}. Cek koneksi internet lalu jalankan ulang.")


def ambil_surah(surah):
    hasil, halaman = {}, 1
    while True:
        data = ambil_halaman(surah, halaman)
        for v in data["verses"]:
            hasil[v["verse_key"]] = v["text_uthmani_tajweed"]
        nxt = (data.get("pagination") or {}).get("next_page")
        if not nxt:
            break
        halaman = nxt
        time.sleep(0.3)
    return hasil


if __name__ == "__main__":
    semua = []
    for n in range(1, 115):
        ayat = ambil_surah(n)
        for kunci, teks in ayat.items():
            semua.append({"verse_key": kunci, "text_uthmani_tajweed": teks})
        print(f"Surah {n}/114 selesai ({len(ayat)} ayat)")
        time.sleep(0.3)

    with open("quran.json", "w", encoding="utf-8") as f:
        json.dump(semua, f, ensure_ascii=False)
    print(f"Selesai: {len(semua)} ayat tersimpan di quran.json (seharusnya 6236)")