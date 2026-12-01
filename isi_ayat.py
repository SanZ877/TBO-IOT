import sqlite3
import re

# Membuka database
conn = sqlite3.connect("quran.db")
cursor = conn.cursor()

# Fungsi menghilangkan harakat untuk teks normalisasi
def normalisasi(teks):
    teks = re.sub(r'[\u064B-\u065F\u0670\u0640]', '', teks)
    return teks

# Data ayat Al-Qur'an
data_ayat = [
    # Surah Al-Ikhlas (112)
    (112, 1, "قُلْ هُوَ اللَّهُ أَحَدٌ"),
    (112, 2, "اللَّهُ الصَّمَدُ"),
    (112, 3, "لَمْ يَلِدْ وَلَمْ يُولَدْ"),
    (112, 4, "وَلَمْ يَكُن لَّهُ كُفُوًا أَحَدٌ"),

    # Surah Al-Falaq (113)
    (113, 1, "قُلْ أَعُوذُ بِرَبِّ الْفَلَقِ"),
    (113, 2, "مِن شَرِّ مَا خَلَقَ"),
    (113, 3, "وَمِن شَرِّ غَاسِقٍ إِذَا وَقَبَ"),
    (113, 4, "وَمِن شَرِّ النَّفَّاثَاتِ فِي الْعُقَدِ"),
    (113, 5, "وَمِن شَرِّ حَاسِدٍ إِذَا حَسَدَ"),

    # Surah An-Nas (114)
    (114, 1, "قُلْ أَعُوذُ بِرَبِّ النَّاسِ"),
    (114, 2, "مَلِكِ النَّاسِ"),
    (114, 3, "إِلَٰهِ النَّاسِ"),
    (114, 4, "مِن شَرِّ الْوَسْوَاسِ الْخَنَّاسِ"),
    (114, 5, "الَّذِي يُوَسْوِسُ فِي صُدُورِ النَّاسِ"),
    (114, 6, "مِنَ الْجِنَّةِ وَالنَّاسِ")
]

# Memasukkan data ke tabel ayat
for nomor_surah, nomor_ayat, teks_arab in data_ayat:
    teks_normal = normalisasi(teks_arab)

    cursor.execute("""
        INSERT OR IGNORE INTO ayat
        (nomor_surah, nomor_ayat, teks_arab, teks_normalisasi)
        VALUES (?, ?, ?, ?)
    """, (nomor_surah, nomor_ayat, teks_arab, teks_normal))

conn.commit()

# Mengecek jumlah data ayat
cursor.execute("SELECT COUNT(*) FROM ayat")
jumlah = cursor.fetchone()[0]

print("Data ayat berhasil dimasukkan!")
print("Total ayat dalam database:", jumlah)

conn.close()
