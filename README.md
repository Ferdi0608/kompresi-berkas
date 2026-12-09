# Dokumentasi Aplikasi Kompres Berkas

**RLE, Huffman, dan LZ77: dari persiapan lingkungan sampai rilis di GitHub**

[**Buka repository GitHub**](https://github.com/Ferdi0608/kompresi-berkas)

| Keterangan | Isi |
|---|---|
| Penyusun | Ferdiansyah Zain, Teknik Informatika, Universitas Pamulang |
| NIM | 251011402204 |
| Rilis terbaru | v1.1 |
| Tanggal | 6 Desember 2026 |

## Daftar Isi

- [1. Ringkasan Proyek](#1-ringkasan-proyek)
- [2. Analisis Ketentuan Tugas](#2-analisis-ketentuan-tugas)
- [3. Persiapan Lingkungan: VS Code dan Python](#3-persiapan-lingkungan-vs-code-dan-python)
- [4. Perancangan Aplikasi](#4-perancangan-aplikasi)
- [5. Tahapan Pengembangan](#5-tahapan-pengembangan)
- [6. Pengujian](#6-pengujian)
- [7. Publikasi ke GitHub](#7-publikasi-ke-github)
- [8. Kendala dan Solusi](#8-kendala-dan-solusi)
- [9. Struktur Repository](#9-struktur-repository)
- [10. Cara Pemakaian Singkat](#10-cara-pemakaian-singkat)
- [11. Batasan dan Pengembangan Lanjutan](#11-batasan-dan-pengembangan-lanjutan)

## 1. Ringkasan Proyek

**Kompres Berkas** adalah aplikasi desktop untuk Windows yang dibuat dengan Python dan Tkinter. Tiga algoritma kompresinya, yaitu **RLE**, **Huffman**, dan **LZ77**, ditulis sendiri tanpa memakai library kompresi. Seluruh aplikasi berada dalam satu file, `kompresi_berkas.py`, dan tidak membutuhkan library tambahan.

Dokumen ini mencatat seluruh proses dari awal: memperbaiki lingkungan VS Code dan Python, merancang dan membangun aplikasi, mengujinya, sampai mempublikasikannya di GitHub sehingga orang lain bisa mengunduh dan langsung menjalankannya.

| Keterangan | Isi |
|---|---|
| Penyusun | Ferdiansyah Zain, Teknik Informatika, Universitas Pamulang |
| NIM | 251011402204 |
| Bahasa dan GUI | Python dan Tkinter (bawaan Python) |
| Repository | https://github.com/Ferdi0608/kompresi-berkas |
| Rilis terbaru | v1.1 |

## 2. Analisis Ketentuan Tugas

Ketentuan berasal dari file `TUGAS_PROJECT.pdf`, bagian **Aplikasi 2: Aplikasi Kompresi Berkas**. Konsepnya adalah aplikasi seperti WinRAR atau 7-Zip versi mini yang algoritmanya dibuat sendiri dan bisa mengompres file asli di Windows.

| Fitur wajib | Penerapan di aplikasi |
|---|---|
| Kompres 1 file menjadi .kres / .huff / .rle | Hasil berekstensi `.rle`, `.huff`, atau `.lz77` sesuai algoritma. Dialog pemilihan juga menerima `.kres`. |
| Dekompres kembali 100% seperti file asli | Setiap berkas menyimpan CRC32. Jika data hasil dekompres tidak identik, aplikasi menolak dan menampilkan error. |
| Pilih algoritma RLE, Huffman, LZ77 | Dipilih lewat tombol algoritma di halaman Kompres, lengkap dengan penjelasan cara kerjanya. |
| Tampilkan ukuran asli, ukuran hasil, rasio (%), dan waktu | Ditampilkan sebagai empat kotak hasil, tabel riwayat, dan grafik perbandingan. |
| Kompres folder (banyak file sekaligus) | Seluruh isi folder, termasuk subfolder dan folder kosong, dikemas dalam satu arsip. |
| Mode GUI | Antarmuka Tkinter, ditambah mode baris perintah (CLI). |

#### Fitur tambahan di luar ketentuan

- Arsip berisi banyak file dan folder sekaligus, dengan pilihan **password**.
- Membuka arsip tanpa mengekstrak, lalu **tambah**, **hapus**, **ekstrak sebagian**, **uji integritas**, dan **lihat isi file**.
- Tombol **Bandingkan Semua Algoritma** dengan grafik batang dan penanda hasil terkecil.
- Riwayat operasi yang bisa disimpan ke CSV, layar loading, animasi, dan tab Panduan.

## 3. Persiapan Lingkungan: VS Code dan Python

Sebelum bisa membuat dan menjalankan aplikasi, ada tiga kendala di VS Code yang harus diselesaikan. Ketiganya dicatat di sini karena sering dialami pemula.

### 3.1 Ekstensi Python tidak bisa aktif

Gejala pertama: ekstensi Python menampilkan pesan **Cannot activate because ./out/client/extension not found**. Penyebabnya adalah instalasi ekstensi yang rusak atau tidak lengkap.

![Gambar 1. Pesan error pertama pada ekstensi Python di VS Code.](images/err_ext.png)

*Gambar 1. Pesan error pertama pada ekstensi Python di VS Code.*

Setelah mencoba uninstall dan install ulang, muncul gejala kedua: **Unable to read file ... package.json**. Artinya folder ekstensi `ms-python.python-...` ada, tetapi isinya tidak lengkap (kemungkinan unduhan terputus atau terblokir antivirus).

![Gambar 2. Error kedua: file package.json ekstensi tidak terbaca.](images/err_pkg.png)

*Gambar 2. Error kedua: file package.json ekstensi tidak terbaca.*

**Solusi yang dilakukan:**

1. Uninstall ekstensi Python, lalu tutup VS Code sepenuhnya.
2. Buka folder `%USERPROFILE%\.vscode\extensions` dan hapus folder yang diawali `ms-python.python-`, `ms-python.vscode-pylance-`, dan `ms-python.debugpy-`.
3. Buka VS Code lagi, tekan `Ctrl+Shift+X`, cari **Python** (publisher Microsoft, ada centang biru), lalu klik Install.
4. Reload jendela dengan `Ctrl+Shift+P`, ketik **Developer: Reload Window**.

![Gambar 3. Ekstensi Python (Microsoft) akhirnya terpasang dengan benar, tanpa pesan error.](images/foto02.jpg)

*Gambar 3. Ekstensi Python (Microsoft) akhirnya terpasang dengan benar, tanpa pesan error.*

### 3.2 Interpreter Python tidak muncul

Saat membuka **Python: Select Interpreter**, daftar interpreter kosong. Path interpreter sempat diketik langsung di Command Palette sehingga VS Code mencarinya sebagai perintah (hasilnya malah muncul "Close Other Windows"). Path yang diketik juga mengarah ke `WindowsApps\python.exe`, yang hanya berupa pintasan Microsoft Store dan bukan Python asli.

![Gambar 4. Path interpreter salah tempat: diketik di Command Palette.](images/err_palette.png)

*Gambar 4. Path interpreter salah tempat: diketik di Command Palette.*

> **Catatan:** Path interpreter hanya dimasukkan setelah memilih **Python: Select Interpreter**, lalu **Enter interpreter path...**.

### 3.3 Python ternyata belum terpasang

Pengecekan di terminal VS Code dengan perintah `python --version` menghasilkan pesan **Python was not found**. Itu menjelaskan mengapa daftar interpreter kosong.

![Gambar 5. Hasil `python --version` sebelum Python dipasang.](images/py_notfound.png)

*Gambar 5. Hasil `python --version` sebelum Python dipasang.*

**Solusi:** memasang Python dari **python.org/downloads**, dengan mencentang **Add python.exe to PATH** pada jendela pertama installer, lalu menutup dan membuka kembali VS Code supaya PATH terbaru terbaca.

![Gambar 6. Setelah dipasang, `python --version` menampilkan versi Python (3.15.2).](images/py_ok.png)

*Gambar 6. Setelah dipasang, `python --version` menampilkan versi Python (3.15.2).*

> **Catatan:** Pesan merah **UnauthorizedAccess** pada profil PowerShell di bagian atas terminal tidak berpengaruh pada Python. Jika mengganggu, jenis terminal bisa diganti ke Command Prompt.

### 3.4 Menjalankan aplikasi dari VS Code

- Buka folder proyek (misalnya `D:\kompresi`) lewat **File, Open Folder**.
- Klik tombol **Run Python File** di kanan atas editor, atau ketik di terminal: `python kompresi_berkas.py`.

## 4. Perancangan Aplikasi

### 4.1 Arsitektur

Aplikasi terdiri atas tiga lapisan dalam satu file:

- **Lapisan algoritma:** fungsi kompres dan dekompres untuk RLE, Huffman, dan LZ77.
- **Lapisan kontainer dan arsip:** format berkas, CRC32, enkripsi password, serta pengelolaan banyak entri (buat, buka, tambah, hapus, ekstrak, uji).
- **Lapisan antarmuka:** GUI Tkinter dan mode baris perintah. Proses kompresi dijalankan di thread terpisah supaya jendela tidak macet pada file besar.

### 4.2 Format berkas hasil kompresi

Setiap hasil kompresi diawali header. Header menyimpan algoritma yang dipakai, ukuran asli, CRC32, dan nama asli, sehingga berkas bisa dipulihkan tanpa pengguna perlu mengingat algoritmanya.

![Gambar 7. Struktur berkas hasil kompresi.](images/fig_format.png)

*Gambar 7. Struktur berkas hasil kompresi.*

| Bagian header | Fungsi |
|---|---|
| MAGIC `KRES` | Penanda bahwa berkas dibuat oleh aplikasi ini. |
| Algoritma | 1 = RLE, 2 = Huffman, 3 = LZ77. |
| Mode | 0 = satu file, 1 = banyak entri (folder atau gabungan). |
| Flag | Bit pertama menandai arsip terenkripsi. |
| Ukuran asli dan CRC32 | Dipakai untuk memastikan hasil dekompres identik 100%. |
| Salt dan tag | Hanya ada jika memakai password. |

### 4.3 Alur kerja

![Gambar 8. Alur kompres dan dekompres.](images/fig_alur.png)

*Gambar 8. Alur kompres dan dekompres.*

### 4.4 Penjelasan algoritma

#### RLE (Run-Length Encoding), varian PackBits

- Byte kontrol **kurang dari 128**: salin (c + 1) byte literal berikutnya.
- Byte kontrol **128 atau lebih**: ulangi satu byte berikutnya sebanyak (c - 128 + 2) kali.
- Hanya deretan **3 byte sama atau lebih** yang dikodekan sebagai pengulangan, sehingga data tanpa pola tidak membengkak dua kali lipat.
- Contoh: `AAAAAA` (6 kali) disimpan sebagai dua byte: kontrol 132 lalu `A`.

#### Huffman

- Menghitung frekuensi tiap byte (0 sampai 255), lalu membangun pohon Huffman dengan antrean prioritas (`heapq`).
- Byte yang sering muncul mendapat kode bit pendek, yang jarang muncul mendapat kode lebih panjang.
- Tabel frekuensi disimpan di payload (1 byte simbol dan 4 byte frekuensi) agar pohon bisa dibangun ulang dengan urutan yang sama saat dekompres.
- Bitstream dipadatkan menjadi byte. Saat dekompres, pohon ditelusuri bit demi bit.

#### LZ77 (varian LZSS)

- Mencari potongan data yang pernah muncul dalam **jendela 4096 byte** ke belakang, dengan panjang kecocokan 3 sampai 18 byte.
- Pencarian dipercepat dengan tabel hash berdasarkan 3 byte awal (maksimal 24 kandidat per kunci).
- Setiap 8 item didahului 1 byte flag (bit 1 = kecocokan, bit 0 = literal). Kecocokan disimpan dalam 2 byte: jarak (12 bit) dan panjang (4 bit).
- Saat dekompres, data disalin dari hasil yang sudah ditulis, termasuk kasus kecocokan yang saling tumpang tindih.

#### Rumus rasio kompresi

**Rasio (%) = (1 - ukuran hasil / ukuran asli) x 100.** Nilai positif berarti file mengecil, nilai negatif berarti file justru membesar.

### 4.5 Integritas dan keamanan

- **CRC32** diperiksa setiap kali berkas dibuka. Jika tidak cocok, aplikasi menolak hasilnya.
- **Password** (opsional) memakai PBKDF2-SHA256 untuk membentuk kunci, stream cipher berbasis SHA-256 untuk mengenkripsi, dan HMAC untuk mendeteksi password salah.
- **Perlindungan path:** saat ekstrak, entri dengan path berbahaya (misalnya `../`) ditolak supaya tidak menulis di luar folder tujuan.

> **Catatan:** Fitur password dibuat dari pustaka standar Python untuk keperluan belajar. Jangan dipakai untuk melindungi data yang benar-benar rahasia. Jika password lupa, arsip tidak bisa dibuka.

## 5. Tahapan Pengembangan

| Tahap | Hasil |
|---|---|
| 1. Versi awal | Tiga algoritma, GUI sederhana: pilih file atau folder, pilih algoritma, tabel hasil, dan mode CLI. |
| 2. Tampilan dan penjelasan | Alur tiga langkah, penjelasan tiap algoritma, kotak hasil, bar rasio, grafik perbandingan, riwayat dengan ekspor CSV, verifikasi otomatis, dan tab Panduan. |
| 3. Animasi | Animasi blok data masuk corong di header, angka berhitung naik, grafik batang tumbuh, dan konfeti saat selesai. |
| 4. Layar loading dan fitur arsip | Splash screen, arsip banyak file dan folder, password, tambah, hapus, ekstrak sebagian, uji, dan lihat isi file. |
| 5. Perombakan tampilan | Tema terang dengan banner gradasi, menu samping (Kompres, Arsip, Panduan), dan kotak tips. |
| 6. Publikasi | Repository GitHub, build otomatis `.exe` lewat GitHub Actions, dan rilis yang bisa diunduh langsung. |

### Tampilan versi awal yang dijalankan di laptop

![Gambar 9. Foto layar: aplikasi versi awal (v1.0, tema gelap) berhasil dijalankan.](images/foto16.jpg)

*Gambar 9. Foto layar: aplikasi versi awal (v1.0, tema gelap) berhasil dijalankan.*

### Hasil akhir: tampilan versi 1.1

Setelah `kompresi_berkas.py` di repository diganti dengan kode terbaru dan dirilis sebagai **v1.1**, file `.exe` memperlihatkan tampilan baru: tema terang, banner gradasi dengan animasi blok data, dan menu samping **Kompres**, **Arsip**, serta **Panduan**. Saat dibuka, aplikasi menampilkan layar loading terlebih dahulu.

![Gambar 10. Foto layar: hasil akhir, aplikasi v1.1 berjalan dari file .exe hasil build.](images/terbaru.jpg)

*Gambar 10. Foto layar: hasil akhir, aplikasi v1.1 berjalan dari file .exe hasil build.*

| Versi | Isi dan tampilan |
|---|---|
| v1.0 | Rilis pertama. File `.exe` dibuat dari kode awal: tema gelap biru, tab Kompresi dan Dekompresi serta Panduan. |
| v1.1 | Versi akhir (Latest). Kode terbaru: tema terang, banner gradasi, menu samping (Kompres, Arsip, Panduan), layar loading, serta arsip banyak file dengan password. |

### Fitur halaman utama pada versi terbaru

- **Kompres:** pilih file atau folder (Langkah 1), pilih algoritma (Langkah 2), lalu Kompres, Dekompres, atau Bandingkan Semua Algoritma (Langkah 3). Hasil tampil di empat kotak, bar rasio, grafik, dan riwayat.
- **Arsip:** Arsip Baru, Buka Arsip, Tambah, Ekstrak ke, Ekstrak Di Sini, Uji, Lihat, Hapus, dan Info. Isi arsip tampil sebagai daftar dengan nama, ukuran, tipe, tanggal, dan CRC32.
- **Panduan:** cara pakai, cara membaca hasil, dan alasan mengapa sebagian file tidak mengecil.

## 6. Pengujian

### 6.1 Pengujian fungsional

Pengujian dilakukan dengan skrip otomatis yang mengompres, mendekompres, lalu membandingkan isi hasilnya dengan file asli byte demi byte. Semua skenario berikut lolos:

- Satu file dengan ketiga algoritma, dengan dan tanpa password.
- File kosong dan file 1 byte.
- Folder berisi subfolder dan folder kosong (struktur kembali sama).
- Arsip berisi banyak file dan folder sekaligus.
- Tambah file ke arsip, hapus item dari arsip, dan ekstrak sebagian.
- Password salah ditolak, dan arsip terenkripsi tidak terbuka tanpa password.
- Arsip dengan path berbahaya (`../`) ditolak saat ekstrak.
- Penghapusan file asli setelah diarsipkan hanya terjadi jika diminta.

### 6.2 Perbandingan algoritma

Data uji dibuat sintetis agar hasilnya bisa diulang: teks dengan kata-kata berulang, file kode program Python, data dengan pengulangan panjang, dan data acak. Angka di bawah adalah ukuran payload (tanpa header sekitar 30 byte) dengan waktu rata-rata dari tiga kali percobaan.

| Data uji | Asli | RLE | Huffman | LZ77 |
|---|---|---|---|---|
| Teks berulang | 146.780 B | 147.927 B (-0,8%) | 75.088 B (48,8%) | 25.567 B (82,6%) |
| Kode program (.py) | 90.680 B | 77.529 B (14,5%) | 54.785 B (39,6%) | 36.230 B (60,0%) |
| Data berulang | 25.000 B | 393 B (98,4%) | 4.767 B (80,9%) | 2.958 B (88,2%) |
| Data acak | 50.000 B | 50.391 B (-0,8%) | 51.282 B (-2,6%) | 56.238 B (-12,5%) |

![Gambar 11. Perbandingan rasio kompresi tiga algoritma pada empat jenis data.](images/fig_benchmark.png)

*Gambar 11. Perbandingan rasio kompresi tiga algoritma pada empat jenis data.*

#### Analisis

- **LZ77** paling kecil untuk teks dan kode program karena memanfaatkan pengulangan potongan data.
- **RLE** unggul pada data dengan pengulangan byte yang sama secara panjang, tetapi nyaris tidak berguna untuk teks biasa.
- **Huffman** berada di tengah dan stabil, bagus untuk data dengan frekuensi byte yang tidak merata.
- Pada **data acak**, ketiganya gagal mengecilkan dan ukuran justru bertambah. Ini wajar karena data acak tidak punya pola. Hal yang sama terjadi pada file yang sudah terkompres seperti JPG, MP3, MP4, ZIP, dan PDF.

### 6.3 Hasil kompresi tidak bisa dibaca sebagai teks

Berkas hasil kompresi adalah data biner. Jika dibuka di Word atau Notepad, isinya tampil sebagai karakter acak. Itu normal dan bukan bug. Bagian yang terbaca (misalnya `KRES` dan nama file asli) adalah header. Untuk membuktikan hasilnya benar, berkas harus didekompres dengan aplikasi ini.

![Gambar 12. Berkas hasil kompresi dibuka di Word: tampil acak, karena memang data biner.](images/garbled.png)

*Gambar 12. Berkas hasil kompresi dibuka di Word: tampil acak, karena memang data biner.*

> **Catatan:** Berkas hasil kompresi tidak boleh diedit atau disimpan ulang lewat Word, karena akan merusak isinya.

## 7. Publikasi ke GitHub

Tujuannya: orang lain cukup membuka halaman repository GitHub, masuk ke Releases, mengunduh satu file `.exe` dari bagian Assets, lalu langsung bisa memakai aplikasi tanpa memasang Python.

![Gambar 13. Alur publikasi dari repository sampai file .exe tersedia untuk diunduh.](images/fig_github.png)

*Gambar 13. Alur publikasi dari repository sampai file .exe tersedia untuk diunduh.*

### 7.1 Membuat akun dan repository

1. Buka **github.com**, daftar, lalu verifikasi alamat email dengan kode yang dikirim GitHub.
2. Klik **+** di pojok kanan atas, pilih **New repository**.
3. Isi nama repository `kompresi-berkas`, pilih **Public**, dan jangan mencentang "Add a README". Klik **Create repository**.

### 7.2 Mengunggah file proyek

1. Di halaman repository, klik link **uploading an existing file**.
2. Seret `kompresi_berkas.py`, `README.md`, dan `.gitignore` ke halaman tersebut.
3. Klik **Commit changes**.

### 7.3 Membuat workflow build otomatis

Supaya file `.exe` tidak perlu dibuat manual di laptop, dibuat workflow GitHub Actions. Caranya: **Add file, Create new file**, ketik nama `.github/workflows/build.yml` (tanda `/` otomatis membuat folder), tempel isi workflow, lalu **Commit changes**.

![Gambar 14. Foto layar: menyimpan build.yml dengan Commit changes di branch main.](images/foto08.jpg)

*Gambar 14. Foto layar: menyimpan build.yml dengan Commit changes di branch main.*

Isi workflow:

```
name: Build Windows EXE

on:
  release:
    types: [published]
  workflow_dispatch:
    inputs:
      tag:
        description: "Tag release tujuan (contoh: v1.0)"
        required: true
        default: "v1.0"

permissions:
  contents: write

jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install PyInstaller
        run: pip install pyinstaller

      - name: Build EXE
        run: pyinstaller --onefile --windowed --name KompresBerkas kompresi_berkas.py

      - name: Simpan sebagai artifact (cadangan)
        uses: actions/upload-artifact@v4
        with:
          name: KompresBerkas-windows
          path: dist/KompresBerkas.exe

      - name: Lampirkan ke Release
        uses: softprops/action-gh-release@v2
        with:
          tag_name: ${{ github.event.release.tag_name || github.event.inputs.tag }}
          files: dist/KompresBerkas.exe
```

- `on: release` membuat build berjalan otomatis setiap Release dipublikasikan.
- `workflow_dispatch` membuat build juga bisa dijalankan manual dari tab Actions dengan memasukkan nama tag.
- PyInstaller dengan opsi `--onefile --windowed` menghasilkan satu file `.exe` tanpa jendela konsol.
- Langkah terakhir melampirkan `KompresBerkas.exe` ke Release sebagai asset.

### 7.4 Membuat Release

Menu **Releases** tidak ada di deretan tab atas. Letaknya di kolom kanan halaman Code, atau bisa dibuka langsung lewat alamat `github.com/Ferdi0608/kompresi-berkas/releases/new`.

1. Pada kolom Tag, ketik `v1.0` lalu pilih **Create new tag** saat publish.
2. Isi judul rilis, deskripsi boleh singkat.
3. Klik **Publish release**.

![Gambar 15. Foto layar: halaman New release.](images/foto10.jpg)

*Gambar 15. Foto layar: halaman New release.*

![Gambar 16. Foto layar: tombol Publish release.](images/foto11.jpg)

*Gambar 16. Foto layar: tombol Publish release.*

### 7.5 Menunggu build selesai

Segera setelah Release dipublikasikan, Assets baru berisi **Source code (zip dan tar.gz)** yang dibuat GitHub otomatis. File `.exe` belum ada karena build masih berjalan.

![Gambar 17. Release v1.0 sesaat setelah dipublikasikan: baru ada Source code.](images/rel_v10.png)

*Gambar 17. Release v1.0 sesaat setelah dipublikasikan: baru ada Source code.*

Di tab **Actions**, proses **Build Windows EXE** berjalan dan selesai dengan centang hijau dalam sekitar 41 detik.

![Gambar 18. Build Windows EXE #1 berhasil.](images/actions_ok.png)

*Gambar 18. Build Windows EXE #1 berhasil.*

Setelah refresh halaman Release, file **KompresBerkas.exe** muncul di Assets.

![Gambar 19. Foto layar: KompresBerkas.exe sudah ada di Assets Release v1.0.](images/foto15.jpg)

*Gambar 19. Foto layar: KompresBerkas.exe sudah ada di Assets Release v1.0.*

### 7.6 Masalah: yang terunduh masih versi lama

Setelah file `.exe` dijalankan, tampilannya masih versi awal (tema gelap dengan tab di atas), bukan versi terbaru. Penyebabnya, `kompresi_berkas.py` di repository belum diganti dengan versi terbaru, dan `.exe` selalu dibuat dari isi file di repository.

**Solusi:**

1. Di halaman utama repository, klik **Add file, Upload files**.
2. Seret `kompresi_berkas.py` versi terbaru dengan nama yang persis sama. GitHub otomatis menimpa file lama. Klik **Commit changes**.
3. Buat Release baru (misalnya `v1.1`), lalu tunggu build selesai.
4. Pastikan `KompresBerkas.exe` muncul di Assets rilis baru, dan hapus file `.exe` lama di folder Downloads sebelum mengunduh ulang.

![Gambar 20. Foto layar: Release v1.1 berstatus Latest dan memuat KompresBerkas.exe di bagian Assets.](images/rilis11.jpg)

*Gambar 20. Foto layar: Release v1.1 berstatus Latest dan memuat KompresBerkas.exe di bagian Assets.*

### 7.7 Link repository GitHub

Link berikut membuka halaman repository di GitHub. Untuk mengunduh aplikasi, pengunjung mengeklik **Releases** di kolom kanan, memilih rilis terbaru, lalu mengeklik **KompresBerkas.exe** di bagian **Assets**:

```
https://github.com/Ferdi0608/kompresi-berkas
```

### 7.8 Cara membuka aplikasi (.exe) setelah diunduh

Setelah `KompresBerkas.exe` terunduh, aplikasi bisa langsung dibuka tanpa instalasi dan tanpa Python. Karena file belum bertanda tangan digital, Windows menampilkan peringatan keamanan saat pertama kali dibuka. Langkahnya:

1. Buka folder **Downloads**, lalu cari `KompresBerkas.exe`. Jika file bernama sama pernah diunduh sebelumnya, Windows menambahkan angka di belakangnya, misalnya `KompresBerkas (3).exe`.
2. Klik dua kali file tersebut. Muncul jendela biru **Windows protected your PC** (Microsoft Defender SmartScreen). Klik tulisan **More info**.
3. Setelah **More info** diklik, nama aplikasi dan **Publisher: Unknown publisher** ditampilkan, dan tombol **Run anyway** muncul. Klik **Run anyway**.
4. Tunggu beberapa detik sampai jendela aplikasi terbuka. Untuk file yang sama, peringatan ini biasanya tidak muncul lagi pada pembukaan berikutnya.

![Gambar 21. Foto layar: peringatan Windows protected your PC. Klik More info.](images/sm1.jpg)

*Gambar 21. Foto layar: peringatan Windows protected your PC. Klik More info.*

![Gambar 22. Foto layar: setelah More info diklik, tombol Run anyway muncul. Klik tombol tersebut.](images/sm2.jpg)

*Gambar 22. Foto layar: setelah More info diklik, tombol Run anyway muncul. Klik tombol tersebut.*

> **Catatan:** Peringatan ini muncul karena file belum bertanda tangan digital (Unknown publisher), bukan karena file berbahaya. Tetap pastikan file diunduh dari repository GitHub sendiri.

#### Jika tombol Run anyway tidak muncul atau file diblokir

- Klik kanan file `.exe`, pilih **Properties**, centang **Unblock** di bagian bawah tab General, klik **OK**, lalu buka lagi.
- Jika antivirus memblokir file (kadang terjadi pada file buatan PyInstaller), tambahkan file ke daftar pengecualian antivirus.
- Jika masih tidak bisa, jalankan dari kode sumber dengan `python kompresi_berkas.py` (membutuhkan Python).

## 8. Kendala dan Solusi

| Kendala | Penyebab | Solusi |
|---|---|---|
| Cannot activate because ./out/client/extension not found | Instalasi ekstensi Python rusak. | Uninstall, hapus folder ekstensi `ms-python.*`, install ulang. |
| Unable to read file package.json | Folder ekstensi tidak lengkap (unduhan terputus atau diblokir antivirus). | Hapus folder ekstensi dan `extensions.json`, install ulang sampai selesai. |
| Select Interpreter kosong | Python belum terpasang atau ekstensi belum aktif. | Install Python dari python.org dengan Add to PATH, restart VS Code. |
| Python was not found | Python belum terpasang. Yang ada hanya pintasan Microsoft Store. | Install Python, lalu cek `python --version`. |
| UnauthorizedAccess di profil PowerShell | Kebijakan eksekusi script membatasi profil PowerShell. | Abaikan, atau pakai terminal Command Prompt. |
| Menu Releases tidak terlihat | Tidak ada di deretan tab atas. | Lihat kolom kanan halaman Code, atau buka `/releases/new`. |
| File .exe belum muncul di Release | Build di Actions belum selesai atau tidak berjalan. | Tunggu centang hijau di Actions, atau jalankan manual lewat Run workflow. |
| Aplikasi yang terunduh versi lama | `kompresi_berkas.py` di repository belum diperbarui. | Unggah file terbaru, buat Release baru, unduh ulang. |
| Peringatan SmartScreen | Aplikasi belum bertanda tangan digital. | More info, lalu Run anyway (lihat bagian 7.8). |
| Hasil kompresi tampil acak di Word | Berkas adalah data biner. | Normal. Buka dengan aplikasi ini lewat Dekompres atau Buka Arsip. |

## 9. Struktur Repository

```
kompresi-berkas/
|-- kompresi_berkas.py            kode sumber aplikasi (satu file)
|-- README.md                     dokumentasi ini
|-- .gitignore                    daftar file yang tidak ikut diunggah
|-- images/                       gambar untuk dokumentasi
`-- .github/workflows/build.yml   workflow pembuat KompresBerkas.exe
```

## 10. Cara Pemakaian Singkat

### Pengguna biasa (Windows)

1. Buka link repository di bagian 7.7, klik **Releases** di kolom kanan, unduh `KompresBerkas.exe` dari bagian **Assets**, lalu klik dua kali. Jika muncul peringatan Windows, ikuti bagian 7.8.
2. Di halaman **Kompres**: pilih file atau folder, pilih algoritma, lalu klik **Kompres**.
3. Untuk mengembalikan: pilih berkas `.rle`, `.huff`, atau `.lz77` lewat **Berkas Terkompres**, lalu klik **Dekompres**.
4. Untuk menggabungkan banyak file dan folder, atau memakai password, buka halaman **Arsip** dan klik **+ Arsip Baru**.

### Menjalankan dari kode sumber

```
python kompresi_berkas.py
```

### Mode baris perintah

```
python kompresi_berkas.py c <file/folder...> <rle|huffman|lz77> [-p password]
python kompresi_berkas.py d <arsip> [-p password]    # ekstrak
python kompresi_berkas.py l <arsip> [-p password]    # daftar isi
python kompresi_berkas.py t <arsip> [-p password]    # uji integritas
```

## 11. Batasan dan Pengembangan Lanjutan

- Berkas hasil kompresi hanya bisa dibuka dengan aplikasi ini (bukan format RAR atau ZIP).
- Belum ada arsip terpecah (multi-volume), arsip self-extracting, dan drag and drop.
- File `.exe` belum bertanda tangan digital, sehingga SmartScreen menampilkan peringatan.
- Seluruh isi arsip dibaca ke memori, jadi file yang sangat besar membutuhkan RAM yang besar.
- Ide lanjutan: ikon aplikasi, kompresi bertingkat (level), dan pengujian otomatis yang dijalankan di GitHub Actions.
