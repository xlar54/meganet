"""Pictures from web pages: the Web Browser's [ Picture n ] buttons (webtext.picture_button).

A click fetches the picture (webtext.fetch_raw: the browser's own rules, private networks
refused), decodes it with Pillow (PNG, JPEG, GIF, BMP, WebP...), makes it an IFF-style
picture (gallery.iff.Image) of at most 255 colours, converts that for the client's screen
(gallery.picture.to_screen) and shows it over the whole screen (S.PICTURE), as the Art
Gallery does. A window says how it's going (Getting, Converting, Sending, with a bar) and
can Cancel it; any key or click on the picture puts the desktop and the browser back.

Pillow is the only library the server needs beyond Python's own; without it a click says
the server can't show pictures.
"""

import asyncio
import io
import os
import re
import urllib.parse

from .. import permissions as perms
from ..protocol import S, Writer, WFlag, GFlag, Caps, PIC_HIRES, RESOURCE_SIZE
from ..session import resource_messages
from ..ui import Window, Label, Progress, add_buttons, MARGIN
from ..gallery import BUFFERS, PACE, WIN_LOADING
from ..gallery import picture as pic
from ..gallery.iff import Image as IFFImage, write_ilbm
from . import webtext

IMAGE_MAX_BYTES = 3_000_000      # a picture's file at most (bigger: refused, not cut)
MAX_PIXELS = 30_000_000          # its pixels at most (Pillow refuses a "decompression bomb")
WORK_W, WORK_H = 640, 400        # shrunk to this first: the screen shows no more
SLOT = BUFFERS[0]                # the client's picture buffer (the gallery's first)
WEB_GALLERY = "Web Pictures"     # where S on a picture saves it (made the first time)
WEB_GALLERY_ABOUT = "Pictures saved from the Web Browser (S on a picture)."
TITLE_MAX = 24                   # a gallery picture's title (gallery/paint.py's)
# The hint over the picture (the server's two sprites): "S to" / "save", white on blue
HINT_SLOT = 13                   # its pixels' resource slot (1 chess, 2-7 the gallery, 8 One,
HINT_KEY = ("web hint", 1)       # 9 poker, 10 SID, 11 blackjack, 12 tanks)
HINT_LINES = ("S to", "save")
HINT_W, HINT_H = 32, 20          # sprite pixels (2 screen pixels across each)
HINT_COLOURS = (1, 252)          # white letters (GUI entry 1) on the fixed blue (game colour)


def hint_bitmap():
    """The hint's pixels: HINT_W x HINT_H bytes, palette indexes (HINT_COLOURS), the letters
    from the client's Classic font."""
    from .. import fonts
    font = fonts.font_bytes(0)
    white, blue = HINT_COLOURS
    px = bytearray([blue]) * (HINT_W * HINT_H)
    for line, text in enumerate(HINT_LINES):
        top = 2 + line * 9
        for i, ch in enumerate(text[:HINT_W // 8]):
            glyph = font[(ord(ch) - 32) * 8:(ord(ch) - 32) * 8 + 8]
            for row, bits in enumerate(glyph):
                for col in range(8):
                    if bits & (0x80 >> col):
                        px[(top + row) * HINT_W + i * 8 + col] = white
    return bytes(px)


def decode(data):
    """A picture file's bytes -> an iff.Image (at most 255 colours, square pixels) for
    gallery.picture.to_screen. WebError with a message for the user if it can't be."""
    try:
        from PIL import Image
    except ImportError:
        raise webtext.WebError("The server can't show pictures (it has no Pillow).") from None
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise webtext.WebError("That picture is too big to show.")
        im.draft("RGB", (WORK_W, WORK_H))       # (a JPEG decodes smaller, much faster)
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")             # (see-through parts: on white)
            back = Image.new("RGB", im.size, (255, 255, 255))
            back.paste(im, mask=im.getchannel("A"))
            im = back
        else:
            im = im.convert("RGB")
        im.thumbnail((WORK_W, WORK_H))
        q = im.quantize(colors=pic.PIC_COLOURS, dither=Image.Dither.FLOYDSTEINBERG)
        flat = q.getpalette()[:3 * pic.PIC_COLOURS]
        palette = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        return IFFImage(q.width, q.height, palette=palette, pixels=q.tobytes(),
                        aspect=(10, 11))       # (square pixels: a lores pixel's own aspect)
    except webtext.WebError:
        raise
    except Exception:                          # (Pillow's errors vary by format)
        raise webtext.WebError("That picture can't be read.") from None


class WebPicture:
    """One picture being got and shown for one session (session.picture while it runs, so
    C.PIC_KEY comes here)."""

    def __init__(self, browser, tab, alt, url):
        self.browser, self.tab = browser, tab
        self.session = tab.session
        self.alt, self.url = alt, url
        self.win = self.bar = self.status = None
        self.showing = False
        self.hint_on = False             # the "S to save" sprites showing
        self.over = False
        self.task = None
        self.img = None

    def start(self):
        session = self.session
        if not (getattr(session, "caps", 0) & Caps.PICTURE):
            return session.alert("Web Browser", "Your MegaNet client can't show pictures.")
        if session.picture is not None:                 # (an Art Gallery picture: it goes)
            session.picture.end()
        session.picture = self
        session.log("web: picture %s" % self.url)
        self._window()
        self.task = asyncio.get_running_loop().create_task(self._run())
        return None

    def _window(self):
        win = Window.centred("Picture", 300, 68, win_id=WIN_LOADING,
                             flags=WFlag.MODAL | WFlag.CLOSE, on_close=self._closed)
        self.status = win.add(Label(MARGIN, 4, 300 - 2 * MARGIN, 10, "Getting the picture..."))
        self.bar = win.add(Progress(MARGIN, 18, 300 - 2 * MARGIN))
        win.add(Label(MARGIN, 34, 300 - 2 * MARGIN, 10, "Then S saves it to the Art Gallery."))
        add_buttons(win, [("Cancel", lambda b: self.end(), GFlag.CLOSES)], centre=True)   # (gone
                                                    # at once on the client: see GFlag.CLOSES)
        self.win = win
        win.show(self.session)

    def say(self, text, percent=None):
        if self.win is not None and self.win.shown:
            self.status.set_text(text[:35])
            if percent is not None:
                self.bar.set_percent(percent)

    async def _run(self):
        session = self.session
        try:
            got = await asyncio.to_thread(webtext.fetch_raw, self.url, accept="image/*",
                                          jar=self.tab.jar, max_bytes=IMAGE_MAX_BYTES)
            if got.note:
                raise webtext.WebError("That picture is too big (over %d KB)."
                                       % (IMAGE_MAX_BYTES // 1000))
            if not got.ctype.startswith("image/") or got.ctype == "image/svg+xml":
                raise webtext.WebError("That isn't a picture the server can show (%s)."
                                       % got.ctype)
            self.say("Converting it...", 10)
            img = await asyncio.to_thread(decode, got.data)
            screen = await asyncio.to_thread(pic.to_screen, img)
            self.img = img                               # (S saves it to the Art Gallery)
        except asyncio.CancelledError:
            return
        except webtext.WebError as e:
            session.warn("web picture %s: %s" % (self.url, e))
            return self.end(str(e))
        if self.over:
            return None
        self.say("Sending it...", 20)
        parts = [(SLOT + i, screen.data[i * RESOURCE_SIZE:(i + 1) * RESOURCE_SIZE])
                 for i in range(2 if screen.mode == PIC_HIRES else 1)]
        msgs, base = [], 0
        for slot, data in parts:
            session.resources.pop(slot, None)            # (half sent: not there)
            msgs += [(base + done, t, w) for done, t, w in resource_messages(slot, data, True)]
            base += len(data)
        try:
            for done, t, w in msgs:
                await session.drained_to(PACE)          # (a Cancel stops it within PACE bytes)
                if self.over or session.closed:
                    return None
                session.send(t, w)
                self.say("Sending it...", 20 + 80 * done // base)
        except asyncio.CancelledError:
            return None
        if self.win is not None:
            win, self.win = self.win, None
            win.close()
        w = Writer().u8(SLOT).u8(screen.mode).u8(screen.border).u8(len(screen.palette))
        for r, g, b in screen.palette:
            w.u8(r).u8(g).u8(b)
        session.send(S.PICTURE, w)
        self.showing = True
        self.hint_on = self._hint()
        return None

    def _hint(self):
        """"S to / save" in a small badge at the picture's bottom right: the server's two
        sprites (Caps.SPRITES; their own palette bank, so the picture's colours don't touch
        them), over the browser's window (open behind the picture). True if shown."""
        session, win = self.session, self.tab.win
        if win is None or not (getattr(session, "caps", 0) & Caps.SPRITES):
            return False
        if session.resources.get(HINT_SLOT) != HINT_KEY:
            for _, t, w in resource_messages(HINT_SLOT, hint_bitmap(), True):
                session.send(t, w)
            session.resources[HINT_SLOT] = HINT_KEY
        x, y = win.w - 2 * HINT_W - 8, win.h - HINT_H - 4    # (its client area's bottom right;
        shown = False                                        #  a sprite pixel: 2 across)
        for n in range(2):                       # (16 sprite pixels each: 4 letters in all)
            shown |= session.sprite_show(n, win, HINT_SLOT, n * 16, 16, HINT_H,
                                         (x + n * 32, y), HINT_COLOURS, stride=HINT_W)
        return shown

    def on_key(self, key):
        """S on the picture: saved to the Art Gallery's Web Pictures, then back to the
        browser; any other key or click: just back."""
        if not self.showing:
            return None
        if key in (ord("s"), ord("S")):
            return self.end(self.save())
        return self.end()

    def save(self):
        """The picture (as shown: 255 colours) into the Art Gallery's WEB_GALLERY, made the
        first time, as an IFF file like any other; what to tell the user."""
        session = self.session
        server = session.server
        if not session.can(perms.GALLERY_UPLOAD):
            return "Your account can't add pictures to the Art Gallery."
        db, area = server.db, server.screens.gallery
        g = next((g for g in db.galleries() if g["title"].lower() == WEB_GALLERY.lower()), None)
        gid = g["id"] if g else db.create_gallery(WEB_GALLERY, WEB_GALLERY_ABOUT)
        if gid is None:
            return "The Art Gallery couldn't take it."
        img = self.img
        title = self.title()
        desc = "\n".join(["Saved from the web by %s:" % session.user] +
                         [self.url[i:i + 40] for i in range(0, min(len(self.url), 240), 40)])
        pid = db.add_gallery_picture(gid, title, desc, img.w, img.h, img.colours_used(),
                                     session.user_id)
        rel = "%d/%d.iff" % (gid, pid)
        try:
            os.makedirs(os.path.dirname(area.full_path(rel)), exist_ok=True)
            with open(area.full_path(rel), "wb") as f:
                f.write(write_ilbm(img))
        except OSError as e:
            db.delete_gallery_picture(pid)
            session.warn("web picture not saved: %s" % e)
            return "The server couldn't save it."
        db.set_gallery_picture_path(pid, rel)
        session.log("saved web picture %s as galleries/%s (%s)" % (title, rel, self.url))
        area.changed()
        server.screens.live.say("New in the Art Gallery: %s, saved by %s" % (title, session.user),
                                can=lambda v: v.can(perms.GALLERY_VIEW))
        return "Saved in the Art Gallery: %s" % title

    def title(self):
        """Its title in the gallery: the page's alt text, or its file's name, or "Picture"."""
        text = self.alt
        if not text:
            name = urllib.parse.unquote(urllib.parse.urlparse(self.url).path.rsplit("/", 1)[-1])
            text = os.path.splitext(name)[0].replace("_", " ").replace("-", " ")
        text = re.sub(r"\s+", " ", webtext.ascii_text(text)).strip() or "Picture"
        return text[:TITLE_MAX].rstrip()

    def _closed(self, window):
        self.win = None
        self.end()

    def stop(self):
        """Gone without a word (the connection went)."""
        self.over = True
        if self.task is not None:
            self.task.cancel()
        if self.hint_on and not self.session.closed:
            self.session.sprite_off()
        self.hint_on = False
        if self.session.picture is self:
            self.session.picture = None

    def end(self, text=None):
        if self.over:
            return None
        self.stop()
        if self.showing:
            self.session.send(S.PICTURE_END)
            self.showing = False
        if self.win is not None:
            win, self.win = self.win, None
            win.close()
        if text and self.tab.win is not None and self.tab.win.shown:
            self.tab.title.set_text(text[:self.tab.title.w // 8])   # (its own width: not
                                                                    # into the Links label)
        return None
