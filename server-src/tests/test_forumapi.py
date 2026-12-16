"""The Forum Scene API client (internet/forumapi.py) against a fake forum on a local port, and
the forum_links table."""

import http.server
import json
import threading
import unittest
import urllib.parse

from meganet import db as dbmod
from meganet.internet import forumapi

KEY = "k" * 40
TOKEN = "a1" * 32


class FakeForum(http.server.BaseHTTPRequestHandler):
    """Answers as the forum's index.php?r=api does; remembers the requests it got."""
    seen = []

    def log_message(self, *args):
        pass

    def _answer(self, status, data, headers=()):
        body = json.dumps(data).encode()
        self.send_response(status)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, post):
        parts = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(parts.query))
        form = {}
        if post:
            n = int(self.headers.get("Content-Length", 0))
            form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
        FakeForum.seen.append((self.command, parts.path, q, form, dict(self.headers)))
        a = q.get("a")
        if a == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://elsewhere.example/")
            self.end_headers()
            return
        if a == "garbage":
            body = b"<html>oops</html>"
            self.send_response(500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.headers.get("X-Api-Key") != KEY:
            return self._answer(401, {"error": "bad_key", "message": "Wrong server key."})
        if a == "pair":
            if form.get("code") != "K7QX-2M9P":
                return self._answer(400, {"error": "bad_code", "message": "This code is wrong."})
            return self._answer(200, {"token": TOKEN, "user": {"id": 7, "username": "Bob"}})
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self._answer(401, {"error": "bad_token", "message": "Link again."})
        if a == "me":
            return self._answer(200, {"forum": {"name": "Forum Scene", "url": "x"},
                                      "user": {"id": 7, "username": "Bob"}, "unread_topics": 3})
        if a == "forums":
            return self._answer(200, {"categories": [{"id": 1, "title": "MEGA65", "forums": [
                {"id": 4, "title": "Programming", "unread_topics": 1}]}]})
        if a == "topics":
            return self._answer(200, {"forum": None, "page": int(q.get("page", 1)), "pages": 2,
                                      "topics": [{"id": 42, "title": "Which assembler?"}]})
        if a == "topic":
            return self._answer(200, {"topic": {"id": int(q["id"])}, "page": 1, "pages": 1,
                                      "posts": [{"id": 310, "author": "Bob", "text": "> x\nBSA"}]})
        if a == "unlink":
            return self._answer(200, {"ok": True})
        if a == "slow":
            return self._answer(429, {"error": "rate_limited", "message": "Wait."},
                                [("Retry-After", "60")])
        return self._answer(404, {"error": "unknown_action", "message": "Unknown action."})

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)


class ForumApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeForum)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/forum/" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        FakeForum.seen.clear()
        self.api = forumapi.ForumClient(self.url, KEY, timeout=5)

    def test_pair_sends_the_code_by_post_with_the_server_key(self):
        token, name = self.api.pair("K7QX-2M9P", label="MegaNet: Bob")
        self.assertEqual((token, name), (TOKEN, "Bob"))
        method, path, q, form, headers = FakeForum.seen[-1]
        self.assertEqual((method, path, q), ("POST", "/forum/index.php", {"r": "api", "a": "pair"}))
        self.assertEqual(form, {"code": "K7QX-2M9P", "label": "MegaNet: Bob"})
        self.assertEqual(headers["X-Api-Key"], KEY)
        self.assertNotIn("Authorization", headers)

    def test_wrong_code(self):
        with self.assertRaises(forumapi.ForumError) as cm:
            self.api.pair("AAAA-BBBB")
        self.assertEqual((cm.exception.code, cm.exception.status), ("bad_code", 400))
        self.assertEqual(str(cm.exception), "This code is wrong.")
        self.assertFalse(cm.exception.unlinked)

    def test_reading_with_the_token(self):
        self.assertEqual(self.api.me(TOKEN)["unread_topics"], 3)
        self.assertEqual(self.api.boards(TOKEN)["categories"][0]["forums"][0]["title"], "Programming")
        self.assertEqual(self.api.topics(TOKEN, board=4, page=2)["page"], 2)
        self.assertEqual(FakeForum.seen[-1][2], {"r": "api", "a": "topics", "forum": "4", "page": "2"})
        posts = self.api.posts(TOKEN, 42, unread=True)
        self.assertEqual(posts["posts"][0]["text"], "> x\nBSA")
        self.assertEqual(FakeForum.seen[-1][2]["unread"], "1")
        self.assertEqual(FakeForum.seen[-1][4]["Authorization"], "Bearer " + TOKEN)
        self.api.unlink(TOKEN)
        self.assertEqual(FakeForum.seen[-1][0], "POST")

    def test_revoked_token_means_unlinked(self):
        with self.assertRaises(forumapi.ForumError) as cm:
            self.api.me("b2" * 32)
        self.assertTrue(cm.exception.unlinked)

    def test_wrong_server_key(self):
        with self.assertRaises(forumapi.ForumError) as cm:
            forumapi.ForumClient(self.url, "wrong").me(TOKEN)
        self.assertEqual(cm.exception.code, "bad_key")

    def test_errors_redirect_garbage_rate_limit_network(self):
        with self.assertRaises(forumapi.ForumError) as cm:
            self.api._call("redirect", token=TOKEN)
        self.assertEqual(cm.exception.code, "bad_answer")
        self.assertEqual(len(FakeForum.seen), 1, "the redirect isn't followed")
        with self.assertRaises(forumapi.ForumError) as cm:
            self.api._call("garbage", token=TOKEN)
        self.assertEqual((cm.exception.code, cm.exception.status), ("bad_answer", 500))
        with self.assertRaises(forumapi.ForumError) as cm:
            self.api._call("slow", token=TOKEN)
        self.assertEqual(cm.exception.code, "rate_limited")
        with self.assertRaises(forumapi.ForumError) as cm:
            forumapi.ForumClient("http://127.0.0.1:1/forum/", KEY, timeout=2).me(TOKEN)
        self.assertEqual(cm.exception.code, "network")


class LinksTest(unittest.TestCase):
    def setUp(self):
        dbmod.PBKDF2_ITERATIONS = 1000
        self.db = dbmod.Database(":memory:")

    def tearDown(self):
        self.db.close()

    def test_settings_and_links(self):
        self.assertIsNone(forumapi.client_from_db(self.db), "nothing set up yet")
        self.db.set_setting(forumapi.SETTING_URL, "https://forum.example/forum/")
        self.db.set_setting(forumapi.SETTING_KEY, KEY)
        api = forumapi.client_from_db(self.db)
        self.assertEqual(api.endpoint, "https://forum.example/forum/index.php")
        uid = self.db.conn.execute("INSERT INTO users (name, pw_hash, created) "
                                   "VALUES ('bob', 'x', 0)").lastrowid
        links = forumapi.Links(self.db)
        self.assertIsNone(links.get(uid))
        links.save(uid, TOKEN, "Bob")
        self.assertEqual(links.get(uid), (TOKEN, "Bob"))
        links.save(uid, "c3" * 32, "Bob")
        self.assertEqual(links.get(uid)[0], "c3" * 32, "one link per user")
        links.forget(uid)
        self.assertIsNone(links.get(uid))


if __name__ == "__main__":
    unittest.main()
