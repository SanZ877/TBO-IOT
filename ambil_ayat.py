import json
import urllib.request
import urllib.error

def ambil_surah(nomor_surah: int):
    url = f"https://api.quran.com/api/v4/quran/verses/uthmani_tajweed?chapter_number={nomor_surah}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req) as r:
        data = json.load(r)
    return data["verses"]

if __name__ == "__main__":
    try:
        ayat = ambil_surah(1)  # Al-Fatihah
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.reason}")
        print(e.read().decode("utf-8", errors="ignore")[:500])
        raise SystemExit(1)

    for a in ayat:
        print(a["verse_key"], a["text_uthmani_tajweed"])
        print()

    with open("surah_1.json", "w", encoding="utf-8") as f:
        json.dump(ayat, f, ensure_ascii=False, indent=2)
    print("Tersimpan: surah_1.json")