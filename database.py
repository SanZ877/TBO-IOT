import sqlite3

# Membuat atau membuka database
conn = sqlite3.connect("quran.db")
cursor = conn.cursor()

# Mengaktifkan relasi antar tabel
cursor.execute("PRAGMA foreign_keys = ON")

# Tabel informasi surah
cursor.execute("""
CREATE TABLE IF NOT EXISTS surah (
    nomor_surah INTEGER PRIMARY KEY,
    nama_surah TEXT NOT NULL,
    jumlah_ayat INTEGER NOT NULL
)
""")

# Tabel teks acuan ayat
cursor.execute("""
CREATE TABLE IF NOT EXISTS ayat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nomor_surah INTEGER NOT NULL,
    nomor_ayat INTEGER NOT NULL,
    teks_arab TEXT NOT NULL,
    teks_normalisasi TEXT NOT NULL,
    
    FOREIGN KEY (nomor_surah)
    REFERENCES surah(nomor_surah),

    UNIQUE(nomor_surah, nomor_ayat)
)
""")

# Memasukkan data tiga surah
data_surah = [
    (112, "Al-Ikhlas", 4),
    (113, "Al-Falaq", 5),
    (114, "An-Nas", 6)
]

cursor.executemany("""
INSERT OR IGNORE INTO surah
(nomor_surah, nama_surah, jumlah_ayat)
VALUES (?, ?, ?)
""", data_surah)

conn.commit()
conn.close()

print("Database berhasil dibuat!")
print("Tabel surah dan ayat sudah tersedia.")
