"""The GUI fonts the server sends the client (S.FONT; My Account > Font; users.font).

Each font is a text file here, drawn as pixel art (see classic.txt): the 95 printable ASCII
characters, 8x8. The client has Classic built in (it shows it until the server says otherwise,
on the sign-on screen too); clients from FONT_BUILD take any of them from the server, so a new
font, or a better letter, needs no new client: add or edit a file and list it in FONTS.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = [("classic", "Classic"), ("sans", "Sans")]     # users.font: the index; 0 = built in
NAMES = [name for _, name in FONTS]
FONT_BUILD = 6           # the first client build that knows S.FONT
FONT_BYTES = 768         # ASCII 32-127, 8 bytes a glyph (bit 7 = the left pixel); 127 blank


def parse(text, where="font"):
    """A font file -> its 768 bytes."""
    glyphs, cur = {}, None
    for n, line in enumerate(text.splitlines(), 1):
        line = line.rstrip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("="):
            cur = " " if line == "=space" else line[1:]
            if len(cur) != 1 or not " " <= cur <= "~" or cur in glyphs:
                raise ValueError("%s line %d: a glyph %r" % (where, n, line))
            glyphs[cur] = []
            continue
        if cur is None or len(line) > 8 or set(line) - set("#.") or len(glyphs[cur]) == 8:
            raise ValueError("%s line %d: %r" % (where, n, line))
        glyphs[cur].append(sum(0x80 >> x for x, ch in enumerate(line) if ch == "#"))
    missing = [chr(c) for c in range(32, 127) if chr(c) not in glyphs]
    if missing:
        raise ValueError("%s: no glyph for %s" % (where, " ".join(missing)))
    data = bytearray()
    for c in range(32, 127):
        rows = glyphs[chr(c)]
        data += bytes(rows) + bytes(8 - len(rows))
    return bytes(data + bytes(8))


def _load():
    out = []
    for key, _ in FONTS:
        path = os.path.join(HERE, key + ".txt")
        with open(path, encoding="ascii") as f:
            out.append(parse(f.read(), key + ".txt"))
    return out


DATA = _load()           # FONTS' bytes, in order (read once, at start-up)


def font_bytes(index):
    return DATA[index if 0 <= index < len(DATA) else 0]
