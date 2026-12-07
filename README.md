# Kompres Berkas

Aplikasi kompresi berkas dengan GUI, dibuat dengan Python. Algoritmanya ditulis sendiri tanpa library kompresi: **RLE**, **Huffman**, dan **LZ77**.

## Download

**Windows (langsung pakai, tanpa install Python):**
[Repository GitHub](https://github.com/Ferdi0608/kompresi-berkas)

Klik dua kali file yang sudah diunduh untuk membuka aplikasinya. Jika muncul peringatan Windows SmartScreen, klik **More info**, lalu **Run anyway**. Peringatan ini muncul karena aplikasinya belum bertanda tangan digital.

Pengguna Mac/Linux atau yang ingin menjalankan dari kode sumber: lihat bagian "Cara menjalankan" di bawah.

## Fitur

- Kompres satu file, satu folder, atau banyak file dan folder sekaligus
- Dekompres dengan verifikasi CRC32 (hasil kembali 100% sama dengan aslinya)
- Perbandingan ketiga algoritma: ukuran asli, ukuran hasil, rasio kompresi (%), dan waktu
- Arsip dengan password (PBKDF2-SHA256, stream cipher SHA-256, dan HMAC)
- Buka arsip tanpa mengekstrak, lalu tambah, hapus, ekstrak sebagian, uji integritas, dan lihat isi file
- Mode GUI (Tkinter) dan mode baris perintah (CLI)

## Cara menjalankan

1. Install [Python](https://www.python.org/downloads/) 3.8 atau lebih baru. Saat install, centang **Add python.exe to PATH**.
2. Download `kompresi_berkas.py` dari repository ini.
3. Jalankan:

```
python kompresi_berkas.py
```

Tidak perlu install library tambahan. Tkinter sudah ikut terpasang bersama Python dari python.org.

## Mode baris perintah

```
python kompresi_berkas.py c <file/folder...> <rle|huffman|lz77> [-p password]
python kompresi_berkas.py d <arsip> [-p password]    # ekstrak
python kompresi_berkas.py l <arsip> [-p password]    # daftar isi
python kompresi_berkas.py t <arsip> [-p password]    # uji integritas
```

## Algoritma

| Algoritma | Cara kerja | Cocok untuk |
|---|---|---|
| RLE | Deretan byte yang sama diganti `jumlah + byte` | Data dengan banyak pengulangan |
| Huffman | Byte yang sering muncul diberi kode bit pendek | Teks |
| LZ77 | Potongan data yang pernah muncul diganti referensi (jarak, panjang) | Teks, kode program, dokumen |

File yang sudah terkompres (JPG, PNG, MP3, MP4, ZIP, PDF) sulit dikecilkan lagi, sehingga ukurannya bisa tetap atau bertambah.

## Catatan

- Berkas hasil kompresi (`.rle`, `.huff`, `.lz77`) hanya bisa dibuka dengan aplikasi ini.
- Fitur password dibuat untuk keperluan belajar. Jangan dipakai untuk melindungi data yang benar-benar rahasia. Jika password hilang, arsip tidak bisa dibuka.
