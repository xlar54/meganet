"""Internet > Web Browser: web pages as text (webtext.py), for MEGA65 screens.

The window (57, 624x166): an address box with Go and Back, the page's title, its text on the
left (wrapped to the view, PAGE_LINES lines a page, Prev Page / Next Page for the rest), and
its links on the right: link n is marked [n] in the text, and a click on it in the list
opens it. Words that aren't an address are a search (webtext.SEARCH_URL). A page's forms
come after its links ("Form n: ...", marked [Form n] in the text): a click opens Fill In (a
window of real boxes, drop-downs and check boxes), and its buttons send the form as a browser
would (GET or POST, hidden fields too) and show the answer. Each window keeps the sites'
cookies while it's open, so a site's sign-in can work; what's typed is never logged.

Pages load in the background: the window says "Loading ...", and the session can still do
anything else; another Go while one loads replaces it. Each URL opened goes in the Server
Log (area "internet"). No JavaScript, no pictures, no file uploads.
"""

import asyncio
import http.cookiejar

from .. import permissions
from ..protocol import (GFlag, WFlag, CLIENT_MAX_H, LINKS_BUILD, BOLD_BUILD, VIEW_COLS_OLD,
                        VIEW_COLS_BUILD)
from ..ui import (Window, Label, TextBox, Password, TextView, TextArea, ListBox, DropDown,
                  CheckBox, Button, MARGIN, SCROLLBAR_W, CHAR_W)
from . import webtext
from .base import Integration

WEB = permissions.register("internet.web", "Browse the web (text)", like="internet.use")
WIN_WEB = 57
WIN_W, WIN_H = 624, 166
TEXT_W = 424                     # the page's text view (50 characters a line)
# ... with the links list hidden: the window's whole width (73 characters), or for clients
# before VIEW_COLS_BUILD as wide as their lines go (63)
TEXT_W_FULL = WIN_W - 2 * MARGIN
TEXT_W_WIDE = VIEW_COLS_OLD * CHAR_W + TextView.PAD + SCROLLBAR_W
PAGE_LINES = 120                 # lines a page (the client's text views keep 128)
HISTORY = 20                     # pages Back remembers (their text is kept: no reload)
FORM_W = 520                     # the Fill In window
FORM_LABEL_W = 152               # its labels (19 characters), then the boxes
FORM_BOX_X = 8 + FORM_LABEL_W + 8
FORM_BOX_W = FORM_W - FORM_BOX_X - 8
FORM_AREA_H = 40                 # a text area's height
FORM_ROWS_H = CLIENT_MAX_H - 40  # room for the fields (then the status line and buttons)
FORM_BUTTONS = 3                 # a form's own buttons shown (then Cancel)
HOME = [
    "Type an address and click Go (or press RETURN):",
    "",
    "  example.com",
    "  en.wikipedia.org/wiki/Commodore_65",
    "",
    "or some words to search the web for them.",
    "",
    "Pages come as text: no pictures, no JavaScript.",       # (50 characters at most: the
    "Links are blue and numbered [1], [2]...: click",        # text view's width)
    "one in the text or in the list on the right.",
    "Hide Links makes the text wider.",
]


class Tab:
    """One user's browser window and where it is."""

    def __init__(self, session):
        self.session = session
        self.win = None
        self.page = None             # the webtext.Page shown, None = the start page
        self.lines = HOME
        self.at = 0                  # first line shown
        self.history = []            # pages before this one
        self.loading = None          # the asyncio.Task fetching, if any
        self.full_url = ""           # the address box's whole URL (it shows 63 characters)
        self.generation = 0          # bumped per load: a stale result is dropped
        self.jar = http.cookiejar.CookieJar()   # the sites' cookies, while the window is open
        self.form_win = None         # the Fill In window, if open
        self.wide = False            # the links list hidden (Hide Links), the text wider
        self.cols = None             # the width the page's lines were wrapped to


class WebBrowser(Integration):
    name = "Web Browser"
    description = "Web pages as text, with their links."
    permission = WEB
    order = 10

    def __init__(self, server):
        super().__init__(server)
        self.tabs = {}               # session -> Tab
        self.fetch = webtext.fetch   # (tests replace it)

    # ---- the window ----

    def open(self, session):
        tab = self.tabs.get(session)
        if tab is None:
            tab = self.tabs[session] = Tab(session)
        self._window(tab)
        return None

    def open_url(self, session, url):
        """The browser (opened, or brought to the front) going to `url`: a link clicked
        somewhere else, such as a chat message."""
        self.open(session)
        return self.go(self.tabs[session], url)

    def _window(self, tab):
        win = Window("Web Browser", 4, 13, WIN_W, WIN_H, win_id=WIN_WEB,
                     on_close=lambda w: self._closed(tab))
        win.add(Label(MARGIN, 4, 64, 10, "Address:"))
        typed = tab.address.value if getattr(tab, "address", None) else None  # (Hide Links:
        tab.address = win.add(TextBox(72, 2, 392, 12,                         # what's typed
                                      typed if typed is not None else tab.full_url[:63]))  # stays)
        win.add(Button(472, 0, 72, 16, "Go", GFlag.DEFAULT, on_click=lambda b: self.go(tab)))
        tab.back_b = win.add(Button(552, 0, 72, 16, "Back", on_click=lambda b: self.back(tab)))
        text_w = TEXT_W
        if tab.wide:
            text_w = (TEXT_W_FULL if (tab.session.build or 0) >= VIEW_COLS_BUILD
                      else TEXT_W_WIDE)
        tab.title = win.add(Label(MARGIN, 20, text_w, 10, "", flags=GFlag.BOLD))
        tab.view = win.add(TextView(MARGIN, 32, text_w, 110, from_top=True,  # (it stays at
                                    on_select=lambda g, i, d: self.click_text(tab, i)))  # the
                                    # top while a page arrives; a click on a link: from 2.6)
        if tab.wide:                                 # Hide Links: no list, the text wider
            tab.links_l = tab.links = None
        else:
            tab.links_l = win.add(Label(TEXT_W + 16, 20, WIN_W - TEXT_W - 16, 10, "Links:"))
            tab.links = win.add(ListBox(TEXT_W + 16, 32, WIN_W - TEXT_W - 16, 110,
                                        on_select=lambda g, i, d: self.follow(tab, i)))
        tab.prev_b = win.add(Button(MARGIN, 146, 104, 16, "Prev Page",
                                    on_click=lambda b: self.turn(tab, -1)))
        tab.next_b = win.add(Button(120, 146, 104, 16, "Next Page",
                                    on_click=lambda b: self.turn(tab, 1)))
        tab.page_l = win.add(Label(232, 150, 200, 10, ""))
        win.add(Button(WIN_W - 104, 146, 104, 16, "Show Links" if tab.wide else "Hide Links",
                       on_click=lambda b: self.toggle_links(tab)))
        tab.win = win
        win.show(tab.session)
        self.show(tab)

    def columns(self, tab):
        return tab.view.columns()

    def toggle_links(self, tab):
        """Hide Links / Show Links: the window again, the text re-wrapped to its new width."""
        tab.wide = not tab.wide
        self._window(tab)

    def fit(self, tab):
        """The page's lines wrapped to the view's width (after Hide / Show Links, or Back to a
        page wrapped before it changed), at about the same place in it."""
        cols = self.columns(tab)
        if tab.page is None or tab.cols == cols:
            tab.cols = cols
            return
        before = max(1, len(tab.lines))
        tab.lines = (webtext.wrap_links(tab.page.paragraphs, cols)
                     or ["(This page is empty.)"])
        tab.at = tab.at * len(tab.lines) // before // PAGE_LINES * PAGE_LINES
        tab.cols = cols

    def show(self, tab, status=None):
        """Put the page (or the start page) in the window, at tab.at."""
        self.fit(tab)
        page = tab.page
        if status is not None:
            tab.title.set_text(status[:TEXT_W // 8])
        else:
            tab.title.set_text((page.title if page else "Web Browser")[:TEXT_W // 8])
        part = tab.lines[tab.at:tab.at + PAGE_LINES]
        if (tab.session.build or 0) < BOLD_BUILD:            # (older clients: headings in
            part = [webtext.old_client(line) for line in part]   # capitals, not bold)
        if (tab.session.build or 0) < LINKS_BUILD:           # (older clients: no blue links)
            part = [webtext.plain(line) for line in part]
        if page and page.note and tab.at + PAGE_LINES >= len(tab.lines):
            part = part + ["", page.note]
        tab.view.set_lines(part, top=True)
        links = page.links if page else []
        forms = page.forms if page else []
        if tab.links is not None:                    # (Hide Links: none)
            tab.links.set_rows(["%d %s" % (i + 1, text) for i, (text, _) in enumerate(links)] +
                               ["Form %d: %s" % (i + 1, f.summary())
                                for i, f in enumerate(forms)])
            tab.links_l.set_text(("Links (%d)%s:" % (len(links), ", forms" if forms else ""))
                                 if links or forms else "Links:")
        pages = max(1, (len(tab.lines) + PAGE_LINES - 1) // PAGE_LINES)
        here = tab.at // PAGE_LINES + 1
        tab.page_l.set_text("Page %d of %d" % (here, pages) if pages > 1 else "")
        tab.prev_b.enable(tab.at > 0)
        tab.next_b.enable(tab.at + PAGE_LINES < len(tab.lines))
        tab.back_b.enable(bool(tab.history))

    # ---- moving about ----

    def go(self, tab, target=None, body=None, body_type=None):
        """Load what's in the address box (or `target`, a URL; body: a form's POST)."""
        text = (target if target is not None else tab.address.value).strip()
        if target is None and tab.full_url and text == tab.full_url[:63]:
            text = tab.full_url                      # (the box only holds 63 characters)
        try:
            url = webtext.to_url(text)
        except webtext.WebError as e:
            return self.show(tab, str(e))
        if target is not None:
            self.set_address(tab, url)
        tab.generation += 1
        if tab.loading is not None:
            tab.loading.cancel()
        tab.title.set_text(("Loading %s..." % url)[:TEXT_W // 8])
        if body is None and not getattr(tab, "form_load", False):
            tab.session.log("web: %s" % url)
        tab.form_load = False
        tab.session.pointer(True)                    # (the hourglass while it loads: 2.6)
        tab.loading = asyncio.ensure_future(self._load(tab, url, tab.generation, body, body_type))
        return None

    async def _load(self, tab, url, generation, body=None, body_type=None):
        try:
            await self._fetch_and_show(tab, url, generation, body, body_type)
        finally:                                     # the arrow again, unless a newer load
            if generation == tab.generation:         # took over (it has the hourglass now)
                tab.session.pointer(False)

    async def _fetch_and_show(self, tab, url, generation, body, body_type):
        try:
            page = await asyncio.to_thread(self.fetch, url, jar=tab.jar, body=body,
                                           body_type=body_type)
        except asyncio.CancelledError:
            return
        except webtext.WebError as e:
            if generation == tab.generation and tab.win is not None:
                tab.loading = None
                tab.session.warn("web: %s: %s" % (url, e))
                self.show(tab, str(e))
            return
        except Exception as e:                       # (a bug in the converter, say)
            if generation == tab.generation and tab.win is not None:
                tab.loading = None
                tab.session.error("web: %s: %r" % (url, e))
                self.show(tab, "That page couldn't be shown.")
            return
        if generation != tab.generation or tab.win is None or tab.session.closed:
            return
        tab.loading = None
        tab.history.append((tab.page, tab.lines, tab.at))
        del tab.history[:-HISTORY]
        tab.page = page
        tab.lines = (webtext.wrap_links(page.paragraphs, self.columns(tab))
                     or ["(This page is empty.)"])
        tab.cols = self.columns(tab)
        tab.at = 0
        self.set_address(tab, page.url)
        self.show(tab)

    @staticmethod
    def set_address(tab, url):
        """The address box shows at most 63 characters: remember the whole URL, so Go on an
        unchanged box opens that, not the cut one."""
        tab.full_url = url
        tab.address.set_text(url[:63])

    def click_text(self, tab, value):
        """A click on a link in the page's text (clients from 2.6: lib/gui view_click.asm):
        value = the screen line (from the top of this page part) * 128 + the character cell."""
        if tab.page is None:
            return None
        hit = webtext.link_at(tab.lines[tab.at:], value >> 7, value & 127)
        if hit is None:
            return None
        kind, n = hit
        if kind == "form":                           # a form's button: Fill In
            return self.follow(tab, len(tab.page.links) + n - 1)
        if kind == "picture":                        # a picture's button: shown (2.6)
            return self.show_picture(tab, n)
        return self.follow(tab, n - 1)

    def show_picture(self, tab, n):
        """Picture n of the page: got, converted and shown over the whole screen
        (webpicture.py); any key or click comes back here."""
        images = tab.page.images if tab.page else []
        if not 1 <= n <= len(images):
            return None
        alt, url = images[n - 1]
        from .webpicture import WebPicture
        return WebPicture(self, tab, alt, url).start()

    def follow(self, tab, index):
        if tab.page is None or index is None:
            return None
        links, forms = tab.page.links, tab.page.forms
        if 0 <= index < len(links):
            return self.go(tab, links[index][1])
        if 0 <= index - len(links) < len(forms):
            return self.fill_in(tab, index - len(links))
        return None

    # ---- forms ----

    def fill_in(self, tab, n):
        """The Fill In window for form n of the page: a row for each field the user can
        change (as many as fit), the form's own buttons, Cancel."""
        page = tab.page
        form = page.forms[n]
        self._close_form(tab)
        rows, y, left = [], 2, 0
        for i, f in enumerate(form.fields):
            if f.kind in ("hidden", "submit"):
                continue
            h = FORM_AREA_H if f.kind == "textarea" else 12
            if y + h > FORM_ROWS_H:
                left += 1
                continue
            rows.append((i, f, y))
            y += h + 2
        h = y + 34
        win = Window.centred(("Form %d: %s" % (n + 1, form.summary()))[:FORM_W // 8 - 6],
                             FORM_W, h, flags=WFlag.CLOSE | WFlag.MOVABLE | WFlag.MODAL,
                             on_close=lambda w: setattr(tab, "form_win", None))
        win.by_field = {}
        for i, f, fy in rows:
            if f.kind != "checkbox":
                win.add(Label(8, fy + 2, FORM_LABEL_W, 10, f.label[:FORM_LABEL_W // 8]))
            if f.kind in ("text", "password"):
                cls = Password if f.kind == "password" else TextBox
                g = win.add(cls(FORM_BOX_X, fy, FORM_BOX_W, 12, f.value[:TextBox.MAX_CHARS]))
            elif f.kind == "textarea":
                area = TextArea(FORM_BOX_X, fy, FORM_BOX_W, FORM_AREA_H)
                area.lines = (webtext.wrap(f.value.splitlines(), area.columns())
                              [:TextArea.CLIENT_LINES] if f.value else [])
                g = win.add(area)
            elif f.kind in ("select", "radio"):
                opts = f.options[:DropDown.MAX_ROWS]
                chosen = next((k for k, (_, v) in enumerate(opts) if v == f.value), None)
                if chosen is None and f.kind == "select" and opts:
                    chosen = 0
                g = win.add(DropDown(FORM_BOX_X, fy, FORM_BOX_W,
                                     [(t or v)[:31] for t, v in opts], chosen))
            else:                                    # a check box: its label beside it
                g = win.add(CheckBox(FORM_BOX_X, fy, FORM_BOX_W, 12,
                                     f.label[:FORM_BOX_W // 8 - 3], checked=f.checked))
            win.by_field[i] = g
        note = ("%d more field%s sent as the page has them." % (left, "" if left == 1 else "s")
                if left else "")
        if form.files:
            note = (note + " " if note else "") + "File uploads are left out."
        win.status = win.add(Label(8, y + 2, FORM_W - 16, 10, note[:FORM_W // 8 - 2]))
        win.warned = False
        buttons = [(i, f) for i, f in enumerate(form.fields) if f.kind == "submit"][:FORM_BUTTONS]
        specs = [((f.label or "Submit")[:14], i) for i, f in buttons] or [("Submit", None)]
        by = h - 18
        x = FORM_W - 8 - 72
        made = []
        for k in range(len(specs) - 1, -1, -1):          # right to left, Cancel at the end
            text, i = specs[k]
            w = max(72, 8 * len(text) + 16)
            x -= w + 8
            made.append(Button(x + 8, by, w, 16, text, GFlag.DEFAULT if k == 0 else GFlag.NONE,
                               on_click=lambda b, i=i: self.submit(tab, page, n, b.window, i)))
        for b in reversed(made):
            win.add(b)
        win.add(Button(FORM_W - 8 - 72, by, 72, 16, "Cancel", on_click=lambda b: b.window.close()))
        tab.form_win = win
        win.show(tab.session)
        return None

    @staticmethod
    def _close_form(tab):
        win, tab.form_win = tab.form_win, None
        if win is not None and win.shown:
            win.on_close = None
            win.close()

    def submit(self, tab, page, n, win, pressed):
        """A Fill In button: the form sent with what's in the window; the answer shown."""
        if tab.page is not page or tab.win is None:
            return win.close()
        form = page.forms[n]
        values = {}
        for i, g in win.by_field.items():
            kind = form.fields[i].kind
            if kind == "textarea":
                values[i] = "\r\n".join(g.lines)
            elif kind in ("select", "radio"):
                values[i] = g.selected
            elif kind == "checkbox":
                values[i] = g.checked
            else:
                values[i] = g.value
        secret = any(f.kind == "password" for f in form.fields)
        if secret and form.action.lower().startswith("http://") and not win.warned:
            win.warned = True
            return win.status.set_text("Not encrypted (http): others could read your password."
                                       " Again to send.")
        url, body, body_type = form.request(values, pressed)
        self._close_form(tab)
        # the log gets where it went, never what was typed (a GET's query is the typing)
        tab.session.log("web: form %s %s" % ("POST" if body is not None else "GET",
                                              url.split("?")[0]))
        tab.form_load = True
        return self.go(tab, url, body=body, body_type=body_type)

    def back(self, tab):
        if not tab.history:
            return None
        tab.generation += 1                          # (a load in progress is dropped)
        if tab.loading is not None:
            tab.loading.cancel()
            tab.loading = None
            tab.session.pointer(False)
        tab.page, tab.lines, tab.at = tab.history.pop()
        tab.cols = None                              # (wrapped when? show() re-wraps if need be)
        self.set_address(tab, tab.page.url if tab.page else "")
        self.show(tab)
        return None

    def turn(self, tab, step):
        at = tab.at + step * PAGE_LINES
        if 0 <= at < len(tab.lines):
            tab.at = at
            self.show(tab)

    # ---- leaving ----

    def _closed(self, tab):
        tab.generation += 1
        tab.win = None
        self._close_form(tab)
        if tab.loading is not None:
            tab.loading.cancel()
            tab.loading = None
            if not tab.session.closed:
                tab.session.pointer(False)
        self.tabs.pop(tab.session, None)

    def disconnected(self, session):
        tab = self.tabs.get(session)
        if tab is not None:
            self._closed(tab)

    def permissions_changed(self, session):
        tab = self.tabs.get(session)
        if tab is not None and not (session.can(permissions.INTERNET_USE)
                                    and session.can(WEB)):
            win = tab.win
            self._closed(tab)
            if win is not None:
                win.on_close = None
                win.close()
