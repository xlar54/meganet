"""Areas > Internet and its Web Browser (internet/), with the page fetching stubbed out; and
the HTML to text conversion and the address checks (internet/webtext.py), offline."""

import socket
import unittest

from meganet.internet import WIN_INTERNET, webtext
from meganet.internet import web
from meganet.internet.web import WIN_WEB, PAGE_LINES
from meganet.protocol import Kind
from tests.test_server import ServerTest

PAGE = """<html><head><title>A  Test
Page</title><style>p {color: red}</style><script>alert("no")</script></head>
<body><h1>Hello</h1><p>Some <b>bold</b> text with a <a href="/next">link to next</a>
and &ldquo;quotes&rdquo; &amp; caf&eacute;.</p>
<ul><li>one</li><li>two <a href="https://other.example/x">other</a></li></ul>
<a href="javascript:void(0)">nothing</a><a href="#top">top</a>
<pre>  keep
    this</pre><img src="x.png" alt="a cat"></body></html>"""


def gid_of(win, kind):
    return next(gid for gid, g in win.gadgets.items() if g["kind"] == kind)


class WebTextTest(unittest.TestCase):
    def test_html_to_text(self):
        page = webtext.html_to_page(PAGE, "https://site.example/a/b.html")
        self.assertEqual(page.title, "A Test Page")
        self.assertEqual(page.paragraphs, [
            "\x05Hello\x06", "",                        # (an h1: bold)
            'Some bold text with a \x03link to next\x04[1] and "quotes" & cafe.', "",
            "* one", "* two \x03other\x04[2]", "",
            "nothingtop",                        # (no numbers: not links to follow)
            "",
            "  keep", "    this", "",
            webtext.picture_button(1, "a cat")])        # (a picture: a button, from 2.6)
        self.assertEqual(page.links, [("link to next", "https://site.example/next"),
                                      ("other", "https://other.example/x")])
        self.assertEqual(page.images, [("a cat", "https://site.example/a/x.png")])

    def test_wrap(self):
        lines = webtext.wrap(["* a list item that goes on and on", "", "short"], 16)
        self.assertEqual(lines, ["* a list item", "  that goes on", "  and on", "", "short"])

    def test_to_url(self):
        self.assertEqual(webtext.to_url("example.com"), "https://example.com")
        self.assertEqual(webtext.to_url("http://x.org/a"), "http://x.org/a")
        self.assertEqual(webtext.to_url("mega65 games"),
                         webtext.SEARCH_URL % "mega65+games")
        self.assertEqual(webtext.to_url("wikipedia"), webtext.SEARCH_URL % "wikipedia")

    def test_private_addresses_refused(self):
        def resolve(addr):
            return lambda host, port, type=0: [(socket.AF_INET, type, 6, "", (addr, port))]
        for addr in ("127.0.0.1", "10.1.2.3", "192.168.0.1", "172.16.5.5", "169.254.1.1",
                     "0.0.0.0", "::1", "fe80::1", "fc00::5"):
            with self.assertRaises(webtext.WebError, msg=addr):
                webtext.check_url("http://router.example/", resolve(addr))
        webtext.check_url("https://example.com/", resolve("93.184.216.34"))
        with self.assertRaises(webtext.WebError):
            webtext.check_url("file:///etc/passwd")
        with self.assertRaises(webtext.WebError):
            webtext.check_url("ftp://example.com/")

    def test_search_links_unwrapped(self):
        self.assertEqual(webtext.unwrap_search_link(
            "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fmega65.org%2F&rut=x"),
            "https://mega65.org/")


class BrowserTest(ServerTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.browser = next(s for s in self.server.screens.internet.services
                            if s.name == "Web Browser")
        self.fetched = []

        def fake_fetch(url, **kw):
            self.fetched.append(url)
            if "private" in url:
                raise webtext.WebError("private.example is on a private network: it can't "
                                       "be opened.")
            if "long" in url:
                return webtext.Page(url, "Long", ["line %d" % i for i in range(300)], [])
            return webtext.html_to_page(PAGE, url)
        self.browser.fetch = fake_fetch

    async def browser_window(self, c):
        c.pick("Internet")
        w = await c.wait_window("Internet")
        lb = gid_of(w, Kind.LISTBOX)
        await c.wait_for(lambda: w.gadgets[lb]["rows"], "the services")
        self.assertTrue(w.gadgets[lb]["rows"][0].startswith("Web Browser"))
        c.select(WIN_INTERNET, lb, 0, double=True)
        return await c.wait_window("Web Browser")

    def labels(self, w):
        return [g["text"] for g in w.gadgets.values() if g["kind"] == Kind.LABEL]

    def text(self, w):
        return w.gadgets[gid_of(w, Kind.TEXTVIEW)]["lines"]

    def links(self, w):
        return w.gadgets[gid_of(w, Kind.LISTBOX)]["rows"]

    async def go(self, c, w, address):
        c.value(w.id, gid_of(w, Kind.TEXTBOX), address)
        c.click_text(w.id, "Go")

    async def test_browse(self):
        a = await self.signed_on("alice")                  # (Sysop: everything)
        self.assertIn("Internet", a.menu_items("Areas"))
        w = await self.browser_window(a)
        self.assertTrue(any("Type an address" in line for line in self.text(w)))
        await self.go(a, w, "site.example/a/b.html")
        await a.wait_for(lambda: self.labels(w)[1] == "A Test Page", "the page")
        self.assertEqual(self.fetched, ["https://site.example/a/b.html"])
        self.assertIn("\x05Hello\x06", self.text(w))                # (the h1: bold)
        from meganet.protocol import GFlag
        self.assertTrue(w.gadgets[gid_of(w, Kind.TEXTVIEW)]["flags"] & GFlag.TOP,
                        "the page view stays at the top while a page arrives")
        await a.wait_for(lambda: a.pointers == [True, False], "the hourglass while it loaded")
        self.assertFalse(a.busy_pointer)
        self.assertEqual(self.links(w), ["1 link to next", "2 other"])
        self.assertEqual(self.labels(w)[2], "Links (2):")
        # a link: opened; Back: the page before, without fetching it again
        a.select(WIN_WEB, gid_of(w, Kind.LISTBOX), 1)
        await a.wait_for(lambda: len(self.fetched) == 2, "the link")
        self.assertEqual(self.fetched[1], "https://other.example/x")
        await a.wait_for(lambda: w.gadgets[gid_of(w, Kind.TEXTBOX)]["text"]
                         == "https://other.example/x", "its address")
        a.click_text(w.id, "Back")
        await a.wait_for(lambda: w.gadgets[gid_of(w, Kind.TEXTBOX)]["text"]
                         == "https://site.example/a/b.html", "back")
        self.assertEqual(len(self.fetched), 2)
        # a click on a link in the page's text (2.6): its line * 128 + its character cell
        view = gid_of(w, Kind.TEXTVIEW)
        row = next(i for i, x in enumerate(self.text(w)) if "other" in x and "\x03" in x)
        cell = webtext.plain(self.text(w)[row]).index("other")
        a.select(WIN_WEB, view, row * 128 + cell + 1)
        await a.wait_for(lambda: len(self.fetched) == 3, "the link in the text")
        self.assertEqual(self.fetched[2], "https://other.example/x")
        a.select(WIN_WEB, view, 0)                          # not on a link: nothing happens
        a.click_text(w.id, "Back")
        await a.wait_for(lambda: w.gadgets[gid_of(w, Kind.TEXTBOX)]["text"]
                         == "https://site.example/a/b.html", "back again")
        del self.fetched[2]
        # Hide Links: no list, the text wider (63 characters); Show Links: back again
        def has_button(text):
            win = a.windows.get(WIN_WEB)
            return win is not None and win.done and any(g["text"] == text
                                                        for g in win.gadgets.values())
        a.click_text(w.id, "Hide Links")
        await a.wait_for(lambda: has_button("Show Links"), "hidden")
        w = a.windows[WIN_WEB]
        self.assertFalse(any(g["kind"] == Kind.LISTBOX for g in w.gadgets.values()))
        self.assertEqual(w.gadgets[gid_of(w, Kind.TEXTVIEW)]["box"][2], web.TEXT_W_FULL)
        await a.wait_for(lambda: "\x05Hello\x06" in self.text(w), "the page again")
        a.click_text(w.id, "Show Links")
        await a.wait_for(lambda: has_button("Hide Links"), "shown")
        w = a.windows[WIN_WEB]
        await a.wait_for(lambda: self.links(w) == ["1 link to next", "2 other"], "the list")
        # a long page wrapped again by Hide Links: still its first page, page n of m shown
        await self.go(a, w, "long.example")
        await a.wait_for(lambda: self.labels(w)[-1] == "Page 1 of 3", "long")
        a.click_text(w.id, "Hide Links")
        await a.wait_for(lambda: has_button("Show Links"), "hidden (long)")
        w = a.windows[WIN_WEB]
        await a.wait_for(lambda: self.text(w) and self.text(w)[0] == "line 0", "its top")
        self.assertEqual(self.labels(w)[-1], "Page 1 of 3")
        self.assertFalse(a.enabled(w.id, "Prev Page"))
        a.click_text(w.id, "Show Links")
        await a.wait_for(lambda: has_button("Hide Links"), "shown (long)")
        w = a.windows[WIN_WEB]
        self.fetched.pop()
        # words: a search
        await self.go(a, w, "mega65 games")
        await a.wait_for(lambda: len(self.fetched) == 3, "the search")
        self.assertEqual(self.fetched[2], webtext.SEARCH_URL % "mega65+games")
        # a long page: in pages of PAGE_LINES
        await self.go(a, w, "long.example")
        await a.wait_for(lambda: self.labels(w)[-1] == "Page 1 of 3", "pages")
        self.assertEqual(len(self.text(w)), PAGE_LINES)
        self.assertFalse(a.enabled(w.id, "Prev Page"))
        a.click_text(w.id, "Next Page")
        await a.wait_for(lambda: self.labels(w)[-1] == "Page 2 of 3", "page 2")
        self.assertEqual(self.text(w)[0], "line %d" % PAGE_LINES)
        # refused: the message instead of the title; the page stays
        await self.go(a, w, "private.example")
        await a.wait_for(lambda: "private network" in self.labels(w)[1], "refused")
        self.assertEqual(self.text(w)[0], "line %d" % PAGE_LINES)
        rows = self.server.db.log_entries(text="web: https://long.example")[0]
        self.assertTrue(rows, "the URL is in the Server Log")
        self.assertEqual(rows[0]["area"], "internet")

    async def test_picture_button(self):
        """An <img>: a green [ Picture n: alt ] button (tiny ones none); a click gets it,
        converts it and shows it (S.PICTURE); a click on it ends it, the browser still there."""
        import io
        from unittest import mock
        from PIL import Image
        from meganet.protocol import Caps, PIC_CLICK, BUTTON2_ON
        a = await self.signed_on("alice", caps=Caps.PICTURE | Caps.SPRITES)
        im = Image.new("RGB", (200, 100), (220, 0, 0))
        im.paste((0, 0, 220), (100, 0, 200, 100))
        png = io.BytesIO()
        im.save(png, "PNG")
        page = ('<p>Look: <a href="/big.png"><img src="/two.png" alt="two colours" '
                'width="200"></a> <img src="/icon.png" width="16"> and '
                '<img src="/page.html" alt="not one"></p>')      # (the first in a link, as
                                                                   # most pictures are)
        self.browser.fetch = lambda url, **kw: webtext.html_to_page(page, url)

        def fake_raw(url, **kw):
            if url.endswith(".png"):
                return webtext.Fetched(url, "image/png", None, png.getvalue(), None)
            return webtext.Fetched(url, "text/html", None, b"<p>no</p>", None)
        w = await self.browser_window(a)
        await self.go(a, w, "pics.example/")
        await a.wait_for(lambda: any("Picture" in x for x in self.text(w)), "the page")
        lines = self.text(w)
        joined = "".join(lines)
        self.assertIn(BUTTON2_ON, joined)                         # (green: not the forms' blue)
        self.assertIn("[ Picture 1: two colours ]", webtext.plain(joined))
        self.assertNotIn("Picture 3", joined)                     # (two buttons: no icon)
        row = next(i for i, x in enumerate(lines) if "Picture 1" in webtext.plain(x))
        cell = webtext.plain(lines[row]).index("[ Picture 1")
        view = gid_of(w, Kind.TEXTVIEW)
        with mock.patch.object(webtext, "fetch_raw", fake_raw):
            a.select(WIN_WEB, view, row * 128 + cell + 3)
            await a.wait_for(lambda: a.picture is not None, "the picture shows")
            pal = a.picture["palette"]
            self.assertTrue(any(r > 150 and b < 60 for r, g, b in pal), pal)   # (red)
            self.assertTrue(any(b > 150 and r < 60 for r, g, b in pal), pal)   # (blue)
            await a.wait_for(lambda: len(a.sprites) == 2, "the S to save hint")
            a.pic_key(PIC_CLICK)
            await a.wait_for(lambda: a.picture is None, "back to the browser")
            self.assertIn(WIN_WEB, a.windows)
            await a.wait_for(lambda: not a.sprites, "the hint gone too")
            # S on it: saved in alice's private gallery (made now), as an IFF file
            from meganet.gallery.iff import read_iff
            for _ in range(2):                                  # (twice: one gallery)
                a.select(WIN_WEB, view, row * 128 + cell + 3)
                await a.wait_for(lambda: a.picture is not None, "shown again")
                a.pic_key("S")
                await a.wait_for(lambda: a.picture is None, "saved and back")
                await a.wait_for(lambda: "Saved" in self.labels(a.windows[WIN_WEB])[1], "said")
            d = self.server.db
            self.assertEqual(d.galleries(), [])                 # (no shared one made)
            mine = d.private_gallery(d.user("alice")["id"], create=False)
            self.assertIsNotNone(mine)
            pics = d.gallery_pictures(mine["id"])
            self.assertEqual([p["title"] for p in pics], ["two colours", "two colours"])
            data = open(self.server.screens.gallery.full_path(pics[0]["path"]), "rb").read()
            img = read_iff(data)                                # (the gallery reads it back)
            self.assertEqual((img.w, img.h), (200, 100))
            self.assertIn("pics.example/two.png", pics[0]["description"])
            # one that isn't a picture: said in the title, nothing shown
            row = next(i for i, x in enumerate(lines) if "Picture 2" in webtext.plain(x))
            cell = webtext.plain(lines[row]).index("[ Picture 2")
            n = len(a.pictures)
            a.select(WIN_WEB, view, row * 128 + cell + 3)
            await a.wait_for(lambda: "isn't a picture" in self.labels(a.windows[WIN_WEB])[1],
                             "refused")
            self.assertEqual(len(a.pictures), n)

    async def test_hourglass_and_older_clients(self):
        """S.POINTER only for 2.6 clients; a load replaced by another keeps the hourglass
        until the last one is in; Back drops a load and the hourglass with it."""
        import threading
        old = await self.signed_on("alice", build=7)            # (it would assert on POINTER)
        w = await self.browser_window(old)
        await self.go(old, w, "site.example/a/b.html")
        await old.wait_for(lambda: self.labels(w)[1] == "A Test Page", "loaded")
        self.assertEqual(old.pointers, [])
        old.click_text(w.id, "Hide Links")                      # (its lines: 63 at most)
        await old.wait_for(lambda: any(g["text"] == "Show Links"
                                       for g in old.windows[WIN_WEB].gadgets.values()), "wide")
        w = old.windows[WIN_WEB]
        self.assertEqual(w.gadgets[gid_of(w, Kind.TEXTVIEW)]["box"][2], web.TEXT_W_WIDE)
        b = await self.signed_on("bob", build=100)
        self.server.db.set_user_role(self.server.db.user("bob")["id"],
                                     self.server.db.role_by_name("Sysop")["id"])
        self.server.permissions_changed(user_id=self.server.db.user("bob")["id"])
        await b.wait_for(lambda: "Internet" in b.menu_items("Areas"), "bob may")
        gate = threading.Event()
        plain_fetch = self.browser.fetch

        def slow(url, **kw):
            if "slow" in url:
                gate.wait(5)
            return plain_fetch(url, **kw)
        self.browser.fetch = slow
        w = await self.browser_window(b)
        await self.go(b, w, "slow.example")
        await b.wait_for(lambda: b.busy_pointer, "hourglass")
        await self.go(b, w, "site.example/a/b.html")              # (replaces it)
        await b.wait_for(lambda: self.labels(w)[1] == "A Test Page", "the second")
        self.assertFalse(b.busy_pointer)
        self.assertEqual(b.pointers, [True, True, False])
        await self.go(b, w, "slow.example")
        await b.wait_for(lambda: b.busy_pointer, "hourglass again")
        b.click_text(w.id, "Back")
        await b.wait_for(lambda: not b.busy_pointer, "Back: the arrow")
        gate.set()

    async def test_new_users_cant(self):
        await self.signed_on("alice")
        b = await self.signed_on("bob")                    # a New User
        self.assertNotIn("Internet", b.menu_items("Areas"))
        self.server.screens.internet.open(self.server.find_user("bob"))
        await b.wait_for(lambda: b.alerts, "refused")
        self.assertNotIn(WIN_INTERNET, b.windows)


class LinkMarksTest(unittest.TestCase):
    """Links' text marked for the client's blue (LINK_ON / LINK_OFF), wrapped with care."""

    def test_wrap_links_reopens(self):
        on, off = "\x03", "\x04"
        lines = webtext.wrap_links(["see " + on + "a long link text that wraps" + off + "[1] end"], 16)
        self.assertTrue(all(len(x) <= 16 for x in lines), lines)    # (client won't re-wrap)
        self.assertTrue(lines[1].startswith(on), lines)               # (still blue)
        self.assertEqual(webtext.plain(" ".join(lines)).split(),
                         "see a long link text that wraps[1] end".split())

    def test_bold_headings_wrap(self):
        """A heading is bold; one that wraps starts each line bold again; older clients get
        it in capitals (upper_bold); plain() takes every mark out."""
        b_on, b_off = "\x05", "\x06"
        page = webtext.html_to_page("<h2>A rather long heading that wraps</h2><h3>Small</h3>"
                                    "<p>text</p>", "https://x.example/")
        self.assertEqual(page.paragraphs[0], b_on + "A rather long heading that wraps" + b_off)
        self.assertIn("Small", page.paragraphs)                       # (h3: plain)
        lines = webtext.wrap_links(page.paragraphs, 16)
        self.assertTrue(all(len(x) <= 16 for x in lines), lines)
        heading = [x for x in lines if b_on in x]
        self.assertGreater(len(heading), 1, lines)
        self.assertTrue(all(x.startswith(b_on) for x in heading), heading)
        self.assertEqual(webtext.upper_bold(heading[0]), webtext.plain(heading[0]).upper())
        self.assertEqual(webtext.upper_bold("a " + b_on + "b" + b_off + " c"), "a B c")
        self.assertEqual(webtext.plain(b_on + "x\x03y\x04" + b_off), "xy")

    def test_centred_text(self):
        """<center>, align="center" and text-align: center: the lines padded to the middle
        (the marks don't count); what's after them isn't."""
        page = webtext.html_to_page(
            "<center>Hi there</center><p>left</p><div align=center><p>in a div</p></div>"
            "<p style='text-align: center'>styled <a href='/x'>go</a></p><p>after</p>",
            "https://x.example/")
        lines = [x for x in webtext.wrap_links(page.paragraphs, 20) if x]
        self.assertEqual(lines[0], " " * 6 + "Hi there")              # (20 - 8) / 2
        self.assertEqual(lines[1], "left")
        self.assertEqual(lines[2], " " * 6 + "in a div")
        self.assertEqual(webtext.plain(lines[3]).strip(), "styled go[1]")
        self.assertTrue(lines[3].startswith("    "), lines[3])
        self.assertEqual(lines[4], "after")
        self.assertTrue(all(len(x) <= 20 for x in lines), lines)
        self.assertNotIn(webtext.CENTER, "".join(lines))

    def test_form_button(self):
        """A form's place in the text: a bold, blue button, clickable like a link."""
        page = webtext.html_to_page(
            '<p>Search: <form action="/s"><input name="q"></form></p>', "https://x.example/")
        lines = webtext.wrap_links(page.paragraphs, 40)
        row = next(i for i, x in enumerate(lines) if "Form 1" in x)
        self.assertIn(webtext.form_button(1).replace(webtext.NBSP, " "), lines[row])
        cell = webtext.plain(lines[row]).index("Form")
        self.assertEqual(webtext.link_at(lines, row, cell), ("form", 1))
        # not split by wrapping (its spaces don't break), even where the words around it
        # wrap; older clients get no button marks
        narrow = webtext.wrap_links(["A long line of words, then " + webtext.form_button(1) +
                                     " after it"], 20)
        self.assertTrue(any("[ Form 1 ]" in webtext.plain(x) for x in narrow), narrow)
        self.assertTrue(all(len(x) <= 20 for x in narrow), narrow)
        self.assertNotIn("\x07", webtext.old_client(lines[row]))
        self.assertIn("\x03", webtext.old_client(lines[row]))         # (still a link)

    def test_linkify_and_link_text_at(self):
        """Typed web addresses become links (punctuation after one left out); a click on
        one, on either of the lines it wraps over, gives the whole address."""
        on, off = "\x03", "\x04"
        self.assertEqual(webtext.linkify("see www.mega65.org, or https://x.example/a?b=1!"),
                         "see " + on + "www.mega65.org" + off + ", or " + on +
                         "https://x.example/a?b=1" + off + "!")
        self.assertEqual(webtext.linkify("no links here"), "no links here")
        self.assertEqual(webtext.linkify("try en.wikipedia.org/wiki/C65 or mega65.org."),
                         "try " + on + "en.wikipedia.org/wiki/C65" + off + " or " + on +
                         "mega65.org" + off + ".")
        self.assertEqual(webtext.linkify("see file.txt, e.g. this"), "see file.txt, e.g. this")
        url = "https://example.com/a/rather/long/path/to/something"
        lines = webtext.wrap_links([webtext.linkify("look at " + url + " now")], 30)
        rows = [i for i, x in enumerate(lines) if on in x]
        self.assertGreater(len(rows), 1, lines)                    # (it wraps)
        for r in rows:
            cell = len(webtext.plain(lines[r])) - 1 if r != rows[-1] else 0
            if r == rows[0]:
                cell = webtext.plain(lines[r]).index("https")
            self.assertEqual(webtext.link_text_at(lines, r, cell), url, (r, lines))
        self.assertIsNone(webtext.link_text_at(lines, rows[0], 0))   # "look": not a link

    def test_link_at(self):
        """A click's line and character cell -> the link's number (the marks take no room)."""
        on, off = "\x03", "\x04"
        lines = webtext.wrap_links(["see " + on + "a long link text that wraps" + off +
                                    "[1] end, " + on + "two" + off + "[2]"], 16)
        # line 0: "see \x03a long..." -> cells: s e e _ a ...: cell 4 is the link's "a"
        self.assertTrue(webtext.plain(lines[0]).startswith("see a long"), lines)
        self.assertIsNone(webtext.link_at(lines, 0, 0))            # "s": not a link
        self.assertIsNone(webtext.link_at(lines, 0, 3))            # the space before it
        self.assertEqual(webtext.link_at(lines, 0, 4), ("link", 1))
        self.assertEqual(webtext.link_at(lines, 1, 0), ("link", 1))          # its next line: still 1
        last = len(lines) - 1
        cell = webtext.plain(lines[last]).index("two")
        self.assertEqual(webtext.link_at(lines, last, cell + 2), ("link", 2))
        self.assertIsNone(webtext.link_at(lines, last, cell + 3))  # its "[2]": not the link
        self.assertIsNone(webtext.link_at(lines, 99, 0))            # (no such line)
        self.assertIsNone(webtext.link_at([on + "x" + off], 0, 0))  # (no number: nothing)
