"""Reading a file out of a D81 disk image (the 1581's format): the client's own disk, for the
VERSION file build.bat puts on it (updates.py). And making one (make_d81): a picture saved to
the client's SD card goes in a new D81 (the client writes only disk images there).

A D81 is 80 tracks of 40 sectors of 256 bytes; track t sector s is at ((t - 1) * 40 + s) * 256.
The directory starts at track 40 sector 3: 8 entries of 32 bytes a sector (type, the first
track / sector, a 16-character name padded with $A0), sectors chained by their first two
bytes; a file's sectors likewise (next track 0: the second byte is the last byte used).
"""

D81_SIZES = (819200, 822400)             # (822400: with error bytes)
TRACKS, SECTORS = 80, 40


def _sector(img, t, s):
    if not (1 <= t <= TRACKS and 0 <= s < SECTORS):
        raise ValueError("track %d sector %d isn't on a D81" % (t, s))
    off = ((t - 1) * SECTORS + s) * 256
    return img[off:off + 256]


def _name(raw):
    return bytes(raw).rstrip(b"\xa0").decode("latin-1").upper()


def files(img):
    """[(name, type byte, first track, first sector)] for the directory's files."""
    if len(img) not in D81_SIZES:
        raise ValueError("not a D81 image (%d bytes)" % len(img))
    out, seen = [], set()
    t, s = 40, 3
    while t and (t, s) not in seen:
        seen.add((t, s))
        sec = _sector(img, t, s)
        for i in range(8):
            e = sec[i * 32:i * 32 + 32]
            if e[2] & 0x07:                  # (0: deleted / unused)
                out.append((_name(e[5:21]), e[2], e[3], e[4]))
        t, s = sec[0], sec[1]
    return out


def read(img, name):
    """The bytes of file `name` (any case), or None if the disk has none."""
    entry = next((f for f in files(img) if f[0] == name.upper()), None)
    if entry is None:
        return None
    data, seen = bytearray(), set()
    t, s = entry[2], entry[3]
    while t and (t, s) not in seen:
        seen.add((t, s))
        sec = _sector(img, t, s)
        if sec[0]:
            data += sec[2:]
        else:
            data += sec[2:sec[1] + 1]
        t, s = sec[0], sec[1]
    return bytes(data)


# ---- making a new one ----
#
#   image = make_d81("PICTURES", [("TUTORIAL.IFF", "PRG", data)])
#
# Track 40 holds the header (sector 0), the BAM (1: tracks 1-40, 2: tracks 41-80; per track a
# free count and 5 bytes of bits, set = free, sector 0 = bit 0 of the first) and the directory
# (from sector 3). Files take sectors from track 1 up, 254 bytes each. Names are PETSCII as
# plain upper-case ASCII (A-Z show as capitals), padded with $A0. Checked with c1541 (-dir,
# -validate, -read).

DIR_TRACK = 40
DATA = 254                                # a file's bytes a sector
FILE_TYPES = {"SEQ": 0x81, "PRG": 0x82, "USR": 0x83}
FREE_BLOCKS = (TRACKS - 1) * SECTORS      # 3,160 (track 40 is the directory's)
DIR_ENTRIES = (SECTORS - 3) * 8           # 296


class D81Error(ValueError):
    pass


def _at(t, s):
    return ((t - 1) * SECTORS + s) * 256


def _petscii(name, n=16):
    raw = name.upper().encode("ascii", "replace")[:n]
    return raw + b"\xa0" * (n - len(raw))


def blocks(size):
    """Sectors a file of `size` bytes takes (an empty one: one)."""
    return max(1, -(-size // DATA))


def make_d81(disk_name, entries, disk_id="MN"):
    """A new image's 819,200 bytes holding entries [(name, "PRG" / "SEQ" / "USR", data)].
    D81Error if they don't fit."""
    if sum(blocks(len(d)) for _n, _t, d in entries) > FREE_BLOCKS:
        raise D81Error("That doesn't fit on a 1581 disk.")
    if len(entries) > DIR_ENTRIES:
        raise D81Error("Too many files for one disk.")
    img = bytearray(D81_SIZES[0])
    free = [(t, s) for t in range(1, TRACKS + 1) if t != DIR_TRACK for s in range(SECTORS)]
    used = set()
    dirents = []
    for name, ftype, data in entries:
        n = blocks(len(data))
        chain, free = free[:n], free[n:]
        for i, (t, s) in enumerate(chain):
            part = data[i * DATA:(i + 1) * DATA]
            o = _at(t, s)
            img[o], img[o + 1] = chain[i + 1] if i + 1 < n else (0, len(part) + 1)
            img[o + 2:o + 2 + len(part)] = part
            used.add((t, s))
        dirents.append((FILE_TYPES[ftype], chain[0], _petscii(name), n))
    ident = disk_id.upper().encode("ascii", "replace")[:2].ljust(2, b"0")
    o = _at(DIR_TRACK, 0)                                  # the header
    img[o:o + 3] = bytes([DIR_TRACK, 3, 0x44])
    img[o + 4:o + 20] = _petscii(disk_name)
    img[o + 20:o + 22] = b"\xa0\xa0"
    img[o + 22:o + 24] = ident
    img[o + 24:o + 29] = b"\xa03D\xa0\xa0"
    for half, (first, link) in enumerate(((1, (DIR_TRACK, 2)), (41, (0, 0xFF)))):   # the BAM
        o = _at(DIR_TRACK, 1 + half)
        img[o:o + 6] = bytes([link[0], link[1], 0x44, 0xBB]) + ident
        img[o + 6] = 0xC0
        for i in range(40):
            t = first + i
            free_s = [s for s in range(SECTORS) if t != DIR_TRACK and (t, s) not in used]
            p = o + 16 + i * 6
            img[p] = len(free_s)
            img[p + 1:p + 6] = sum(1 << s for s in free_s).to_bytes(5, "little")
    n_dir = max(1, -(-len(dirents) // 8))                  # the directory
    for k in range(n_dir):
        s = 3 + k
        o = _at(DIR_TRACK, s)
        img[o], img[o + 1] = (DIR_TRACK, s + 1) if k + 1 < n_dir else (0, 0xFF)
        for j, (ftype, (t, s0), name, n) in enumerate(dirents[k * 8:k * 8 + 8]):
            e = o + j * 32
            img[e + 2], img[e + 3], img[e + 4] = ftype, t, s0
            img[e + 5:e + 21] = name
            img[e + 30:e + 32] = n.to_bytes(2, "little")
    return bytes(img)
