"""
APLIKASI KOMPRESI BERKAS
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
  CLI : python kompresi_berkas.py c <file/folder...> <rle|huffman|lz77> [-p password]
        python kompresi_berkas.py d <arsip> [-p password]   (ekstrak)
        python kompresi_berkas.py l <arsip> [-p password]   (daftar isi)
        python kompresi_berkas.py t <arsip> [-p password]   (uji integritas)
"""

import hashlib
import heapq
import hmac
import os
import shutil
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
HEADER_FMT = ">BBBHQId"
FLAG_ENC = 1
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
# KRIPTO SEDERHANA UNTUK PASSWORD (PBKDF2-SHA256 + stream cipher SHA-256 + HMAC)
# Dibuat dari pustaka standar Python, untuk keperluan belajar.
# ======================================================================
class ArchiveError(Exception):
    pass


class PasswordRequired(ArchiveError):
    pass


class WrongPassword(ArchiveError):
    pass


def _derive_keys(password: str, salt: bytes):
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 60000, 64)
    return dk[:32], dk[32:]


def _xor_stream(key: bytes, data: bytes) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    ks = b"".join(hashlib.sha256(key + i.to_bytes(8, "big")).digest()
                  for i in range((n + 31) // 32))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(ks, "big")).to_bytes(n, "big")


def encrypt_payload(password: str, payload: bytes):
    salt = os.urandom(16)
    ek, mk = _derive_keys(password, salt)
    ct = _xor_stream(ek, payload)
    tag = hmac.new(mk, salt + ct, "sha256").digest()
    return salt, tag, ct


def decrypt_payload(password: str, salt: bytes, tag: bytes, ct: bytes) -> bytes:
    ek, mk = _derive_keys(password, salt)
    if not hmac.compare_digest(tag, hmac.new(mk, salt + ct, "sha256").digest()):
        raise WrongPassword("Password salah atau berkas rusak.")
    return _xor_stream(ek, ct)


# ======================================================================
# ENTRI ARSIP (banyak file / folder dalam satu arsip, mode "solid")
#   entri: kind (0=file, 1=folder kosong), path ("a/b.txt"), mtime, data
# ======================================================================
def collect_entries(paths):
    entries = []
    for p in paths:
        p = os.path.normpath(p)
        base = os.path.basename(p)
        if os.path.isdir(p):
            for root_, dirs, files in os.walk(p):
                dirs.sort()
                rel_root = os.path.relpath(root_, p)
                prefix = base if rel_root == "." else base + "/" + rel_root.replace(os.sep, "/")
                if not dirs and not files:
                    entries.append({"kind": 1, "path": prefix, "mtime": os.path.getmtime(root_),
                                    "data": b""})
                for f in sorted(files):
                    full = os.path.join(root_, f)
                    with open(full, "rb") as fh:
                        data = fh.read()
                    entries.append({"kind": 0, "path": prefix + "/" + f,
                                    "mtime": os.path.getmtime(full), "data": data})
        elif os.path.isfile(p):
            with open(p, "rb") as fh:
                data = fh.read()
            entries.append({"kind": 0, "path": base, "mtime": os.path.getmtime(p), "data": data})
        else:
            raise ArchiveError("Sumber tidak ditemukan: " + p)
    return entries


ENTRY_FMT = ">BHQd"


def build_blob(entries) -> bytes:
    blob = bytearray(struct.pack(">I", len(entries)))
    for e in entries:
        rb = e["path"].encode("utf-8")
        blob += struct.pack(ENTRY_FMT, e["kind"], len(rb), len(e["data"]), e["mtime"]) + rb + e["data"]
    return bytes(blob)


def parse_blob(blob: bytes):
    count = struct.unpack_from(">I", blob, 0)[0]
    pos = 4
    out = []
    step = struct.calcsize(ENTRY_FMT)
    for _ in range(count):
        kind, nlen, dlen, mtime = struct.unpack_from(ENTRY_FMT, blob, pos)
        pos += step
        path = blob[pos:pos + nlen].decode("utf-8")
        pos += nlen
        out.append({"kind": kind, "path": path, "size": dlen, "mtime": mtime, "offset": pos})
        pos += dlen
    return out


def _safe_target(dest: str, rel: str) -> str:
    root = os.path.realpath(dest)
    t = os.path.realpath(os.path.join(dest, *rel.split("/")))
    if not (t == root or t.startswith(root + os.sep)):
        raise ArchiveError("Path tidak aman di dalam arsip: " + rel)
    return t


def unique_path(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 1
    while os.path.exists(f"{base}_{k}{ext}"):
        k += 1
    return f"{base}_{k}{ext}"


# ======================================================================
# KONTENER
#   MAGIC | algo mode flags nlen orig_size crc mtime | nama | [salt tag] | payload
#   mode: 0 = satu file, 1 = banyak entri.  flags bit0 = terenkripsi
# ======================================================================
def _pack_container(raw, algo_id, mode, name, mtime, password):
    t0 = time.perf_counter()
    payload = COMPRESSORS[algo_id](raw)
    elapsed = time.perf_counter() - t0
    plain = payload
    flags, extra = 0, b""
    if password:
        salt, tag, payload = encrypt_payload(password, payload)
        flags |= FLAG_ENC
        extra = salt + tag
    nb = name.encode("utf-8")
    header = MAGIC + struct.pack(HEADER_FMT, algo_id, mode, flags, len(nb), len(raw),
                                 zlib.crc32(raw) & 0xFFFFFFFF, mtime) + nb + extra
    return header + payload, plain, elapsed


def _parse_container(content: bytes) -> dict:
    if content[:4] != MAGIC:
        raise ArchiveError("Bukan berkas hasil kompresi aplikasi ini (header tidak cocok).")
    try:
        algo_id, mode, flags, nlen, orig, crc, mtime = struct.unpack_from(HEADER_FMT, content, 4)
    except struct.error:
        raise ArchiveError("Header berkas rusak.")
    if algo_id not in DECOMPRESSORS:
        raise ArchiveError("Algoritma tidak dikenal.")
    pos = 4 + HEADER_SIZE
    name = content[pos:pos + nlen].decode("utf-8", "replace")
    pos += nlen
    enc = bool(flags & FLAG_ENC)
    salt = tag = b""
    if enc:
        salt, tag = content[pos:pos + 16], content[pos + 16:pos + 48]
        pos += 48
    return {"algo_id": algo_id, "algo": ALGO_NAMES[algo_id], "mode": mode, "enc": enc,
            "orig": orig, "crc": crc, "mtime": mtime, "name": name, "salt": salt, "tag": tag,
            "payload": content[pos:]}


def inspect_archive(path: str):
    """Baca header saja. Return dict info, atau None kalau bukan berkas kita."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4 + HEADER_SIZE + 65535 + 48)
        h = _parse_container(head)
        return {"algo": h["algo"], "is_folder": h["mode"] == 1, "orig": h["orig"],
                "name": h["name"], "comp": os.path.getsize(path), "encrypted": h["enc"]}
    except (OSError, ArchiveError):
        return None


def load_archive(path: str, password: str = None) -> dict:
    """Buka arsip: dekripsi, dekompres, verifikasi CRC32, lalu daftar entrinya."""
    with open(path, "rb") as fh:
        content = fh.read()
    h = _parse_container(content)
    payload = h["payload"]
    if h["enc"]:
        if not password:
            raise PasswordRequired("Arsip ini dilindungi password.")
        payload = decrypt_payload(password, h["salt"], h["tag"], payload)
    t0 = time.perf_counter()
    try:
        raw = DECOMPRESSORS[h["algo_id"]](payload, h["orig"])
    except Exception:  # noqa: BLE001
        raise ArchiveError("Data arsip rusak, tidak bisa didekompres.")
    elapsed = time.perf_counter() - t0
    if len(raw) != h["orig"] or (zlib.crc32(raw) & 0xFFFFFFFF) != h["crc"]:
        raise ArchiveError("Verifikasi gagal: data hasil dekompres tidak sama dengan aslinya.")
    if h["mode"] == 1:
        entries = parse_blob(raw)
    else:
        entries = [{"kind": 0, "path": h["name"], "size": len(raw), "mtime": h["mtime"], "offset": 0}]
    return {"path": path, "header": h, "raw": raw, "entries": entries, "file_size": len(content),
            "password": password, "time": elapsed}


def extract_targets(arc: dict, dest: str, selected=None, strip_top: bool = False):
    """Daftar (entri, path_tujuan) yang akan diekstrak."""
    sel = set(selected) if selected else None

    def chosen(p):
        return sel is None or p in sel or any(p.startswith(s + "/") for s in sel)

    out = []
    for e in arc["entries"]:
        if not chosen(e["path"]):
            continue
        rel = e["path"]
        if strip_top:
            if "/" not in rel:
                continue
            rel = rel.split("/", 1)[1]
        out.append((e, _safe_target(dest, rel)))
    return out


def extract_entries(arc: dict, dest: str, selected=None, strip_top: bool = False,
                    overwrite: bool = True) -> dict:
    os.makedirs(dest, exist_ok=True)
    raw = arc["raw"]
    t0 = time.perf_counter()
    files = total = skipped = 0
    for e, target in extract_targets(arc, dest, selected, strip_top):
        if e["kind"] == 1:
            os.makedirs(target, exist_ok=True)
            continue
        if os.path.exists(target) and not overwrite:
            skipped += 1
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(raw[e["offset"]:e["offset"] + e["size"]])
        try:
            os.utime(target, (e["mtime"], e["mtime"]))
        except (OSError, OverflowError, ValueError):
            pass
        files += 1
        total += e["size"]
    return {"files": files, "bytes": total, "skipped": skipped, "dest": dest,
            "time": time.perf_counter() - t0}


# ======================================================================
# FUNGSI UTAMA
# ======================================================================
def make_archive(paths, algo_id: int, out_path: str = None, password: str = None,
                 save: bool = True, verify: bool = False, delete_source: bool = False) -> dict:
    paths = [os.path.normpath(p) for p in paths]
    if not paths:
        raise ArchiveError("Tidak ada sumber yang dipilih.")
    if len(paths) == 1 and os.path.isfile(paths[0]):
        mode, name = 0, os.path.basename(paths[0])
        with open(paths[0], "rb") as fh:
            raw = fh.read()
        mtime, orig_display = os.path.getmtime(paths[0]), len(raw)
    else:
        mode = 1
        entries = collect_entries(paths)
        raw = build_blob(entries)
        mtime = time.time()
        orig_display = sum(len(e["data"]) for e in entries)
        if len(paths) == 1:
            name = os.path.basename(paths[0])
        elif out_path:
            name = os.path.splitext(os.path.basename(out_path))[0]
        else:
            name = "Arsip"
    exact = out_path is not None
    if out_path is None:
        if len(paths) == 1:
            out_path = paths[0] + EXT[algo_id]
        else:
            out_path = os.path.join(os.path.dirname(paths[0]), "Arsip" + EXT[algo_id])

    content, plain, elapsed = _pack_container(raw, algo_id, mode, name, mtime, password)
    verified = None
    if verify:
        verified = DECOMPRESSORS[algo_id](plain, len(raw)) == raw

    saved_to = None
    if save:
        saved_to = out_path if exact else unique_path(out_path)
        with open(saved_to, "wb") as fh:
            fh.write(content)
        if delete_source and verified is not False:
            for p in paths:
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)

    orig = max(orig_display, 1)
    return {"algo": ALGO_NAMES[algo_id], "orig": orig_display, "comp": len(content),
            "ratio": (1 - len(content) / orig) * 100, "time": elapsed, "path": saved_to,
            "is_folder": mode == 1, "verified": verified, "name": name,
            "encrypted": bool(password)}


def compress_path(path: str, algo_id: int, save: bool = True, out_path: str = None,
                  verify: bool = False, password: str = None) -> dict:
    return make_archive([path], algo_id, out_path=out_path, password=password, save=save,
                        verify=verify)


def decompress_file(path: str, out_dir: str = None, password: str = None) -> dict:
    arc = load_archive(path, password)
    h = arc["header"]
    out_dir = out_dir or os.path.dirname(os.path.abspath(path))
    if h["mode"] == 0:
        target = unique_path(os.path.join(out_dir, h["name"]))
        with open(target, "wb") as fh:
            fh.write(arc["raw"])
        count = 1
    else:
        tops = {e["path"].split("/")[0] for e in arc["entries"]}
        strip = len(tops) == 1 and all(("/" in e["path"]) or e["kind"] == 1 for e in arc["entries"])
        target = unique_path(os.path.join(out_dir, h["name"]))
        st = extract_entries(arc, target, strip_top=strip)
        count = st["files"]
    return {"algo": h["algo"], "orig": h["orig"], "comp": arc["file_size"],
            "ratio": (1 - arc["file_size"] / max(h["orig"], 1)) * 100, "time": arc["time"],
            "path": target, "is_folder": h["mode"] == 1, "count": count}


def _full_entries(arc: dict):
    raw = arc["raw"]
    return [{"kind": e["kind"], "path": e["path"], "mtime": e["mtime"],
             "data": raw[e["offset"]:e["offset"] + e["size"]]} for e in arc["entries"]]


def _rewrite(arc: dict, entries) -> dict:
    h = arc["header"]
    if not entries:
        raise ArchiveError("Arsip tidak boleh kosong. Hapus saja berkas arsipnya.")
    name = h["name"] if h["mode"] == 1 else os.path.splitext(h["name"])[0]
    raw = build_blob(entries)
    content, _plain, elapsed = _pack_container(raw, h["algo_id"], 1, name, time.time(), arc["password"])
    tmp = arc["path"] + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(content)
    os.replace(tmp, arc["path"])
    total = sum(len(e["data"]) for e in entries)
    return {"algo": h["algo"], "orig": total, "comp": len(content),
            "ratio": (1 - len(content) / max(total, 1)) * 100, "time": elapsed,
            "path": arc["path"], "verified": None}


def add_to_archive(path: str, new_paths, password: str = None) -> dict:
    arc = load_archive(path, password)
    merged = {e["path"]: e for e in _full_entries(arc)}
    for e in collect_entries(new_paths):
        merged[e["path"]] = e
    return _rewrite(arc, list(merged.values()))


def delete_from_archive(path: str, selected, password: str = None) -> dict:
    arc = load_archive(path, password)
    sel = set(selected)
    keep = [e for e in _full_entries(arc)
            if not (e["path"] in sel or any(e["path"].startswith(s + "/") for s in sel))]
    return _rewrite(arc, keep)


def test_archive(path: str, password: str = None) -> dict:
    arc = load_archive(path, password)
    files = sum(1 for e in arc["entries"] if e["kind"] == 0)
    return {"files": files, "dirs": len(arc["entries"]) - files, "bytes": arc["header"]["orig"],
            "time": arc["time"], "algo": arc["header"]["algo"], "encrypted": arc["header"]["enc"]}


def fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.2f} KB"
    return f"{n / 1024 ** 2:.2f} MB"


# ======================================================================
# GUI
# ======================================================================
def load_archive_full(path: str, password: str = None) -> dict:
    """load_archive + hitung CRC32 tiap file (untuk kolom daftar isi)."""
    arc = load_archive(path, password)
    raw = arc["raw"]
    for e in arc["entries"]:
        e["crc"] = (zlib.crc32(raw[e["offset"]:e["offset"] + e["size"]]) & 0xFFFFFFFF) if e["kind"] == 0 else None
    return arc


def as_text(data: bytes):
    """Return str kalau data berupa teks, None kalau biner."""
    if b"\x00" in data[:4096]:
        return None
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def hex_dump(data: bytes) -> str:
    lines = []
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hx = " ".join(f"{b:02X}" for b in chunk).ljust(47)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{i:08X}  {hx}  {asc}")
    return "\n".join(lines)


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
    ("h2", "Menu Arsip"),
    ("p", "Arsip Baru   : gabungkan banyak file dan folder jadi satu arsip, pilih algoritma, dan pasang password.\n"
          "Buka         : lihat isi arsip tanpa mengekstrak (nama, ukuran, tipe, tanggal, CRC32). Klik dua kali folder untuk masuk.\n"
          "Tambah       : masukkan file atau folder baru ke arsip yang sedang dibuka.\n"
          "Ekstrak ke   : ekstrak semua isi, atau hanya item yang dipilih, ke folder tujuan.\n"
          "Ekstrak Di Sini: ekstrak ke folder tempat arsip berada.\n"
          "Uji          : memeriksa arsip tidak rusak (CRC32, dan tag keamanan kalau ada password).\n"
          "Lihat        : membaca isi file teks langsung dari arsip (biner ditampilkan sebagai hex).\n"
          "Hapus        : membuang file atau folder terpilih dari arsip.\n"
          "Info         : ringkasan arsip. Klik kanan pada item juga membuka menu cepat.\n"
          "Pintasan     : Ctrl+N arsip baru, Ctrl+O buka, F3 lihat, Del hapus dari arsip."),
    ("h2", "Tentang password"),
    ("p", "Password dipakai untuk mengenkripsi isi arsip memakai PBKDF2-SHA256, stream cipher berbasis SHA-256, "
          "dan HMAC untuk mendeteksi password salah. Dibuat dari pustaka standar Python untuk keperluan belajar, "
          "jadi jangan dipakai untuk melindungi data yang benar-benar rahasia. Kalau lupa password, arsip tidak bisa dibuka."),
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
    from tkinter import filedialog, messagebox, simpledialog, ttk

    BG, CARD, CARD2, BORDER = "#F5F6FA", "#FFFFFF", "#F1F3F8", "#E3E6EE"
    ACC, ACC_D, ACC_SOFT = "#4F46E5", "#4338CA", "#EEF0FF"
    TXT, MUT = "#1E2433", "#667085"
    GOOD, BAD, WARN, TEAL = "#16A34A", "#DC2626", "#D97706", "#0D9488"
    DARKTXT = "#FFFFFF"
    BAN1, BAN2 = "#312E81", "#0F766E"
    ALGO_COL = {"RLE": WARN, "Huffman": ACC, "LZ77": TEAL}
    BANNER_COL = {"RLE": "#FBBF24", "Huffman": "#C4B5FD", "LZ77": "#5EEAD4"}
    FONT = "Segoe UI"

    root = tk.Tk()
    root.withdraw()
    root.title("Aplikasi Kompresi Berkas - RLE | Huffman | LZ77")
    root.geometry("1240x780")
    root.minsize(1120, 720)
    root.configure(bg=BG)

    # ---------------- gaya ttk ----------------
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TXT,
                 rowheight=26, borderwidth=0, font=(FONT, 9))
    st.configure("Treeview.Heading", background=CARD2, foreground=TXT, relief="flat",
                 font=(FONT, 9, "bold"))
    st.map("Treeview", background=[("selected", "#E0E7FF")], foreground=[("selected", TXT)])
    st.map("Treeview.Heading", background=[("active", CARD2)])
    st.configure("Horizontal.TProgressbar", troughcolor=BORDER, background=ACC,
                 bordercolor=BORDER, lightcolor=ACC, darkcolor=ACC)
    st.configure("TNotebook", background=BG, borderwidth=0)
    st.configure("TNotebook.Tab", background=CARD, foreground=MUT, padding=(18, 8),
                 font=(FONT, 10, "bold"), borderwidth=0)
    st.map("TNotebook.Tab", background=[("selected", CARD2)], foreground=[("selected", ACC)])
    st.configure("Vertical.TScrollbar", background=CARD2, troughcolor=CARD, bordercolor=CARD,
                 arrowcolor=MUT)

    # ---------------- helper widget ----------------
    def card(parent, title):
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        tk.Label(outer, text=title, bg=CARD, fg=ACC, font=(FONT, 11, "bold")).pack(
            anchor="w", padx=14, pady=(10, 4))
        body = tk.Frame(outer, bg=CARD)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        return outer, body

    def button(parent, text, cmd, kind="normal"):
        palette = {"primary": (ACC, DARKTXT, ACC_D), "normal": ("#EAECF3", TXT, "#DDE1EC")}
        bg, fg, hov = palette[kind]
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=hov,
                      activeforeground=fg, relief="flat", bd=0, font=(FONT, 10, "bold"),
                      cursor="hand2", padx=10, pady=8, disabledforeground="#A3AABB")
        b.bind("<Enter>", lambda e: b.config(bg=hov) if str(b["state"]) == "normal" else None)
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    state = {"source": "", "out": None, "ratio": None}
    q = queue.Queue()

    # ---------------- banner gradasi + animasi ----------------
    def hex2rgb(h):
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))

    def mix(c1, c2, t):
        a, b = hex2rgb(c1), hex2rgb(c2)
        return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

    def draw_gradient(cv, w, h, c1, c2, steps=64, tag="bg"):
        cv.delete(tag)
        sw_ = w / steps
        for i in range(steps):
            cv.create_rectangle(i * sw_, 0, (i + 1) * sw_ + 1, h, fill=mix(c1, c2, i / (steps - 1)),
                                outline="", tags=tag)
        cv.tag_lower(tag)

    def clamp(v, lo, hi):
        return max(lo, min(hi, v))

    hdr_cv = tk.Canvas(root, height=88, bg=BAN1, highlightthickness=0)
    hdr_cv.pack(fill="x")

    def draw_banner(event=None):
        c = hdr_cv
        w, h = max(c.winfo_width(), 300), int(c["height"])
        draw_gradient(c, w, h, BAN1, BAN2)
        c.delete("static")
        c.create_text(28, 32, anchor="w", text="Kompres Berkas", fill="#FFFFFF",
                      font=(FONT, 22, "bold"), tags="static")
        c.create_text(30, 62, anchor="w", text="RLE   •   Huffman   •   LZ77     algoritma buatan sendiri",
                      fill="#C7D2FE", font=(FONT, 10), tags="static")

    hdr_cv.bind("<Configure>", draw_banner)

    anim = {"busy": False, "blocks": [], "parts": [], "tick": 0, "flash": 0,
            "msg": "", "msgcol": "#FFFFFF"}

    def out_size():
        r = state["ratio"]
        if r is None:
            return 8.0
        return clamp(20 * (1 - r / 100), 3.0, 28.0)

    def burst(cols, msg, msgcol):
        w = max(hdr_cv.winfo_width(), 300)
        h = max(hdr_cv.winfo_height(), 60)
        ok = msgcol != BAD
        palette = (["#FBBF24", "#C4B5FD", "#5EEAD4", "#FFFFFF", "#FDA4AF"] if ok
                   else ["#FCA5A5", "#FCD34D", "#FFFFFF"])
        ax = w * 0.46
        for _ in range(45):
            ang = random.uniform(0, 2 * math.pi)
            sp = random.uniform(2, 7)
            anim["parts"].append({"x": ax + (w - ax - 24) * 0.46, "y": h / 2, "vx": math.cos(ang) * sp,
                                  "vy": math.sin(ang) * sp - 2, "life": random.randint(25, 45),
                                  "col": random.choice(palette)})
        anim["msg"], anim["msgcol"], anim["flash"] = msg, ("#FFFFFF" if ok else "#FCA5A5"), 45

    def anim_frame():
        c = hdr_cv
        w, h = max(c.winfo_width(), 300), max(c.winfo_height(), 60)
        c.delete("fx")
        a = anim
        a["tick"] += 1
        ax = w * 0.46
        aw = w - ax - 24
        mid = h / 2
        col = BANNER_COL.get(algo_var.get(), "#C7D2FE")
        busy = a["busy"]
        if a["tick"] % (5 if busy else 22) == 0:
            a["blocks"].append({"x": 0.0, "dy": random.uniform(-h * 0.2, h * 0.2)})
        speed = 0.011 if busy else 0.004
        s_in, s_out = 20.0, out_size()
        x1, x2 = 0.38, 0.55
        fx1, fx2 = ax + aw * x1, ax + aw * x2
        glow = "#FFFFFF" if (busy and (a["tick"] // 6) % 2) else "#C7D2FE"
        lw_ = 3 if busy else 2
        c.create_line(fx1, mid - s_in / 2 - 4, fx2, mid - s_out / 2 - 4, fill=glow, width=lw_, tags="fx")
        c.create_line(fx1, mid + s_in / 2 + 4, fx2, mid + s_out / 2 + 4, fill=glow, width=lw_, tags="fx")
        c.create_text(ax, 6, anchor="nw", text="DATA ASLI", fill="#A5B4FC", font=(FONT, 7, "bold"), tags="fx")
        c.create_text(ax + aw, 6, anchor="ne", text="HASIL", fill="#A5B4FC", font=(FONT, 7, "bold"), tags="fx")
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
            bc = "#CBD5E1" if t < 0.5 else col
            cx, cy = ax + x * aw, mid + dy
            c.create_rectangle(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2, fill=bc, outline="", tags="fx")
        if busy:
            c.create_text(ax + aw / 2, h - 6, anchor="s", fill="#FFFFFF", font=(FONT, 8, "bold"),
                          text="memproses" + "." * ((a["tick"] // 8) % 4), tags="fx")
        ps = []
        for p in a["parts"]:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] += 0.25
            p["life"] -= 1
            if p["life"] > 0 and p["y"] < h + 10:
                ps.append(p)
                c.create_rectangle(p["x"], p["y"], p["x"] + 4, p["y"] + 4, fill=p["col"], outline="",
                                   tags="fx")
        a["parts"] = ps
        if a["flash"] > 0:
            a["flash"] -= 1
            c.create_text(ax + aw / 2, 6, anchor="n", text=a["msg"], fill=a["msgcol"],
                          font=(FONT, 10, "bold"), tags="fx")
        root.after(33, anim_frame)

    # ---------------- badan: menu samping + halaman ----------------
    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True)
    side = tk.Frame(body, bg=CARD, width=196, highlightbackground=BORDER, highlightthickness=1)
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    host = tk.Frame(body, bg=BG)
    host.pack(side="left", fill="both", expand=True, padx=18)
    host.grid_rowconfigure(0, weight=1)
    host.grid_columnconfigure(0, weight=1)

    tk.Label(side, text="MENU", bg=CARD, fg=MUT, font=(FONT, 8, "bold")).pack(anchor="w", padx=18, pady=(16, 4))
    nav_box = tk.Frame(side, bg=CARD)
    nav_box.pack(fill="x")
    nav_items = []

    def paint(it, active, hover=False):
        bgc = ACC_SOFT if active else ("#F4F5FA" if hover else CARD)
        for wdg in (it["row"], it["inner"], it["t"], it["c"]):
            wdg.config(bg=bgc)
        it["bar"].config(bg=ACC if active else bgc)
        it["t"].config(fg=ACC if active else TXT)

    def pager_select(frame):
        frame.tkraise()
        for it in nav_items:
            it["active"] = it["frame"] is frame
            paint(it, it["active"])

    def pager_add(frame, title, caption, index=None):
        frame.grid(row=0, column=0, sticky="nsew")
        row = tk.Frame(nav_box, bg=CARD, cursor="hand2")
        bar_ = tk.Frame(row, width=4, bg=CARD)
        bar_.pack(side="left", fill="y")
        inner = tk.Frame(row, bg=CARD)
        inner.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=10)
        t = tk.Label(inner, text=title, bg=CARD, fg=TXT, font=(FONT, 11, "bold"), anchor="w")
        t.pack(fill="x")
        cp = tk.Label(inner, text=caption, bg=CARD, fg=MUT, font=(FONT, 8), anchor="w")
        cp.pack(fill="x")
        it = {"frame": frame, "row": row, "bar": bar_, "inner": inner, "t": t, "c": cp, "active": False}
        for wdg in (row, bar_, inner, t, cp):
            wdg.bind("<Button-1>", lambda e, f=frame: pager_select(f))
            wdg.bind("<Enter>", lambda e, i=it: paint(i, i["active"], True))
            wdg.bind("<Leave>", lambda e, i=it: paint(i, i["active"]))
        if index is None:
            nav_items.append(it)
        else:
            nav_items.insert(index, it)
        for x in nav_items:
            x["row"].pack_forget()
        for x in nav_items:
            x["row"].pack(fill="x")

    tips = ["LZ77 biasanya menghasilkan file terkecil untuk teks dan kode program.",
            "File JPG, MP3, MP4, dan ZIP sudah terkompres, jadi sulit dikecilkan lagi.",
            "Centang 'Verifikasi' untuk membuktikan hasil kompresi kembali 100%.",
            "Klik 'Bandingkan Semua Algoritma' untuk melihat mana yang paling kecil.",
            "Arsip bisa diberi password. Kalau lupa, arsip tidak bisa dibuka lagi.",
            "Di menu Arsip, klik dua kali sebuah folder untuk masuk ke dalamnya."]
    tipbox = tk.Frame(side, bg=ACC_SOFT)
    tipbox.pack(side="bottom", fill="x", padx=12, pady=14)
    tk.Label(tipbox, text="TIPS", bg=ACC_SOFT, fg=ACC, font=(FONT, 8, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
    tip_var = tk.StringVar(value=tips[0])
    tk.Label(tipbox, textvariable=tip_var, bg=ACC_SOFT, fg=TXT, font=(FONT, 9), justify="left",
             anchor="w", wraplength=148).pack(fill="x", padx=12, pady=(2, 12))
    tipn = {"i": 0}

    def next_tip():
        tipn["i"] = (tipn["i"] + 1) % len(tips)
        tip_var.set(tips[tipn["i"]])
        root.after(9000, next_tip)

    tab1 = tk.Frame(host, bg=BG, pady=14)
    tab2 = tk.Frame(host, bg=BG, pady=14)
    pager_add(tab1, "Kompres", "File atau folder tunggal")
    pager_add(tab2, "Panduan", "Cara pakai dan istilah")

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
        ratio_cv.create_text(w / 2, 11, text=label, fill="#FFFFFF" if fw > w * 0.6 else TXT,
                             font=(FONT, 9, "bold"))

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
        items = [("Asli", chart["orig"], "#94A3B8")]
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
    tree.tag_configure("good", foreground="#15803D")
    tree.tag_configure("bad", foreground="#B91C1C")
    tree.tag_configure("info", foreground="#4338CA")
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
    bar.pack(side="bottom", fill="x", padx=18, pady=(6, 10))
    progress = ttk.Progressbar(bar, mode="indeterminate", length=160)
    progress.pack(side="right")
    tk.Label(bar, textvariable=status, bg=BG, fg=MUT, font=(FONT, 9), anchor="w",
             justify="left", wraplength=800).pack(side="left", fill="x", expand=True)

    # ================= TAB ARSIP =================
    tab3 = tk.Frame(host, bg=BG, pady=14)
    pager_add(tab3, "Arsip", "Gabung dan kelola isi", index=1)
    arcs = {"arc": None, "cwd": "", "sort": ("name", False)}
    tb = {}
    NEEDS_ARC = ("add", "ext", "exth", "test", "view", "delete", "info")

    toolbar = tk.Frame(tab3, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
    toolbar.pack(fill="x")

    def tbtn(key, text, cmd, kind="normal"):
        b = button(toolbar, text, cmd, kind)
        b.pack(side="left", padx=(8, 0), pady=8)
        tb[key] = b
        return b

    def refresh_toolbar(busy=False):
        for key, b in tb.items():
            if busy:
                b.config(state="disabled")
            elif key in NEEDS_ARC:
                b.config(state="normal" if arcs["arc"] else "disabled")
            else:
                b.config(state="normal")

    pbar = tk.Frame(tab3, bg=BG)
    pbar.pack(fill="x", pady=(8, 4))
    arc_var = tk.StringVar(value="(belum ada arsip dibuka)")
    tk.Label(pbar, text="Arsip:", bg=BG, fg=MUT, font=(FONT, 9)).pack(side="left")
    tk.Entry(pbar, textvariable=arc_var, state="readonly", readonlybackground=CARD2, fg=TXT,
             relief="flat", font=(FONT, 9)).pack(side="left", fill="x", expand=True, padx=(6, 8), ipady=4)
    tk.Label(pbar, text="Cari:", bg=BG, fg=MUT, font=(FONT, 9)).pack(side="left")
    filt_var = tk.StringVar()
    tk.Entry(pbar, textvariable=filt_var, bg=CARD2, fg=TXT, insertbackground=TXT, relief="flat",
             font=(FONT, 9), width=22).pack(side="left", padx=(6, 0), ipady=4)

    nav = tk.Frame(tab3, bg=BG)
    nav.pack(fill="x", pady=(0, 4))
    cwd_var = tk.StringVar(value="Lokasi: /")
    up_btn = button(nav, "Naik satu folder", None)
    up_btn.pack(side="left")
    tk.Label(nav, textvariable=cwd_var, bg=BG, fg=ACC, font=(FONT, 10, "bold")).pack(side="left", padx=10)

    lw = tk.Frame(tab3, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
    lw.pack(fill="both", expand=True)
    cols3 = ("size", "type", "mtime", "crc")
    tree3 = ttk.Treeview(lw, columns=cols3, show="tree headings", selectmode="extended")
    spec3 = {"size": ("Ukuran", 110, "e"), "type": ("Tipe", 120, "center"),
             "mtime": ("Diubah", 150, "center"), "crc": ("CRC32", 100, "center")}
    tree3.heading("#0", text="Nama", command=lambda: sort_by("name"))
    tree3.column("#0", width=380, anchor="w")
    for c_, (t_, w_, a_) in spec3.items():
        tree3.heading(c_, text=t_, command=lambda cc=c_: sort_by(cc))
        tree3.column(c_, width=w_, anchor=a_)
    tree3.tag_configure("folder", foreground=ACC)
    sb3 = ttk.Scrollbar(lw, orient="vertical", command=tree3.yview)
    tree3.configure(yscrollcommand=sb3.set)
    tree3.pack(side="left", fill="both", expand=True)
    sb3.pack(side="right", fill="y")

    empty_lbl = tk.Label(lw, bg=CARD, fg=MUT, font=(FONT, 11), justify="center",
                         text="Belum ada arsip yang dibuka\n\nKlik  + Arsip Baru  untuk menggabungkan file dan folder,\n"
                              "atau  Buka Arsip  untuk melihat isi arsip yang sudah ada.")
    sum_var = tk.StringVar(value="Belum ada arsip dibuka. Klik 'Buka Arsip' atau '+ Arsip Baru'.")
    tk.Label(tab3, textvariable=sum_var, bg=BG, fg=MUT, font=(FONT, 9), anchor="w").pack(
        fill="x", pady=(6, 0))

    def fmt_time(m):
        try:
            return time.strftime("%d-%m-%Y %H:%M", time.localtime(m))
        except (OverflowError, OSError, ValueError):
            return "-"

    def sort_by(key):
        cur, rev = arcs["sort"]
        arcs["sort"] = (key, (not rev) if cur == key else False)
        refresh_list()

    def selected_paths():
        return [arcs["cwd"] + iid[2:] for iid in tree3.selection() if iid != "up"]

    def update_summary(*_):
        arc = arcs["arc"]
        if not arc:
            sum_var.set("Belum ada arsip dibuka. Klik 'Buka Arsip' atau '+ Arsip Baru'.")
            return
        h = arc["header"]
        files = sum(1 for e in arc["entries"] if e["kind"] == 0)
        dirs = len(arc["entries"]) - files
        ratio = (1 - arc["file_size"] / max(h["orig"], 1)) * 100
        txt = (f"{h['algo']}{'  |  terenkripsi' if h['enc'] else ''}  |  {dirs} folder, {files} file  |  "
               f"{fmt_size(h['orig'])} -> {fmt_size(arc['file_size'])} ({ratio:.1f}% hemat)")
        n = len([i for i in tree3.selection() if i != "up"])
        if n:
            txt += f"   |   {n} item dipilih"
        sum_var.set(txt)

    tree3.bind("<<TreeviewSelect>>", update_summary)

    def refresh_list(*_):
        tree3.delete(*tree3.get_children())
        arc = arcs["arc"]
        cwd_var.set("Lokasi: /" + arcs["cwd"])
        up_btn.config(state="normal" if arcs["cwd"] else "disabled")
        update_summary()
        if not arc:
            empty_lbl.place(relx=0.5, rely=0.5, anchor="center")
            return
        empty_lbl.place_forget()
        prefix = arcs["cwd"]
        ft = filt_var.get().strip().lower()
        folders, files = {}, []
        for e in arc["entries"]:
            p = e["path"]
            if not p.startswith(prefix):
                continue
            rest = p[len(prefix):]
            if not rest:
                continue
            if "/" in rest:
                d = rest.split("/", 1)[0]
                f = folders.setdefault(d, {"size": 0, "n": 0, "mtime": 0})
                if e["kind"] == 0:
                    f["size"] += e["size"]
                    f["n"] += 1
                f["mtime"] = max(f["mtime"], e["mtime"])
            elif e["kind"] == 1:
                folders.setdefault(rest, {"size": 0, "n": 0, "mtime": e["mtime"]})
            else:
                files.append((rest, e))
        rows = []
        for d, f in folders.items():
            rows.append({"iid": "d:" + d, "name": d + "/", "size": f["size"], "type": f"Folder ({f['n']} file)",
                         "mtime": f["mtime"], "crc": "", "folder": True})
        for nme, e in files:
            ext = os.path.splitext(nme)[1].lstrip(".").upper()
            rows.append({"iid": "f:" + nme, "name": nme, "size": e["size"],
                         "type": (ext + " File") if ext else "File", "mtime": e["mtime"],
                         "crc": f"{e['crc']:08X}" if e.get("crc") is not None else "", "folder": False})
        if ft:
            rows = [r for r in rows if ft in r["name"].lower()]
        key, rev = arcs["sort"]
        kf = {"name": lambda r: r["name"].lower(), "size": lambda r: r["size"],
              "type": lambda r: r["type"], "mtime": lambda r: r["mtime"],
              "crc": lambda r: r["crc"]}[key]
        fol = sorted([r for r in rows if r["folder"]], key=kf, reverse=rev)
        fil = sorted([r for r in rows if not r["folder"]], key=kf, reverse=rev)
        if prefix:
            tree3.insert("", "end", iid="up", text="..", values=("", "Folder induk", "", ""),
                         tags=("folder",))
        for r in fol + fil:
            tree3.insert("", "end", iid=r["iid"], text=r["name"],
                         values=(fmt_size(r["size"]), r["type"], fmt_time(r["mtime"]), r["crc"]),
                         tags=("folder",) if r["folder"] else ())

    filt_var.trace_add("write", refresh_list)

    def go_up():
        parts = arcs["cwd"].rstrip("/").split("/")[:-1]
        arcs["cwd"] = "/".join(parts) + "/" if parts else ""
        refresh_list()

    up_btn.config(command=go_up)

    def need_arc():
        if not arcs["arc"]:
            messagebox.showinfo("Info", "Buka arsip dulu (tombol 'Buka') atau buat arsip baru.")
            return None
        return arcs["arc"]

    def ask_password(msg="Arsip ini dilindungi password.\nMasukkan password:"):
        return simpledialog.askstring("Password", msg, show="*", parent=root)

    def on_opened(arc, quiet=False):
        arcs["arc"] = arc
        if not quiet:
            arcs["cwd"] = ""
            filt_var.set("")
        arc_var.set(arc["path"])
        refresh_list()
        refresh_toolbar()
        if not quiet:
            pager_select(tab3)
            status.set(f"Arsip dibuka: {os.path.basename(arc['path'])} ({len(arc['entries'])} entri).")
            burst([ACC, "#ffffff"], "ARSIP DIBUKA", ACC)

    def open_archive(path=None, password=None):
        if not path:
            path = filedialog.askopenfilename(
                title="Buka arsip",
                filetypes=[("Berkas kompresi", "*.rle *.huff *.lz77 *.kres"), ("Semua file", "*.*")])
        if not path:
            return
        info = inspect_archive(path)
        if not info:
            messagebox.showwarning("Peringatan", "Berkas ini bukan arsip buatan aplikasi ini.")
            return
        pw = password
        if info["encrypted"] and pw is None:
            pw = ask_password()
            if pw is None:
                return
        run_task(lambda: load_archive_full(path, pw), "Membuka arsip...", on_opened)

    # ---- Ekstrak
    def extract_to(here=False):
        arc = need_arc()
        if not arc:
            return
        sel = selected_paths() or None
        if here:
            dest = os.path.dirname(os.path.abspath(arc["path"]))
        else:
            dest = filedialog.askdirectory(title="Ekstrak ke folder...",
                                           initialdir=os.path.dirname(os.path.abspath(arc["path"])))
            if not dest:
                return
        dest = os.path.normpath(dest)
        try:
            targets = extract_targets(arc, dest, sel)
        except ArchiveError as e:
            messagebox.showerror("Error", str(e))
            return
        conflicts = sum(1 for e, t in targets if e["kind"] == 0 and os.path.exists(t))
        overwrite = True
        if conflicts:
            ans = messagebox.askyesnocancel(
                "Berkas sudah ada",
                f"{conflicts} file sudah ada di folder tujuan.\n\n"
                "Ya = timpa semuanya\nTidak = lewati yang sudah ada\nBatal = batalkan ekstrak")
            if ans is None:
                return
            overwrite = ans

        def f():
            return extract_entries(arc, dest, sel, overwrite=overwrite)

        def cb(st):
            h = arc["header"]
            r = {"algo": h["algo"], "orig": st["bytes"], "comp": arc["file_size"],
                 "ratio": (1 - arc["file_size"] / max(h["orig"], 1)) * 100, "time": st["time"],
                 "verified": None}
            add_row("Ekstrak", r, os.path.basename(arc["path"]))
            msg = f"Selesai: {st['files']} file ({fmt_size(st['bytes'])}) diekstrak ke {st['dest']}"
            if st["skipped"]:
                msg += f"  ({st['skipped']} dilewati)"
            status.set(msg)
            state["out"] = dest
            out_var.set(dest)
            btn_open.config(state="normal")
            burst([GOOD, ACC, "#ffffff"], "DIEKSTRAK", GOOD)
        run_task(f, "Mengekstrak...", cb)

    # ---- Uji
    def do_test():
        arc = need_arc()
        if not arc:
            return
        path, pw = arc["path"], arc["password"]

        def cb(r):
            msg = (f"Tidak ada error.\n\nAlgoritma: {r['algo']}{' (terenkripsi)' if r['encrypted'] else ''}\n"
                   f"Isi: {r['dirs']} folder, {r['files']} file ({fmt_size(r['bytes'])})\n"
                   "Pemeriksaan: tag keamanan (jika ada password) dan CRC32 seluruh data cocok.")
            status.set("Uji arsip: tidak ada error.")
            burst([GOOD, "#ffffff"], "ARSIP SEHAT", GOOD)
            messagebox.showinfo("Uji Arsip", msg)
        run_task(lambda: test_archive(path, pw), "Menguji integritas arsip...", cb)

    # ---- Lihat
    def do_view():
        arc = need_arc()
        if not arc:
            return
        want = [p for p in selected_paths()]
        ent = None
        for e in arc["entries"]:
            if e["kind"] == 0 and (e["path"] in want):
                ent = e
                break
        if ent is None:
            messagebox.showinfo("Info", "Pilih satu file (bukan folder) untuk dilihat.")
            return
        data = arc["raw"][ent["offset"]:ent["offset"] + min(ent["size"], 400000)]
        txt = as_text(data)
        if txt is None:
            txt = "[File biner - tampilan hex 4 KB pertama]\n\n" + hex_dump(data[:4096])
        elif ent["size"] > 400000:
            txt += "\n\n[... dipotong, hanya 400 KB pertama ditampilkan ...]"
        v = tk.Toplevel(root)
        v.title("Lihat: " + ent["path"])
        v.geometry("760x520")
        v.configure(bg=BG)
        t = tk.Text(v, bg=CARD, fg=TXT, insertbackground=TXT, relief="flat", wrap="none",
                    font=("Consolas", 10), padx=10, pady=8)
        ys = ttk.Scrollbar(v, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        t.insert("1.0", txt)
        t.config(state="disabled")

    # ---- Hapus dari arsip
    def do_delete():
        arc = need_arc()
        if not arc:
            return
        sel = selected_paths()
        if not sel:
            messagebox.showinfo("Info", "Pilih file atau folder yang mau dihapus dari arsip.")
            return
        if not messagebox.askyesno("Hapus dari arsip",
                                   f"Hapus {len(sel)} item dari arsip?\nArsip akan ditulis ulang."):
            return
        path, pw = arc["path"], arc["password"]

        def f():
            r = delete_from_archive(path, sel, pw)
            return {"r": r, "arc": load_archive_full(path, pw)}

        def cb(res):
            add_row("Hapus", res["r"], os.path.basename(path))
            on_opened(res["arc"], quiet=True)
            status.set(f"{len(sel)} item dihapus dari arsip.")
            burst([WARN, "#ffffff"], "DIHAPUS", WARN)
        run_task(f, "Menulis ulang arsip...", cb)

    # ---- Tambah ke arsip
    def add_items(kind):
        arc = need_arc()
        if not arc:
            return
        if kind == "files":
            paths = list(filedialog.askopenfilenames(title="Pilih file untuk ditambahkan"))
        else:
            d = filedialog.askdirectory(title="Pilih folder untuk ditambahkan")
            paths = [d] if d else []
        if not paths:
            return
        path, pw = arc["path"], arc["password"]

        def f():
            r = add_to_archive(path, paths, pw)
            return {"r": r, "arc": load_archive_full(path, pw)}

        def cb(res):
            add_row("Tambah", res["r"], os.path.basename(path))
            on_opened(res["arc"], quiet=True)
            status.set(f"{len(paths)} item ditambahkan ke arsip.")
            burst([GOOD, ACC, "#ffffff"], "DITAMBAHKAN", GOOD)
        run_task(f, "Menambahkan ke arsip...", cb)

    add_menu = tk.Menu(root, tearoff=0)
    add_menu.add_command(label="Tambah File...", command=lambda: add_items("files"))
    add_menu.add_command(label="Tambah Folder...", command=lambda: add_items("folder"))

    def show_add_menu():
        b = tb["add"]
        add_menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    # ---- Info
    def do_info():
        arc = need_arc()
        if not arc:
            return
        h = arc["header"]
        files = sum(1 for e in arc["entries"] if e["kind"] == 0)
        dirs = len(arc["entries"]) - files
        ratio = (1 - arc["file_size"] / max(h["orig"], 1)) * 100
        messagebox.showinfo("Info Arsip", (
            f"Nama arsip   : {os.path.basename(arc['path'])}\n"
            f"Lokasi       : {os.path.dirname(os.path.abspath(arc['path']))}\n"
            f"Algoritma    : {h['algo']}\n"
            f"Password     : {'Ya' if h['enc'] else 'Tidak'}\n"
            f"Isi          : {dirs} folder, {files} file\n"
            f"Ukuran asli  : {fmt_size(h['orig'])}\n"
            f"Ukuran arsip : {fmt_size(arc['file_size'])}\n"
            f"Rasio        : {ratio:.2f} % hemat\n"
            f"CRC32 data   : {h['crc']:08X}\n"
            f"Dibuat       : {fmt_time(h['mtime'])}"))

    # ---- Dialog Arsip Baru
    def new_archive_dialog():
        dlg = tk.Toplevel(root)
        dlg.title("Arsip Baru - Nama dan Parameter")
        dlg.configure(bg=BG)
        dlg.transient(root)
        dlg.resizable(False, False)
        dlg.grab_set()
        pad = tk.Frame(dlg, bg=BG, padx=18, pady=14)
        pad.pack()
        sources = []
        src = state["source"]
        if src and os.path.exists(src) and not inspect_archive(src):
            sources.append(src)
        name_var = tk.StringVar()
        algo2 = tk.StringVar(value=algo_var.get())
        pw1, pw2 = tk.StringVar(), tk.StringVar()
        del_var, ver_var, open_var = tk.BooleanVar(value=False), tk.BooleanVar(value=True), tk.BooleanVar(value=True)

        def lab(text, r):
            tk.Label(pad, text=text, bg=BG, fg=TXT, font=(FONT, 9, "bold")).grid(
                row=r, column=0, sticky="nw", pady=(8, 0))

        def suggest():
            if sources and not name_var.get().strip():
                base = os.path.splitext(os.path.basename(sources[0]))[0] if len(sources) == 1 else "Arsip"
                name_var.set(os.path.join(os.path.dirname(os.path.abspath(sources[0])),
                                          base + EXT[ALGOS[algo2.get()]]))

        lab("Nama arsip:", 0)
        fr0 = tk.Frame(pad, bg=BG)
        fr0.grid(row=0, column=1, sticky="ew", pady=(8, 0))
        tk.Entry(fr0, textvariable=name_var, bg=CARD2, fg=TXT, insertbackground=TXT, relief="flat",
                 width=58).pack(side="left", ipady=4)

        def browse():
            p = filedialog.asksaveasfilename(
                parent=dlg, title="Simpan arsip sebagai", defaultextension=EXT[ALGOS[algo2.get()]],
                filetypes=[("Berkas kompresi", "*.rle *.huff *.lz77 *.kres")])
            if p:
                name_var.set(os.path.normpath(p))
        button(fr0, "Telusuri...", browse).pack(side="left", padx=(6, 0))

        lab("Isi arsip:", 1)
        fr1 = tk.Frame(pad, bg=BG)
        fr1.grid(row=1, column=1, sticky="ew", pady=(8, 0))
        lb = tk.Listbox(fr1, height=6, width=62, bg=CARD2, fg=TXT, relief="flat", selectbackground=ACC_D,
                        highlightthickness=0, font=(FONT, 9))
        lb.pack(side="left")
        for s_ in sources:
            lb.insert("end", s_)
        fb = tk.Frame(fr1, bg=BG)
        fb.pack(side="left", padx=(6, 0), anchor="n")

        def add_src(paths):
            for p in paths:
                if not p:
                    continue
                p = os.path.normpath(p)
                if p not in sources:
                    sources.append(p)
                    lb.insert("end", p)
            suggest()

        def rm_src():
            for i in reversed(lb.curselection()):
                lb.delete(i)
                del sources[i]
        button(fb, "+ File", lambda: add_src(filedialog.askopenfilenames(parent=dlg))).pack(fill="x")
        button(fb, "+ Folder", lambda: add_src([d for d in [filedialog.askdirectory(parent=dlg)] if d])
               ).pack(fill="x", pady=4)
        button(fb, "Hapus dari daftar", rm_src).pack(fill="x")

        lab("Algoritma:", 2)
        fr2 = tk.Frame(pad, bg=BG)
        fr2.grid(row=2, column=1, sticky="w", pady=(8, 0))
        for nme in ALGOS:
            tk.Radiobutton(fr2, text=nme, value=nme, variable=algo2, bg=BG, fg=TXT, selectcolor=CARD2,
                           activebackground=BG, activeforeground=TXT, font=(FONT, 10)).pack(side="left", padx=(0, 14))

        lab("Password (opsional):", 3)
        fr3 = tk.Frame(pad, bg=BG)
        fr3.grid(row=3, column=1, sticky="w", pady=(8, 0))
        tk.Entry(fr3, textvariable=pw1, show="*", bg=CARD2, fg=TXT, insertbackground=TXT, relief="flat",
                 width=24).pack(side="left", ipady=4)
        tk.Label(fr3, text="  Ulangi:", bg=BG, fg=MUT, font=(FONT, 9)).pack(side="left")
        tk.Entry(fr3, textvariable=pw2, show="*", bg=CARD2, fg=TXT, insertbackground=TXT, relief="flat",
                 width=24).pack(side="left", padx=(6, 0), ipady=4)

        lab("Opsi:", 4)
        fr4 = tk.Frame(pad, bg=BG)
        fr4.grid(row=4, column=1, sticky="w", pady=(8, 0))
        for var, txt in ((ver_var, "Verifikasi setelah kompres (buktikan kembali 100%)"),
                         (open_var, "Buka arsip setelah dibuat"),
                         (del_var, "Hapus file asli setelah diarsipkan (hati-hati!)")):
            tk.Checkbutton(fr4, text=txt, variable=var, bg=BG, fg=TXT, selectcolor=CARD2, activebackground=BG,
                           activeforeground=TXT, font=(FONT, 9)).pack(anchor="w")

        def ok():
            if not sources:
                messagebox.showwarning("Peringatan", "Tambahkan minimal satu file atau folder.", parent=dlg)
                return
            aid = ALGOS[algo2.get()]
            out = name_var.get().strip()
            if not out:
                suggest()
                out = name_var.get().strip()
            if pw1.get() != pw2.get():
                messagebox.showwarning("Peringatan", "Password dan ulangannya tidak sama.", parent=dlg)
                return
            if not out.lower().endswith(KNOWN_EXT):
                out += EXT[aid]
            out = os.path.normpath(out)
            if os.path.exists(out) and not messagebox.askyesno(
                    "Timpa?", "Arsip dengan nama itu sudah ada. Timpa?", parent=dlg):
                return
            if del_var.get() and not messagebox.askyesno(
                    "Konfirmasi", "File/folder asli akan DIHAPUS setelah arsip dibuat. Lanjutkan?", parent=dlg):
                return
            pw, ver, dele, openv = pw1.get() or None, ver_var.get(), del_var.get(), open_var.get()
            srcs = list(sources)
            dlg.destroy()

            def f():
                return make_archive(srcs, aid, out_path=out, password=pw, verify=ver, delete_source=dele)

            def cb(r):
                add_row("Buat Arsip", r, os.path.basename(out))
                extra = "Terenkripsi dengan password. " if pw else ""
                if r.get("verified") is True:
                    extra += "Verifikasi: identik 100%."
                show_result(r, extra)
                status.set("Arsip dibuat: " + r["path"])
                burst([ALGO_COL[r["algo"]], GOOD, "#ffffff"], "ARSIP DIBUAT", GOOD)
                if openv:
                    open_archive(r["path"], pw)
            run_task(f, "Membuat arsip...", cb)

        bt = tk.Frame(pad, bg=BG)
        bt.grid(row=5, column=0, columnspan=2, sticky="e", pady=(14, 0))
        button(bt, "Batal", dlg.destroy).pack(side="right")
        button(bt, "Buat Arsip", ok, "primary").pack(side="right", padx=8)
        suggest()

    tree3.bind("<Double-1>", lambda e: on_dbl())
    tree3.bind("<Delete>", lambda e: do_delete())
    tree3.bind("<F3>", lambda e: do_view())

    def on_dbl():
        sel = tree3.selection()
        if not sel:
            return
        iid = sel[0]
        if iid == "up":
            go_up()
        elif iid.startswith("d:"):
            arcs["cwd"] += iid[2:] + "/"
            refresh_list()
        else:
            do_view()

    ctx = tk.Menu(root, tearoff=0)
    ctx.add_command(label="Lihat", command=lambda: do_view())
    ctx.add_command(label="Ekstrak ke...", command=lambda: extract_to())
    ctx.add_command(label="Hapus dari arsip", command=lambda: do_delete())

    def show_ctx(ev):
        iid = tree3.identify_row(ev.y)
        if iid and iid not in tree3.selection():
            tree3.selection_set(iid)
        if arcs["arc"]:
            ctx.tk_popup(ev.x_root, ev.y_root)
    tree3.bind("<Button-3>", show_ctx)

    tbtn("new", "+ Arsip Baru", lambda: new_archive_dialog(), "primary")
    tbtn("open", "Buka Arsip", lambda: open_archive())
    tbtn("add", "Tambah", lambda: show_add_menu())
    tbtn("ext", "Ekstrak ke...", lambda: extract_to())
    tbtn("exth", "Ekstrak Di Sini", lambda: extract_to(here=True))
    tbtn("test", "Uji", lambda: do_test())
    tbtn("view", "Lihat", lambda: do_view())
    tbtn("delete", "Hapus", lambda: do_delete())
    tbtn("info", "Info", lambda: do_info())
    refresh_toolbar()
    refresh_list()

    # ================= TAB 2 (panduan) =================
    gt = tk.Text(tab2, bg=CARD, fg=TXT, relief="flat", wrap="word", padx=26, pady=18,
                 font=(FONT, 10), borderwidth=0, highlightthickness=1, highlightbackground=BORDER,
                 spacing3=4)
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
        refresh_toolbar(busy)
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

    def run_task(func, msg, cb):
        set_busy(True)
        status.set(msg)

        def worker():
            try:
                q.put(("ok", cb, func()))
            except Exception as e:  # noqa: BLE001
                q.put(("err", cb, str(e)))
        threading.Thread(target=worker, daemon=True).start()

    def do_compress():
        if not need_source():
            return
        src, algo, ver = state["source"], ALGOS[algo_var.get()], verify_var.get()

        def f():
            r = compress_path(src, algo, verify=ver)
            return {"kind": "compress", "rows": [("Kompres", r)], "name": os.path.basename(src)}
        run_task(f, "Mengompres... (file besar bisa memakan waktu, mohon tunggu)", handle)

    def do_decompress():
        if not need_source():
            return
        src = state["source"]
        if os.path.isdir(src) or not inspect_archive(src):
            messagebox.showwarning(
                "Peringatan", "Berkas ini bukan hasil kompresi aplikasi ini.\n"
                "Pilih berkas .rle / .huff / .lz77 lewat tombol 'Berkas Terkompres'.")
            return

        pw = None
        if inspect_archive(src)["encrypted"]:
            pw = ask_password()
            if pw is None:
                return

        def f():
            r = decompress_file(src, password=pw)
            return {"kind": "decompress", "rows": [("Dekompres", r)], "name": os.path.basename(src)}
        run_task(f, "Mendekompres dan memverifikasi CRC32...", handle)

    def do_compare():
        if not need_source():
            return
        src = state["source"]

        def f():
            rows = [("Bandingkan", compress_path(src, aid, save=False)) for aid in ALGOS.values()]
            return {"kind": "compare", "rows": rows, "name": os.path.basename(src)}
        run_task(f, "Membandingkan 3 algoritma...", handle)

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
                kind, cb, val = q.get_nowait()
                set_busy(False)
                if kind == "ok":
                    cb(val)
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
    # ================= MENU, PINTASAN, SPLASH =================
    # pintasan keyboard
    root.bind("<Control-n>", lambda e: new_archive_dialog())
    root.bind("<Control-o>", lambda e: open_archive())

    def show_splash():
        """Layar loading saat aplikasi dibuka."""
        sp = tk.Toplevel(root)
        sp.overrideredirect(True)
        sp.configure(bg=BAN1)
        sw, sh = 560, 330
        sp.geometry(f"{sw}x{sh}+{(sp.winfo_screenwidth() - sw) // 2}+{(sp.winfo_screenheight() - sh) // 2}")
        try:
            sp.attributes("-topmost", True)
        except tk.TclError:
            pass
        cv = tk.Canvas(sp, width=sw, height=sh, bg=BAN1, highlightthickness=0)
        cv.pack()
        draw_gradient(cv, sw, sh, BAN1, BAN2, steps=70)
        total = 80
        msgs = [(0.00, "Memuat modul RLE..."), (0.22, "Menyiapkan Huffman..."),
                (0.45, "Menyiapkan LZ77..."), (0.68, "Menyusun antarmuka..."),
                (0.90, "Hampir siap...")]
        outs = ["#FBBF24", "#C4B5FD", "#5EEAD4"]
        blocks = [{"x": -0.1 * i, "dy": random.uniform(-26, 26)} for i in range(8)]

        def frame(i=0):
            cv.delete("fx")
            p = i / total
            e = 1 - (1 - min(p, 1.0)) ** 2
            mid = 108
            cx1, cx2 = sw * 0.30, sw * 0.52
            cv.create_line(cx1, mid - 34, cx2, mid - 10, fill="#E0E7FF", width=3, tags="fx")
            cv.create_line(cx1, mid + 34, cx2, mid + 10, fill="#E0E7FF", width=3, tags="fx")
            for b in blocks:
                b["x"] += 0.018
                if b["x"] > 1.05:
                    b["x"] = -0.05
                    b["dy"] = random.uniform(-26, 26)
                x = b["x"]
                t = clamp((x - 0.30) / 0.22, 0.0, 1.0)
                s = 26 + (9 - 26) * t
                dy = b["dy"] * (1 - 0.8 * t)
                col = "#CBD5E1" if t < 0.5 else outs[int(x * 10) % 3]
                bx, by = x * sw, mid + dy
                cv.create_rectangle(bx - s / 2, by - s / 2, bx + s / 2, by + s / 2, fill=col, outline="",
                                    tags="fx")
            cv.create_text(sw / 2, 184, text="Kompres Berkas", fill="#FFFFFF", font=(FONT, 24, "bold"), tags="fx")
            cv.create_text(sw / 2, 214, text="RLE   •   Huffman   •   LZ77", fill="#C7D2FE", font=(FONT, 10),
                           tags="fx")
            bx0, bx1, by0 = 80, sw - 80, 254
            cv.create_rectangle(bx0, by0, bx1, by0 + 6, fill="#5B63B7", outline="", tags="fx")
            cv.create_rectangle(bx0, by0, bx0 + (bx1 - bx0) * e, by0 + 6, fill="#FFFFFF", outline="", tags="fx")
            label = msgs[0][1]
            for th, tx in msgs:
                if p >= th:
                    label = tx
            cv.create_text(bx0, by0 + 26, anchor="w", text=label, fill="#C7D2FE", font=(FONT, 9), tags="fx")
            cv.create_text(bx1, by0 + 26, anchor="e", text=f"{int(e * 100)}%", fill="#FFFFFF",
                           font=(FONT, 9, "bold"), tags="fx")
            if i >= total:
                sp.destroy()
                root.deiconify()
                root.lift()
                return
            if i > total - 8:
                try:
                    sp.attributes("-alpha", max(0.0, (total - i) / 8))
                except tk.TclError:
                    pass
            root.after(30, frame, i + 1)
        frame()

    pager_select(tab1)
    next_tip()
    show_splash()
    root.mainloop()


# ======================================================================
# CLI
# ======================================================================
def run_cli(argv):
    usage = __doc__.split("Cara pakai:")[1]
    argv = list(argv)
    pw = None
    if "-p" in argv:
        i = argv.index("-p")
        pw = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
    if len(argv) < 2:
        print("Cara pakai:" + usage)
        return
    cmd = argv[0].lower()
    try:
        if cmd == "c" and len(argv) >= 3:
            algo = {k.lower(): v for k, v in ALGOS.items()}.get(argv[-1].lower())
            if not algo:
                print("Algoritma harus: rle, huffman, atau lz77")
                return
            r = make_archive(argv[1:-1], algo, password=pw, verify=True)
        elif cmd == "d":
            r = decompress_file(argv[1], password=pw)
        elif cmd == "l":
            arc = load_archive(argv[1], pw)
            for e in arc["entries"]:
                print(f"{'<DIR>' if e['kind'] else fmt_size(e['size']):>12}  {e['path']}")
            return
        elif cmd == "t":
            t = test_archive(argv[1], pw)
            print(f"OK: {t['files']} file, {t['dirs']} folder, {fmt_size(t['bytes'])}, algoritma {t['algo']}")
            return
        else:
            print("Cara pakai:" + usage)
            return
    except ArchiveError as e:
        print("Error:", e)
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
