
import sqlite3

conn = sqlite3.connect("quran.db")
cursor = conn.cursor()

# Mengecek tabel
print("Daftar tabel:")
cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
print(cursor.fetchall())

# Mengecek data surah
print("\nData surah:")
cursor.execute("SELECT * FROM surah")
for data in cursor.fetchall():
    print(data)

# Mengecek data ayat
print("\nData ayat:")
cursor.execute("""
SELECT nomor_surah, nomor_ayat, teks_arab, teks_normalisasi
FROM ayat
ORDER BY nomor_surah, nomor_ayat
""")

for data in cursor.fetchall():
    print(data)

conn.close()
