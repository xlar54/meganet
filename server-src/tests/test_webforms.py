"""Web Browser forms: webtext reading them, and Fill In sending them (never logging the typing)."""
import unittest
import urllib.parse

from meganet.internet import WIN_INTERNET, webtext
from meganet.internet.web import WIN_WEB
from meganet.protocol import Kind
from tests.test_server import ServerTest

FORMS = """<html><head><title>Forms</title></head><body>
<div role="search"><form action="/search"><input name="q" placeholder="Search the site">
<button>Go</button></form></div>
<main><p>Sign in below.</p>
<form action="login.php" method="POST">
<label for="u">Username:</label> <input id="u" name="user" value="bob">
<label>Password <input type="password" name="pw"></label>
<input type="hidden" name="token" value="abc123">
<select name="size"><option value="s">Small<option value="m" selected>Medium</select>
<label><input type="checkbox" name="remember" checked> Remember me</label>
<input type="radio" name="colour" value="red" id="r"><label for="r">Red</label>
<input type="radio" name="colour" value="blue" id="b" checked><label for="b">Blue</label>
<textarea name="note">
Hello</textarea>
<input type="file" name="pic">
<input type="submit" name="go" value="Sign In"> <button type="submit" name="go" value="new">Create</button>
</form>
<form action="javascript:void(0)"><input name="x"></form>
</main></body></html>"""


def gid_of(win, kind, nth=0):
    return [g for g, x in sorted(win.gadgets.items()) if x["kind"] == kind][nth]


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.page = webtext.html_to_page(FORMS, "https://site.example/a/page.html")

    def test_forms_found(self):
        search, login = self.page.forms                     # (the javascript one: left out)
        self.assertEqual((search.action, search.method), ("https://site.example/search", "get"))
        self.assertEqual(search.summary(), "Search the site")
        self.assertEqual([f.label for f in search.buttons()], ["Go"])
        self.assertEqual((login.action, login.method), ("https://site.example/a/login.php",
                                                         "post"))
        kinds = [(f.kind, f.name, f.label) for f in login.fields]
        self.assertEqual(kinds, [
            ("text", "user", "Username"), ("password", "pw", "Password"),
            ("hidden", "token", "token"), ("select", "size", "size"),
            ("checkbox", "remember", "Remember me"), ("radio", "colour", "colour"),
            ("textarea", "note", "note"), ("submit", "go", "Sign In"), ("submit", "go", "Create")])
        radio = login.fields[5]
        self.assertEqual(radio.options, [("Red", "red"), ("Blue", "blue")])
        self.assertEqual(radio.value, "blue")
        self.assertEqual(login.fields[3].options, [("Small", "s"), ("Medium", "m")])
        self.assertEqual(login.fields[6].value, "Hello")
        self.assertTrue(login.files)
        # in the text: where the form is (the search one is in a hidden part: listed only)
        self.assertTrue(any(p.startswith(webtext.form_button(2)) for p in self.page.paragraphs))

    def test_requests(self):
        search, login = self.page.forms
        self.assertEqual(search.request({0: "mega 65"}),
                         ("https://site.example/search?q=mega+65", None, None))
        url, body, ctype = login.request({1: "s3cret", 4: False, 5: 0}, pressed=8)
        self.assertEqual(url, "https://site.example/a/login.php")
        self.assertEqual(ctype, "application/x-www-form-urlencoded")
        self.assertEqual(urllib.parse.parse_qsl(body.decode(), keep_blank_values=True), [
            ("user", "bob"), ("pw", "s3cret"), ("token", "abc123"), ("size", "m"),
            ("colour", "red"), ("note", "Hello"), ("go", "new")])
        login.enctype = "multipart/form-data"
        url, body, ctype = login.request({}, pressed=7)
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="token"\r\n\r\nabc123\r\n', body)
        self.assertIn(b'name="remember"\r\n\r\non\r\n', body)


class FillInTest(ServerTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.browser = next(s for s in self.server.screens.internet.services
                            if s.name == "Web Browser")
        self.requests = []

        def fake_fetch(url, jar=None, body=None, body_type=None, **kw):
            self.requests.append((url, body, body_type, jar))
            if body is not None or "?" in url:
                return webtext.Page(url, "Answer", ["Thanks."], [])
            html = FORMS.replace("login.php", "http://plain.example/login") if "plain" in url \
                else FORMS
            return webtext.html_to_page(html, url)
        self.browser.fetch = fake_fetch

    async def open_page(self, c, address="site.example/a/page.html"):
        c.pick("Internet")
        w = await c.wait_window("Internet")
        lb = gid_of(w, Kind.LISTBOX)
        await c.wait_for(lambda: w.gadgets[lb]["rows"], "the services")
        c.select(WIN_INTERNET, lb, 0, double=True)
        w = await c.wait_window("Web Browser")
        c.value(w.id, gid_of(w, Kind.TEXTBOX), address)
        c.click_text(w.id, "Go")
        await c.wait_for(lambda: any(r.startswith("Form 2:") for r in
                                     w.gadgets[gid_of(w, Kind.LISTBOX)]["rows"]), "the forms")
        return w

    async def test_fill_in_and_send(self):
        a = await self.signed_on("alice")
        w = await self.open_page(a)
        rows = w.gadgets[gid_of(w, Kind.LISTBOX)]["rows"]
        self.assertEqual(rows[-2:], ["Form 1: Search the site", "Form 2: Username"])
        # its button in the text (2.6), not the list: line * 128 + a character cell in it
        lines = w.gadgets[gid_of(w, Kind.TEXTVIEW)]["lines"]
        row = next(i for i, x in enumerate(lines) if webtext.form_button(2).replace(webtext.NBSP, " ") in x)
        cell = webtext.plain(lines[row]).index("[ Form 2 ]")
        a.select(WIN_WEB, gid_of(w, Kind.TEXTVIEW), row * 128 + cell + 2)
        f = await a.wait_window("Form 2: Username")
        texts = [g["text"] for g in f.gadgets.values()]
        for want in ("Username", "Password", "size", "Remember me", "colour", "note",
                     "Sign In", "Create", "Cancel", "File uploads are left out."):
            self.assertIn(want, texts)
        self.assertEqual(f.gadgets[gid_of(f, Kind.PASSWORD)]["kind"], Kind.PASSWORD)
        self.assertEqual(f.gadgets[gid_of(f, Kind.DROPDOWN, 1)]["rows"], ["Red", "Blue"])
        a.value(f.id, gid_of(f, Kind.PASSWORD), "s3cret")
        a.pick_dropdown(f.id, gid_of(f, Kind.DROPDOWN, 0), 0)          # Small
        a.select(f.id, gid_of(f, Kind.CHECKBOX), 0)                    # not remembered
        a.text(f.id, gid_of(f, Kind.EDIT), ["Line one", "Line two"])
        a.click_text(f.id, "Create")
        await a.wait_for(lambda: len(self.requests) == 2, "the POST")
        url, body, ctype, jar = self.requests[1]
        self.assertEqual(url, "https://site.example/a/login.php")
        self.assertEqual(urllib.parse.parse_qsl(body.decode(), keep_blank_values=True), [
            ("user", "bob"), ("pw", "s3cret"), ("token", "abc123"), ("size", "s"),
            ("colour", "blue"), ("note", "Line one\r\nLine two"), ("go", "new")])
        self.assertIs(jar, self.requests[0][3])            # one cookie jar for the window
        await a.wait_for(lambda: f.id not in a.windows, "Fill In closed")
        await a.wait_for(lambda: "Answer" in [g["text"] for g in w.gadgets.values()], "answer")
        # the log has where it went, not the password
        logged = " ".join(r["text"] for r in self.server.db.log_entries(text="web:")[0])
        self.assertIn("web: form POST https://site.example/a/login.php", logged)
        self.assertNotIn("s3cret", logged)

    async def test_search_form_get(self):
        a = await self.signed_on("alice")
        w = await self.open_page(a)
        rows = w.gadgets[gid_of(w, Kind.LISTBOX)]["rows"]
        a.select(WIN_WEB, gid_of(w, Kind.LISTBOX), rows.index("Form 1: Search the site"))
        f = await a.wait_window("Form 1: Search the site")
        a.value(f.id, gid_of(f, Kind.TEXTBOX), "mega65 games")
        a.click_text(f.id, "Go")
        await a.wait_for(lambda: len(self.requests) == 2, "the GET")
        self.assertEqual(self.requests[1][:2], ("https://site.example/search?q=mega65+games",
                                                None))
        logged = " ".join(r["text"] for r in self.server.db.log_entries(text="web:")[0])
        self.assertIn("web: form GET https://site.example/search", logged)
        self.assertNotIn("mega65+games", logged)

    async def test_password_over_http_warns_first(self):
        a = await self.signed_on("alice")
        w = await self.open_page(a, "plain.example/page")
        rows = w.gadgets[gid_of(w, Kind.LISTBOX)]["rows"]
        a.select(WIN_WEB, gid_of(w, Kind.LISTBOX), len(rows) - 1)
        f = await a.wait_window("Form 2: Username")
        a.click_text(f.id, "Sign In")
        await a.wait_for(lambda: any("Not encrypted" in g["text"] for g in f.gadgets.values()),
                         "the warning")
        self.assertEqual(len(self.requests), 1)
        a.click_text(f.id, "Sign In")
        await a.wait_for(lambda: len(self.requests) == 2, "sent the second time")
        self.assertEqual(self.requests[1][0], "http://plain.example/login")
