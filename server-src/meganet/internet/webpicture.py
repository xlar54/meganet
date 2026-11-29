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

from ..protocol import S, Writer, WFlag, GFlag, Caps, PIC_HIRES, RESOURCE_SIZE
from ..session import resource_messages
from ..ui import Window, Label, Progress, add_buttons, MARGIN
from ..gallery import BUFFERS, PACE, WIN_LOADING
from ..gallery import picture as pic
from ..gallery.iff import Image as IFFImage
from . import webtext

IMAGE_MAX_BYTES = 3_000_000      # a picture's file at most (bigger: refused, not cut)
MAX_PIXELS = 30_000_000          # its pixels at most (Pillow refuses a "decompression bomb")
WORK_W, WORK_H = 640, 400        # shrunk to this first: the screen shows no more
SLOT = BUFFERS[0]                # the client's picture buffer (the gallery's first)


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
        self.over = False
        self.task = None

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
        win = Window.centred("Picture", 300, 54, win_id=WIN_LOADING,
                             flags=WFlag.MODAL | WFlag.CLOSE, on_close=self._closed)
        self.status = win.add(Label(MARGIN, 4, 300 - 2 * MARGIN, 10, "Getting the picture..."))
        self.bar = win.add(Progress(MARGIN, 18, 300 - 2 * MARGIN))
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
        return None

    def on_key(self, key):
        """Any key or click on the picture: back to the browser."""
        if self.showing:
            self.end()

    def _closed(self, window):
        self.win = None
        self.end()

    def stop(self):
        """Gone without a word (the connection went)."""
        self.over = True
        if self.task is not None:
            self.task.cancel()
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
            self.tab.title.set_text(text[:60])
        return None
