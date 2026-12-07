"""
APLIKASI KOMPRESI BERKAS (mini WinRAR / 7-Zip)
Algoritma buatan sendiri: RLE, Huffman, LZ77 (varian LZSS)

Fitur:
  - Kompres 1 file  -> .rle / .huff / .lz77
  - Dekompres       -> kembali ke file asli 100% (diverifikasi CRC32)
  - Pilih algoritma : RLE, Huffman, LZ77
  - Perbandingan    : Ukuran Asli, Ukuran Hasil, Rasio Kompresi (%), Waktu
  - Kompres folder (banyak file sekaligus, termasuk subfolder)
  - Mode GUI (Tkinter, bawaan Python/Anaconda)

Cara pakai:
  GUI : python kompresi_berkas.py
  CLI : python kompresi_berkas.py c <file/folder> <rle|huffman|lz77>
        python kompresi_berkas.py d <file_terkompres>
"""

import heapq
import os
import struct
import sys
import time
import zlib

# ----------------------------------------------------------------------
# FORMAT KONTENER
#   MAGIC(4) | algo(1) | mode(1) | len_nama(2) | ukuran_asli(8) | crc32(4)
#   | nama_asli | payload
#   mode: 0 = satu file, 1 = folder
# ----------------------------------------------------------------------
MAGIC = b"KRES"
HEADER_FMT = ">BBHQI"
HEADER_SIZE = struct.calcsize(HEADER_FMT)

ALGOS = {"RLE": 1, "Huffman": 2, "LZ77": 3}
ALGO_NAMES = {v: k for k, v in ALGOS.items()}
EXT = {1: ".rle", 2: ".huff", 3: ".lz77"}
KNOWN_EXT = (".rle", ".huff", ".lz77", ".kres")


# ======================================================================
# 1. RLE (varian PackBits)
#    byte kontrol c < 128  : salin (c+1) byte literal berikutnya
#    byte kontrol c >= 128 : ulangi 1 byte berikutnya sebanyak (c-128+2)
# ======================================================================
def _flush_literal(out, lit):
    out.append(len(lit) - 1)
    out += lit


def rle_compress(data: bytes) -> bytes:
    out = bytearray()
    lit = bytearray()
    n = len(data)
    i = 0
    while i < n:
        b = data[i]
        j = i + 1
        while j < n and j - i < 129 and data[j] == b:
            j += 1
        run = j - i
        if run >= 3:
            if lit:
                _flush_literal(out, lit)
                lit = bytearray()
            out.append(128 + run - 2)
            out.append(b)
            i = j
        else:
            lit.append(b)
            i += 1
            if len(lit) == 128:
                _flush_literal(out, lit)
                lit = bytearray()
    if lit:
        _flush_literal(out, lit)
    return bytes(out)


def rle_decompress(payload: bytes, orig_size: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(payload)
    while i < n:
        c = payload[i]
        i += 1
        if c < 128:
            out += payload[i:i + c + 1]
            i += c + 1
        else:
            out += payload[i:i + 1] * (c - 128 + 2)
            i += 1
    return bytes(out)


# ======================================================================
# 2. HUFFMAN
#    Payload: jumlah_simbol(2) | [simbol(1) frekuensi(4)] * N | bitstream
#    Pohon dibangun ulang dari tabel frekuensi saat dekompres.
# ======================================================================
def _huffman_codes(freq: dict) -> dict:
    heap = [(f, i, s) for i, (s, f) in enumerate(sorted(freq.items()))]
    heapq.heapify(heap)
    counter = len(heap)
    if counter == 1:
        return {heap[0][2]: "0"}
    while len(heap) > 1:
        f1, _, a = heapq.heappop(heap)
        f2, _, b = heapq.heappop(heap)
        heapq.heappush(heap, (f1 + f2, counter, (a, b)))
        counter += 1
    codes = {}
    stack = [(heap[0][2], "")]
    while stack:
        node, prefix = stack.pop()
        if isinstance(node, tuple):
            stack.append((node[0], prefix + "0"))
            stack.append((node[1], prefix + "1"))
        else:
            codes[node] = prefix
    return codes


def huffman_compress(data: bytes) -> bytes:
    if not data:
        return struct.pack(">H", 0)
    freq = {}
    for b in data:
        freq[b] = freq.get(b, 0) + 1
    codes = _huffman_codes(freq)

    table = bytearray(struct.pack(">H", len(freq)))
    for s, f in sorted(freq.items()):
        table += struct.pack(">BI", s, f)

    bits = "".join(map(codes.__getitem__, data))
    bits += "0" * (-len(bits) % 8)
    body = int(bits, 2).to_bytes(len(bits) // 8, "big")
    return bytes(table) + body


def huffman_decompress(payload: bytes, orig_size: int) -> bytes:
    nsym = struct.unpack_from(">H", payload, 0)[0]
    if nsym == 0:
        return b""
    pos = 2
    freq = {}
    for _ in range(nsym):
        s, f = struct.unpack_from(">BI", payload, pos)
        freq[s] = f
        pos += 5
    codes = _huffman_codes(freq)

    # bangun pohon sebagai array: tree[node] = [anak0, anak1]
    tree = [[-1, -1]]
    sym = [-1]
    for s, code in codes.items():
        node = 0
        for ch in code:
            k = 1 if ch == "1" else 0
            if tree[node][k] == -1:
                tree.append([-1, -1])
                sym.append(-1)
                tree[node][k] = len(tree) - 1
            node = tree[node][k]
        sym[node] = s

    body = payload[pos:]
    bits = bin(int.from_bytes(body, "big"))[2:].zfill(len(body) * 8).encode()
    out = bytearray()
    node = 0
    for c in bits:
        node = tree[node][c - 48]
        s = sym[node]
        if s >= 0:
            out.append(s)
            node = 0
    return bytes(out[:orig_size])


# ======================================================================
# 3. LZ77 (varian LZSS)
#    Jendela 4096 byte, panjang match 3..18.
#    Tiap 8 item didahului 1 byte flag (bit 1 = match, bit 0 = literal).
#    Match = 2 byte: (offset-1) 12 bit | (panjang-3) 4 bit
# ======================================================================
WINDOW = 4096
MIN_LEN = 3
MAX_LEN = 18
MAX_CHAIN = 24


def lz77_compress(data: bytes) -> bytes:
    n = len(data)
    out = bytearray()
    table = {}
    flags = 0
    nbits = 0
    buf = bytearray()
    i = 0
    while i < n:
        best_len = 0
        best_off = 0
        if i + MIN_LEN <= n:
            cands = table.get(data[i:i + 3])
            if cands:
                limit = min(MAX_LEN, n - i)
                lo = i - WINDOW
                for p in reversed(cands):
                    if p < lo:
                        break
                    length = 3
                    while length < limit and data[p + length] == data[i + length]:
                        length += 1
                    if length > best_len:
                        best_len = length
                        best_off = i - p
                        if length == limit:
                            break
        if best_len >= MIN_LEN:
            flags |= 1 << nbits
            code = ((best_off - 1) << 4) | (best_len - 3)
            buf.append((code >> 8) & 0xFF)
            buf.append(code & 0xFF)
            step = best_len
        else:
            buf.append(data[i])
            step = 1

        for k in range(i, min(i + step, n - 2)):
            lst = table.setdefault(data[k:k + 3], [])
            lst.append(k)
            if len(lst) > MAX_CHAIN:
                del lst[0]

        i += step
        nbits += 1
        if nbits == 8:
            out.append(flags)
            out += buf
            flags = 0
            nbits = 0
            buf = bytearray()
    if nbits:
        out.append(flags)
        out += buf
    return bytes(out)


def lz77_decompress(payload: bytes, orig_size: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(payload)
    while i < n and len(out) < orig_size:
        flags = payload[i]
        i += 1
        for b in range(8):
            if len(out) >= orig_size or i >= n:
                break
            if (flags >> b) & 1:
                code = (payload[i] << 8) | payload[i + 1]
                i += 2
                off = (code >> 4) + 1
                length = (code & 0x0F) + 3
                start = len(out) - off
                if off >= length:
                    out += out[start:start + length]
                else:
                    for k in range(length):
                        out.append(out[start + k])
            else:
                out.append(payload[i])
                i += 1
    return bytes(out)


COMPRESSORS = {1: rle_compress, 2: huffman_compress, 3: lz77_compress}
DECOMPRESSORS = {1: rle_decompress, 2: huffman_decompress, 3: lz77_decompress}


# ======================================================================
# PACK / UNPACK FOLDER
# ======================================================================
def pack_folder(folder: str):
    """Gabungkan seluruh isi folder jadi satu blob. Return (blob, total_ukuran_file)."""
    folder = os.path.normpath(folder)
    entries = []
    total = 0
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if not dirs and not files and root != folder:
            rel = os.path.relpath(root, folder).replace(os.sep, "/")
            entries.append((1, rel, b""))
        for f in sorted(files):
            full = os.path.join(root, f)
            with open(full, "rb") as fh:
                data = fh.read()
            total += len(data)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            entries.append((0, rel, data))
    blob = bytearray(struct.pack(">I", len(entries)))
    for kind, rel, data in entries:
        rb = rel.encode("utf-8")
        blob += struct.pack(">BHQ", kind, len(rb), len(data)) + rb + data
    return bytes(blob), total


def unpack_folder(blob: bytes, outdir: str):
    os.makedirs(outdir, exist_ok=True)
    root_real = os.path.realpath(outdir)
    count = struct.unpack_from(">I", blob, 0)[0]
    pos = 4
    for _ in range(count):
        kind, nlen, dlen = struct.unpack_from(">BHQ", blob, pos)
        pos += struct.calcsize(">BHQ")
        rel = blob[pos:pos + nlen].decode("utf-8")
        pos += nlen
        data = blob[pos:pos + dlen]
        pos += dlen
        target = os.path.realpath(os.path.join(outdir, *rel.split("/")))
        if not (target == root_real or target.startswith(root_real + os.sep)):
            raise ValueError("Path tidak aman di dalam arsip: " + rel)
        if kind == 1:
            os.makedirs(target, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(data)


# ======================================================================
# FUNGSI UTAMA
# ======================================================================
def unique_path(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 1
    while os.path.exists(f"{base}_{k}{ext}"):
        k += 1
    return f"{base}_{k}{ext}"


def _prepare(path: str):
    """Return (mode, nama, raw_bytes, ukuran_asli_tampilan)."""
    path = os.path.normpath(path)
    name = os.path.basename(path)
    if os.path.isdir(path):
        blob, total = pack_folder(path)
        return 1, name, blob, total
    with open(path, "rb") as fh:
        data = fh.read()
    return 0, name, data, len(data)


def compress_path(path: str, algo_id: int, save: bool = True, out_path: str = None,
                  verify: bool = False) -> dict:
    mode, name, raw, orig_display = _prepare(path)

    t0 = time.perf_counter()
    payload = COMPRESSORS[algo_id](raw)
    elapsed = time.perf_counter() - t0

    verified = None
    if verify:
        verified = DECOMPRESSORS[algo_id](payload, len(raw)) == raw

    nb = name.encode("utf-8")
    header = MAGIC + struct.pack(HEADER_FMT, algo_id, mode, len(nb), len(raw),
                                 zlib.crc32(raw) & 0xFFFFFFFF) + nb
    result = header + payload

    saved_to = None
    if save:
        if out_path is None:
            out_path = os.path.normpath(path) + EXT[algo_id]
        saved_to = unique_path(out_path)
        with open(saved_to, "wb") as fh:
            fh.write(result)

    orig = max(orig_display, 1)
    return {
        "algo": ALGO_NAMES[algo_id],
        "orig": orig_display,
        "comp": len(result),
        "ratio": (1 - len(result) / orig) * 100,
        "time": elapsed,
        "path": saved_to,
        "is_folder": mode == 1,
        "verified": verified,
    }


def inspect_archive(path: str):
    """Baca header berkas terkompres. Return dict info, atau None kalau bukan berkas kita."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4 + HEADER_SIZE + 65535)
        if head[:4] != MAGIC:
            return None
        algo_id, mode, nlen, orig_size, _crc = struct.unpack_from(HEADER_FMT, head, 4)
        if algo_id not in ALGO_NAMES:
            return None
        pos = 4 + HEADER_SIZE
        return {"algo": ALGO_NAMES[algo_id], "is_folder": mode == 1, "orig": orig_size,
                "name": head[pos:pos + nlen].decode("utf-8", "replace"),
                "comp": os.path.getsize(path)}
    except (OSError, struct.error):
        return None


def decompress_file(path: str, out_dir: str = None) -> dict:
    with open(path, "rb") as fh:
        content = fh.read()
    if content[:4] != MAGIC:
        raise ValueError("Bukan berkas hasil kompresi aplikasi ini (header tidak cocok).")
    algo_id, mode, nlen, orig_size, crc = struct.unpack_from(HEADER_FMT, content, 4)
    if algo_id not in DECOMPRESSORS:
        raise ValueError("Algoritma tidak dikenal.")
    pos = 4 + HEADER_SIZE
    name = content[pos:pos + nlen].decode("utf-8")
    payload = content[pos + nlen:]

    t0 = time.perf_counter()
    raw = DECOMPRESSORS[algo_id](payload, orig_size)
    elapsed = time.perf_counter() - t0

    if len(raw) != orig_size or (zlib.crc32(raw) & 0xFFFFFFFF) != crc:
        raise ValueError("Verifikasi gagal: data hasil dekompres tidak sama dengan aslinya.")

    out_dir = out_dir or os.path.dirname(os.path.abspath(path))
    target = unique_path(os.path.join(out_dir, name))
    if mode == 1:
        unpack_folder(raw, target)
    else:
        with open(target, "wb") as fh:
            fh.write(raw)

    return {
        "algo": ALGO_NAMES[algo_id],
        "orig": orig_size,
        "comp": len(content),
        "ratio": (1 - len(content) / max(orig_size, 1)) * 100,
        "time": elapsed,
        "path": target,
        "is_folder": mode == 1,
    }


def fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.2f} KB"
    return f"{n / 1024 ** 2:.2f} MB"


# ======================================================================
# GUI
# ======================================================================
GUIDE_TEXT = [
    ("h1", "Panduan Singkat"),
    ("h2", "Cara memakai"),
    ("p", "1. Langkah 1: klik Pilih File atau Pilih Folder (atau Pilih Berkas Terkompres kalau mau dikembalikan).\n"
          "2. Langkah 2: pilih algoritma. Penjelasannya muncul otomatis di bawah tombol.\n"
          "3. Langkah 3: klik Kompres. Hasilnya tersimpan di folder yang sama dengan sumbernya.\n"
          "4. Untuk mengembalikan, pilih berkas .rle / .huff / .lz77 lalu klik Dekompres."),
    ("h2", "Cara membaca hasil"),
    ("p", "Ukuran Asli: ukuran data sebelum dikompres.\n"
          "Ukuran Hasil: ukuran berkas hasil kompresi (sudah termasuk header sekitar 30 byte).\n"
          "Rasio Kompresi (%): seberapa banyak ukuran berkurang. Rumus: (1 - hasil / asli) x 100.\n"
          "   - Positif (hijau) = file mengecil.  Negatif (merah) = file justru membesar.\n"
          "Waktu: lama proses algoritma saja (tanpa membaca/menulis ke disk)."),
    ("h2", "Tombol 'Bandingkan Semua Algoritma'"),
    ("p", "Menjalankan RLE, Huffman, dan LZ77 pada sumber yang sama tanpa menyimpan file, lalu "
          "menampilkan grafik batang dan menandai yang terkecil dengan tanda bintang. "
          "Cocok untuk bahan tabel perbandingan di laporan."),
    ("h2", "Verifikasi otomatis"),
    ("p", "Jika dicentang, setelah kompresi aplikasi langsung mendekompres hasilnya di memori dan "
          "membandingkan dengan data asli. Ini membuktikan bahwa kompresinya lossless (kembali 100%). "
          "Saat dekompres sungguhan, CRC32 juga selalu dicek."),
    ("h2", "Kenapa ada file yang tidak mengecil?"),
    ("p", "File yang sudah terkompres (JPG, PNG, MP3, MP4, ZIP, RAR) atau data acak hampir tidak punya pola "
          "yang bisa dimanfaatkan, jadi ukurannya bisa tetap atau malah bertambah. File teks, kode program, "
          "dan dokumen biasanya paling bagus dikompres, terutama dengan LZ77."),
    ("h2", "Ringkasan algoritma"),
    ("p", "RLE      : cepat dan sederhana, bagus untuk data yang banyak mengulang.\n"
          "Huffman  : memberi kode pendek untuk byte yang sering muncul, bagus untuk teks.\n"
          "LZ77     : mencari potongan data yang pernah muncul, biasanya paling kecil untuk teks dan dokumen."),
]

ALGO_INFO = {
    "RLE": ("Run-Length Encoding",
            "Deretan byte yang sama berurutan diganti menjadi 'jumlah + byte'. Contoh: AAAAAA menjadi 6xA.",
            "Gambar sederhana (BMP), data dengan banyak pengulangan.",
            "Teks biasa dan data acak, ukuran bisa malah membesar.",
            "Sangat cepat"),
    "Huffman": ("Huffman Coding",
                "Byte yang sering muncul diberi kode bit pendek, yang jarang muncul diberi kode panjang.",
                "Teks dan file dengan frekuensi byte yang tidak merata.",
                "Data acak atau sudah terkompres.",
                "Sedang"),
    "LZ77": ("LZ77 (Sliding Window)",
             "Mencari potongan data yang pernah muncul sebelumnya (jendela 4096 byte), lalu cukup menyimpan jarak dan panjangnya.",
             "Teks, kode program, dokumen, folder berisi banyak file mirip.",
             "File yang sudah terkompres (JPG, ZIP, MP4) dan data acak.",
             "Sedang, hasil biasanya paling kecil"),
}


def run_gui():
    import csv
    import math
    import queue
    import random
    import subprocess
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    BG, CARD, CARD2 = "#0f172a", "#1e293b", "#273449"
    ACC, ACC_D = "#38bdf8", "#0ea5e9"
    TXT, MUT = "#e2e8f0", "#94a3b8"
    GOOD, BAD, WARN = "#22c55e", "#ef4444", "#f59e0b"
    DARKTXT = "#06202e"
    ALGO_COL = {"RLE": WARN, "Huffman": ACC, "LZ77": GOOD}
    FONT = "Segoe UI"

    root = tk.Tk()
    root.title("Aplikasi Kompresi Berkas - RLE | Huffman | LZ77")
    root.geometry("1150x740")
    root.minsize(1000, 700)
    root.configure(bg=BG)

    # ---------------- gaya ttk ----------------
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TXT,
                 rowheight=26, borderwidth=0, font=(FONT, 9))
    st.configure("Treeview.Heading", background=CARD2, foreground=TXT, relief="flat",
                 font=(FONT, 9, "bold"))
    st.map("Treeview", background=[("selected", ACC_D)], foreground=[("selected", "#ffffff")])
    st.map("Treeview.Heading", background=[("active", CARD2)])
    st.configure("Horizontal.TProgressbar", troughcolor=CARD, background=ACC,
                 bordercolor=CARD, lightcolor=ACC, darkcolor=ACC)
    st.configure("TNotebook", background=BG, borderwidth=0)
    st.configure("TNotebook.Tab", background=CARD, foreground=MUT, padding=(18, 8),
                 font=(FONT, 10, "bold"), borderwidth=0)
    st.map("TNotebook.Tab", background=[("selected", CARD2)], foreground=[("selected", ACC)])
    st.configure("Vertical.TScrollbar", background=CARD2, troughcolor=CARD, bordercolor=CARD,
                 arrowcolor=MUT)

    # ---------------- helper widget ----------------
    def card(parent, title):
        outer = tk.Frame(parent, bg=CARD, highlightbackground="#334155", highlightthickness=1)
        tk.Label(outer, text=title, bg=CARD, fg=ACC, font=(FONT, 11, "bold")).pack(
            anchor="w", padx=14, pady=(10, 4))
        body = tk.Frame(outer, bg=CARD)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        return outer, body

    def button(parent, text, cmd, kind="normal"):
        palette = {"primary": (ACC, DARKTXT, ACC_D), "normal": (CARD2, TXT, "#334155")}
        bg, fg, hov = palette[kind]
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=hov,
                      activeforeground=fg, relief="flat", bd=0, font=(FONT, 10, "bold"),
                      cursor="hand2", padx=10, pady=8, disabledforeground="#64748b")
        b.bind("<Enter>", lambda e: b.config(bg=hov) if str(b["state"]) == "normal" else None)
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    state = {"source": "", "out": None, "ratio": None}
    q = queue.Queue()

    # ---------------- header ----------------
    header = tk.Frame(root, bg=BG)
    header.pack(fill="x", padx=18, pady=(12, 4))
    tk.Label(header, text="Aplikasi Kompresi Berkas", bg=BG, fg=TXT,
             font=(FONT, 20, "bold")).pack(side="left")
    tk.Label(header, text="   RLE  |  Huffman  |  LZ77", bg=BG,
             fg=MUT, font=(FONT, 10)).pack(side="left", pady=(10, 0))
    hdr_cv = tk.Canvas(header, height=58, bg=BG, highlightthickness=0)
    hdr_cv.pack(side="right", fill="x", expand=True, padx=(16, 0))

    # ---------------- animasi header: blok data masuk corong lalu mengecil ----------------
    anim = {"busy": False, "blocks": [], "parts": [], "tick": 0, "flash": 0,
            "msg": "", "msgcol": GOOD}

    def clamp(v, lo, hi):
        return max(lo, min(hi, v))

    def out_size():
        r = state["ratio"]
        if r is None:
            return 7.0
        return clamp(18 * (1 - r / 100), 3.0, 26.0)

    def burst(cols, msg, msgcol):
        w = max(hdr_cv.winfo_width(), 200)
        h = max(hdr_cv.winfo_height(), 40)
        for _ in range(45):
            ang = random.uniform(0, 2 * math.pi)
            sp = random.uniform(2, 7)
            anim["parts"].append({"x": w * 0.46, "y": h / 2, "vx": math.cos(ang) * sp,
                                  "vy": math.sin(ang) * sp - 2, "life": random.randint(25, 45),
                                  "col": random.choice(cols)})
        anim["msg"], anim["msgcol"], anim["flash"] = msg, msgcol, 45

    def anim_frame():
        c = hdr_cv
        w = max(c.winfo_width(), 200)
        h = max(c.winfo_height(), 40)
        c.delete("all")
        mid = h / 2
        a = anim
        a["tick"] += 1
        col = ALGO_COL.get(algo_var.get(), ACC)
        busy = a["busy"]
        if a["tick"] % (5 if busy else 22) == 0:
            a["blocks"].append({"x": 0.0, "dy": random.uniform(-h * 0.22, h * 0.22)})
        speed = 0.011 if busy else 0.004
        s_in, s_out = 18.0, out_size()
        x1, x2 = 0.38, 0.55
        fx1, fx2 = w * x1, w * x2
        glow = "#7dd3fc" if (busy and (a["tick"] // 6) % 2) else ACC
        lw = 3 if busy else 2
        c.create_line(fx1, mid - s_in / 2 - 4, fx2, mid - s_out / 2 - 4, fill=glow, width=lw)
        c.create_line(fx1, mid + s_in / 2 + 4, fx2, mid + s_out / 2 + 4, fill=glow, width=lw)
        c.create_text(8, 4, anchor="nw", text="DATA ASLI", fill=MUT, font=(FONT, 7, "bold"))
        c.create_text(w - 8, 4, anchor="ne", text="HASIL", fill=MUT, font=(FONT, 7, "bold"))
        alive = []
        for b in a["blocks"]:
            b["x"] += speed
            if b["x"] < 1.0:
                alive.append(b)
        a["blocks"] = alive
        for b in alive:
            x = b["x"]
            t = clamp((x - x1) / (x2 - x1), 0.0, 1.0)
            s = s_in + (s_out - s_in) * t
            dy = b["dy"] * (1 - 0.75 * t)
            bc = "#64748b" if t < 0.5 else col
            cx, cy = x * w, mid + dy
            c.create_rectangle(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2, fill=bc, outline="")
        if busy:
            c.create_text(w / 2, h - 4, anchor="s", fill=ACC, font=(FONT, 8, "bold"),
                          text="memproses" + "." * ((a["tick"] // 8) % 4))
        ps = []
        for p in a["parts"]:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] += 0.25
            p["life"] -= 1
            if p["life"] > 0 and p["y"] < h + 10:
                ps.append(p)
                c.create_rectangle(p["x"], p["y"], p["x"] + 4, p["y"] + 4, fill=p["col"], outline="")
        a["parts"] = ps
        if a["flash"] > 0:
            a["flash"] -= 1
            c.create_text(w / 2, 4, anchor="n", text=a["msg"], fill=a["msgcol"],
                          font=(FONT, 10, "bold"))
        root.after(33, anim_frame)

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=18, pady=(4, 0))
    tab1 = tk.Frame(nb, bg=BG, padx=0, pady=10)
    tab2 = tk.Frame(nb, bg=BG, pady=10)
    nb.add(tab1, text="  Kompresi & Dekompresi  ")
    nb.add(tab2, text="  Panduan  ")

    # ================= TAB 1 =================
    tab1.columnconfigure(0, minsize=430)
    tab1.columnconfigure(1, weight=1)
    tab1.rowconfigure(0, weight=1)
    left = tk.Frame(tab1, bg=BG)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
    right = tk.Frame(tab1, bg=BG)
    right.grid(row=0, column=1, sticky="nsew")
    right.columnconfigure(0, weight=1)
    right.rowconfigure(2, weight=1)

    # ---- Langkah 1
    c1, b1 = card(left, "Langkah 1  -  Pilih sumber")
    c1.pack(fill="x", pady=(0, 10))
    src_var = tk.StringVar()
    tk.Entry(b1, textvariable=src_var, state="readonly", readonlybackground=CARD2, fg=TXT,
             relief="flat", font=(FONT, 9)).pack(fill="x", ipady=6)
    row1 = tk.Frame(b1, bg=CARD)
    row1.pack(fill="x", pady=(8, 0))
    for i in range(3):
        row1.columnconfigure(i, weight=1)
    src_info = tk.StringVar(value="Belum ada sumber dipilih.")
    status = tk.StringVar(value="Siap. Mulai dari Langkah 1: pilih file atau folder.")

    def inspect_text(p):
        name = os.path.basename(p)
        if os.path.isdir(p):
            files, total = 0, 0
            for r_, d_, fs in os.walk(p):
                for f in fs:
                    files += 1
                    try:
                        total += os.path.getsize(os.path.join(r_, f))
                    except OSError:
                        pass
            return f"Folder: {name}\nIsi: {files} file  |  total {fmt_size(total)}"
        info = inspect_archive(p) if p.lower().endswith(KNOWN_EXT) else None
        if info:
            jenis = "folder" if info["is_folder"] else "file"
            return (f"Berkas terkompres ({info['algo']})\nAsal: {info['name']} ({jenis})\n"
                    f"Ukuran asli {fmt_size(info['orig'])}  ->  sekarang {fmt_size(info['comp'])}")
        return f"File: {name}\nUkuran: {fmt_size(os.path.getsize(p))}"

    def set_source(p):
        if not p:
            return
        p = os.path.normpath(p)
        state["source"] = p
        src_var.set(p)
        src_info.set(inspect_text(p))
        if not os.path.isdir(p) and p.lower().endswith(KNOWN_EXT) and inspect_archive(p):
            status.set("Berkas terkompres dipilih. Klik Dekompres untuk memulihkannya.")
        else:
            status.set("Sumber dipilih. Lanjut ke Langkah 2: pilih algoritma, lalu klik Kompres.")

    def pick_archive():
        set_source(filedialog.askopenfilename(
            title="Pilih berkas terkompres",
            filetypes=[("Berkas kompresi", "*.rle *.huff *.lz77 *.kres"), ("Semua file", "*.*")]))

    button(row1, "Pilih File", lambda: set_source(filedialog.askopenfilename(title="Pilih file"))
           ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
    button(row1, "Pilih Folder", lambda: set_source(filedialog.askdirectory(title="Pilih folder"))
           ).grid(row=0, column=1, sticky="ew", padx=4)
    button(row1, "Berkas Terkompres", pick_archive).grid(row=0, column=2, sticky="ew", padx=(4, 0))
    tk.Label(b1, textvariable=src_info, bg=CARD, fg=MUT, font=(FONT, 9), justify="left",
             anchor="w", wraplength=390).pack(fill="x", pady=(8, 0))

    # ---- Langkah 2
    c2, b2 = card(left, "Langkah 2  -  Pilih algoritma")
    c2.pack(fill="x", pady=(0, 10))
    algo_var = tk.StringVar(value="LZ77")
    radios = {}
    row2 = tk.Frame(b2, bg=CARD)
    row2.pack(fill="x")
    desc_var = tk.StringVar()

    def update_desc():
        a = algo_var.get()
        full, cara, cocok, kurang, speed = ALGO_INFO[a]
        desc_var.set(f"{full}\n\nCara kerja: {cara}\nCocok untuk: {cocok}\n"
                     f"Kurang cocok: {kurang}\nKecepatan: {speed}")
        for name, rb in radios.items():
            rb.config(fg=DARKTXT if name == a else TXT)

    for i, name in enumerate(ALGOS):
        row2.columnconfigure(i, weight=1)
        rb = tk.Radiobutton(row2, text=name, value=name, variable=algo_var, indicatoron=0,
                            bg=CARD2, fg=TXT, selectcolor=ALGO_COL[name], activebackground=CARD2,
                            activeforeground=TXT, relief="flat", bd=0, cursor="hand2",
                            font=(FONT, 10, "bold"), pady=8, command=update_desc)
        rb.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 4, 0))
        radios[name] = rb
    tk.Label(b2, textvariable=desc_var, bg=CARD, fg=TXT, font=(FONT, 9), justify="left",
             anchor="nw", wraplength=390).pack(fill="x", pady=(10, 0))

    # ---- Langkah 3
    c3, b3 = card(left, "Langkah 3  -  Jalankan")
    c3.pack(fill="x")
    btn_compress = button(b3, "KOMPRES", None, "primary")
    btn_compress.pack(fill="x")
    row3 = tk.Frame(b3, bg=CARD)
    row3.pack(fill="x", pady=(8, 0))
    row3.columnconfigure(0, weight=1)
    row3.columnconfigure(1, weight=1)
    btn_decompress = button(row3, "Dekompres", None)
    btn_decompress.grid(row=0, column=0, sticky="ew", padx=(0, 4))
    btn_compare = button(row3, "Bandingkan Semua Algoritma", None)
    btn_compare.grid(row=0, column=1, sticky="ew", padx=(4, 0))
    verify_var = tk.BooleanVar(value=True)
    tk.Checkbutton(b3, text="Verifikasi hasil otomatis (buktikan kembali 100%)", variable=verify_var,
                   bg=CARD, fg=TXT, selectcolor=CARD2, activebackground=CARD, activeforeground=TXT,
                   font=(FONT, 9), cursor="hand2").pack(anchor="w", pady=(8, 0))

    # ---- Kartu hasil
    cr, br = card(right, "Hasil terakhir")
    cr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
    tiles_row = tk.Frame(br, bg=CARD)
    tiles_row.pack(fill="x")

    def tile(col, title):
        f = tk.Frame(tiles_row, bg=CARD2)
        f.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
        tiles_row.columnconfigure(col, weight=1)
        tk.Label(f, text=title, bg=CARD2, fg=MUT, font=(FONT, 9)).pack(anchor="w", padx=10, pady=(8, 0))
        v = tk.StringVar(value="-")
        lb = tk.Label(f, textvariable=v, bg=CARD2, fg=TXT, font=(FONT, 14, "bold"))
        lb.pack(anchor="w", padx=10, pady=(0, 8))
        return v, lb

    t_orig, _ = tile(0, "Ukuran Asli")
    t_comp, _ = tile(1, "Ukuran Hasil")
    t_ratio, t_ratio_lb = tile(2, "Rasio Kompresi")
    t_time, _ = tile(3, "Waktu")

    ratio_cv = tk.Canvas(br, height=22, bg=CARD, highlightthickness=0)
    ratio_cv.pack(fill="x", pady=(10, 0))
    verdict = tk.StringVar(value="Belum ada hasil. Pilih sumber lalu klik Kompres.")
    tk.Label(br, textvariable=verdict, bg=CARD, fg=TXT, font=(FONT, 10), justify="left",
             anchor="w", wraplength=600).pack(fill="x", pady=(8, 0))
    out_row = tk.Frame(br, bg=CARD)
    out_row.pack(fill="x", pady=(8, 0))
    out_var = tk.StringVar(value="")
    btn_open = button(out_row, "Buka Folder Hasil", None)
    btn_open.pack(side="left")
    btn_open.config(state="disabled")
    tk.Label(out_row, textvariable=out_var, bg=CARD, fg=MUT, font=(FONT, 9), anchor="w",
             justify="left", wraplength=480).pack(side="left", padx=10)

    def draw_ratio(event=None):
        ratio_cv.delete("all")
        w = max(ratio_cv.winfo_width(), 10)
        ratio_cv.create_rectangle(0, 2, w, 20, fill=CARD2, outline="")
        r = state["ratio"]
        if r is None:
            return
        col = GOOD if r >= 0 else BAD
        fw = w * min(abs(r), 100) / 100
        ratio_cv.create_rectangle(0, 2, max(fw, 3), 20, fill=col, outline="")
        label = f"{r:.1f}% lebih kecil" if r >= 0 else f"{abs(r):.1f}% lebih besar"
        ratio_cv.create_text(w / 2, 11, text=label, fill="#ffffff", font=(FONT, 9, "bold"))

    ratio_cv.bind("<Configure>", draw_ratio)

    def judge(r):
        if r >= 60:
            return "Sangat baik: ukuran berkurang banyak."
        if r >= 30:
            return "Baik: ukuran berkurang cukup signifikan."
        if r >= 5:
            return "Cukup: ukuran berkurang sedikit."
        if r >= -1:
            return "Hampir tidak berubah: data ini kurang punya pola yang bisa dikompres."
        return ("Hasil lebih besar dari aslinya: algoritma ini kurang cocok untuk data ini "
                "(mungkin file sudah terkompres, acak, atau terlalu kecil).")

    tok = {"res": 0, "chart": 0}

    def animate_result(r):
        """Angka berhitung naik dan bar rasio tumbuh."""
        tok["res"] += 1
        mine = tok["res"]
        steps = 24

        def step(i):
            if mine != tok["res"]:
                return
            e = 1 - (1 - i / steps) ** 3
            t_orig.set(fmt_size(int(r["orig"] * e)))
            t_comp.set(fmt_size(int(r["comp"] * e)))
            t_ratio.set(f"{r['ratio'] * e:.2f} %")
            t_time.set(f"{r['time'] * e:.4f} dtk")
            state["ratio"] = r["ratio"] * e
            draw_ratio()
            if i < steps:
                root.after(18, step, i + 1)
        step(1)

    def animate_chart():
        """Batang grafik tumbuh dari kiri."""
        tok["chart"] += 1
        mine = tok["chart"]
        steps = 24

        def step(i):
            if mine != tok["chart"]:
                return
            chart["p"] = 1 - (1 - i / steps) ** 3
            draw_chart()
            if i < steps:
                root.after(18, step, i + 1)
        step(1)

    def show_result(r, extra=""):
        t_ratio_lb.config(fg=GOOD if r["ratio"] >= 0 else BAD)
        animate_result(r)
        verdict.set((judge(r["ratio"]) + " " + extra).strip())
        if r.get("path"):
            state["out"] = r["path"]
            out_var.set(r["path"])
            btn_open.config(state="normal")

    # ---- Grafik perbandingan
    cc, bc = card(right, "Grafik perbandingan ukuran")
    cc.grid(row=1, column=0, sticky="ew", pady=(0, 10))
    chart_cv = tk.Canvas(bc, height=120, bg=CARD, highlightthickness=0)
    chart_cv.pack(fill="x")
    chart = {"orig": 0, "rows": [], "p": 1.0}

    def draw_chart(event=None):
        c = chart_cv
        c.delete("all")
        w, h = max(c.winfo_width(), 100), int(c["height"])
        if not chart["rows"]:
            c.create_text(w / 2, h / 2, fill=MUT, font=(FONT, 10),
                          text="Klik 'Bandingkan Semua Algoritma' untuk melihat grafik di sini.")
            return
        orig = max(chart["orig"], 1)
        p = chart.get("p", 1.0)
        items = [("Asli", chart["orig"], "#64748b")]
        items += [(r["algo"], r["comp"], ALGO_COL[r["algo"]]) for r in chart["rows"]]
        mx = max(v for _, v, _ in items) or 1
        best = min(chart["rows"], key=lambda r: r["comp"])["algo"]
        left_m, right_m = 70, 190
        rowh = (h - 6) / len(items)
        for i, (name, val, col) in enumerate(items):
            y = 3 + i * rowh
            bh = rowh * 0.66
            c.create_text(left_m - 8, y + bh / 2, text=name, anchor="e", fill=TXT, font=(FONT, 9, "bold"))
            bw = max(3, (w - left_m - right_m) * val / mx * p)
            c.create_rectangle(left_m, y, left_m + bw, y + bh, fill=col, outline="")
            label = fmt_size(val)
            if name != "Asli":
                label += f"  ({(1 - val / orig) * 100:.1f}%)"
                if name == best:
                    label += "  terbaik"
            if p >= 0.999:
                c.create_text(left_m + bw + 8, y + bh / 2, text=label, anchor="w",
                              fill=GOOD if name == best else TXT, font=(FONT, 9))

    chart_cv.bind("<Configure>", draw_chart)

    # ---- Riwayat
    ch, bh_ = card(right, "Riwayat")
    ch.grid(row=2, column=0, sticky="nsew")
    cols = ("sumber", "op", "algo", "asli", "hasil", "rasio", "waktu", "cek")
    heads = {"sumber": ("Sumber", 150), "op": ("Operasi", 80), "algo": ("Algoritma", 75),
             "asli": ("Asli", 80), "hasil": ("Hasil", 80), "rasio": ("Rasio", 75),
             "waktu": ("Waktu", 70), "cek": ("Verifikasi", 70)}
    tw = tk.Frame(bh_, bg=CARD)
    tw.pack(fill="both", expand=True)
    tree = ttk.Treeview(tw, columns=cols, show="headings", height=5)
    for c_ in cols:
        tree.heading(c_, text=heads[c_][0])
        tree.column(c_, width=heads[c_][1], anchor="w" if c_ == "sumber" else "center")
    tree.tag_configure("good", foreground="#86efac")
    tree.tag_configure("bad", foreground="#fca5a5")
    tree.tag_configure("info", foreground="#7dd3fc")
    sb = ttk.Scrollbar(tw, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    hist = []

    def add_row(op, r, name):
        ver = {True: "OK", False: "GAGAL", None: "-"}[r.get("verified")]
        if op == "Dekompres":
            ver = "CRC OK"
        tag = "info" if op == "Dekompres" else ("good" if r["ratio"] >= 0 else "bad")
        vals = (name, op, r["algo"], fmt_size(r["orig"]), fmt_size(r["comp"]),
                f"{r['ratio']:.2f}%", f"{r['time']:.4f}s", ver)
        tree.insert("", "end", values=vals, tags=(tag,))
        tree.yview_moveto(1)
        hist.append(vals)

    def clear_hist():
        tree.delete(*tree.get_children())
        hist.clear()

    def export_csv():
        if not hist:
            messagebox.showinfo("Info", "Riwayat masih kosong.")
            return
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="riwayat_kompresi.csv",
                                         filetypes=[("CSV", "*.csv")])
        if p:
            with open(p, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow([heads[c_][0] for c_ in cols])
                w.writerows(hist)
            status.set("Riwayat disimpan ke: " + p)

    hb = tk.Frame(bh_, bg=CARD)
    hb.pack(fill="x", pady=(8, 0))
    button(hb, "Simpan Riwayat (CSV)", export_csv).pack(side="left")
    button(hb, "Hapus Riwayat", clear_hist).pack(side="left", padx=8)

    # ---- Status bar
    bar = tk.Frame(root, bg=BG)
    bar.pack(fill="x", padx=18, pady=(6, 10))
    progress = ttk.Progressbar(bar, mode="indeterminate", length=160)
    progress.pack(side="right")
    tk.Label(bar, textvariable=status, bg=BG, fg=MUT, font=(FONT, 9), anchor="w",
             justify="left", wraplength=800).pack(side="left", fill="x", expand=True)

    # ================= TAB 2 (panduan) =================
    gt = tk.Text(tab2, bg=CARD, fg=TXT, relief="flat", wrap="word", padx=26, pady=18,
                 font=(FONT, 10), borderwidth=0, highlightthickness=0, spacing3=4)
    gt.tag_configure("h1", font=(FONT, 16, "bold"), foreground=ACC, spacing3=8)
    gt.tag_configure("h2", font=(FONT, 11, "bold"), foreground=WARN, spacing1=12, spacing3=2)
    gt.tag_configure("p", font=(FONT, 10), foreground=TXT)
    for kind, text in GUIDE_TEXT:
        gt.insert("end", text + "\n", kind)
    gt.config(state="disabled")
    gt.pack(fill="both", expand=True)

    # ---------------- aksi ----------------
    action_btns = (btn_compress, btn_decompress, btn_compare)

    def set_busy(busy):
        anim["busy"] = busy
        for b in action_btns:
            b.config(state="disabled" if busy else "normal")
        if busy:
            progress.start(12)
        else:
            progress.stop()

    def need_source():
        if not state["source"] or not os.path.exists(state["source"]):
            messagebox.showwarning("Peringatan", "Pilih file atau folder dulu di Langkah 1.")
            return False
        return True

    def run_task(func, msg):
        set_busy(True)
        status.set(msg)

        def worker():
            try:
                q.put(("ok", func()))
            except Exception as e:  # noqa: BLE001
                q.put(("err", str(e)))
        threading.Thread(target=worker, daemon=True).start()

    def do_compress():
        if not need_source():
            return
        src, algo, ver = state["source"], ALGOS[algo_var.get()], verify_var.get()

        def f():
            r = compress_path(src, algo, verify=ver)
            return {"kind": "compress", "rows": [("Kompres", r)], "name": os.path.basename(src)}
        run_task(f, "Mengompres... (file besar bisa memakan waktu, mohon tunggu)")

    def do_decompress():
        if not need_source():
            return
        src = state["source"]
        if os.path.isdir(src) or not inspect_archive(src):
            messagebox.showwarning(
                "Peringatan", "Berkas ini bukan hasil kompresi aplikasi ini.\n"
                "Pilih berkas .rle / .huff / .lz77 lewat tombol 'Berkas Terkompres'.")
            return

        def f():
            r = decompress_file(src)
            return {"kind": "decompress", "rows": [("Dekompres", r)], "name": os.path.basename(src)}
        run_task(f, "Mendekompres dan memverifikasi CRC32...")

    def do_compare():
        if not need_source():
            return
        src = state["source"]

        def f():
            rows = [("Bandingkan", compress_path(src, aid, save=False)) for aid in ALGOS.values()]
            return {"kind": "compare", "rows": rows, "name": os.path.basename(src)}
        run_task(f, "Membandingkan 3 algoritma...")

    def open_result_folder():
        p = state["out"]
        if not p:
            return
        folder = p if os.path.isdir(p) else os.path.dirname(p)
        try:
            if sys.platform.startswith("win"):
                os.startfile(folder)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Error", str(e))

    btn_compress.config(command=do_compress)
    btn_decompress.config(command=do_decompress)
    btn_compare.config(command=do_compare)
    btn_open.config(command=open_result_folder)

    def handle(res):
        rows, kind, name = res["rows"], res["kind"], res["name"]
        for op, r in rows:
            add_row(op, r, name)
        if kind == "compress":
            r = rows[0][1]
            v = r.get("verified")
            extra = ""
            if v is True:
                extra = "Verifikasi: data hasil dekompres identik 100% dengan aslinya."
            elif v is False:
                extra = "PERINGATAN: verifikasi gagal, data tidak identik!"
            show_result(r, extra)
            status.set("Selesai. Tersimpan di: " + r["path"])
            if v is False:
                burst([BAD, WARN], "VERIFIKASI GAGAL", BAD)
            else:
                burst([ALGO_COL[r["algo"]], GOOD, "#ffffff"], "SELESAI", GOOD)
        elif kind == "decompress":
            r = rows[0][1]
            show_result(r)
            verdict.set("Berhasil dipulihkan. CRC32 cocok, data identik 100% dengan aslinya.")
            status.set("Selesai. Dipulihkan ke: " + r["path"])
            burst([ACC, GOOD, "#ffffff"], "DIPULIHKAN", GOOD)
        else:
            rs = [r for _, r in rows]
            chart["orig"], chart["rows"] = rs[0]["orig"], rs
            animate_chart()
            best = min(rs, key=lambda r: r["comp"])
            show_result(best)
            verdict.set(f"Algoritma terbaik untuk data ini: {best['algo']}. " + judge(best["ratio"]))
            out_var.set("(perbandingan tidak menyimpan file)")
            btn_open.config(state="disabled")
            status.set(f"Perbandingan selesai. Terkecil: {best['algo']}.")
            burst([WARN, ACC, GOOD], "PERBANDINGAN SELESAI", GOOD)

    def poll():
        try:
            while True:
                kind, val = q.get_nowait()
                set_busy(False)
                if kind == "ok":
                    handle(val)
                else:
                    status.set("Error: " + val)
                    burst([BAD, WARN], "GAGAL", BAD)
                    messagebox.showerror("Error", val)
        except queue.Empty:
            pass
        root.after(100, poll)

    update_desc()
    draw_chart()
    anim_frame()
    poll()
    root.mainloop()


# ======================================================================
# CLI
# ======================================================================
def run_cli(argv):
    usage = __doc__.split("Cara pakai:")[1]
    if len(argv) < 2:
        print("Cara pakai:" + usage)
        return
    cmd = argv[0].lower()
    if cmd == "c" and len(argv) >= 3:
        algo = {k.lower(): v for k, v in ALGOS.items()}.get(argv[2].lower())
        if not algo:
            print("Algoritma harus: rle, huffman, atau lz77")
            return
        r = compress_path(argv[1], algo, verify=True)
    elif cmd == "d":
        r = decompress_file(argv[1])
    else:
        print("Cara pakai:" + usage)
        return
    print(f"Algoritma      : {r['algo']}")
    print(f"Ukuran Asli    : {fmt_size(r['orig'])}")
    print(f"Ukuran Hasil   : {fmt_size(r['comp'])}")
    print(f"Rasio Kompresi : {r['ratio']:.2f} %")
    print(f"Waktu          : {r['time']:.4f} detik")
    print(f"Output         : {r['path']}")
    if r.get("verified") is not None:
        print("Verifikasi     : " + ("OK (identik 100%)" if r["verified"] else "GAGAL"))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_cli(sys.argv[1:])
    else:
        run_gui()
