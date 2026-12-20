"""Internet > Forum Scene (internet/forumscene.py), with the forum's API replaced by a fake one."""

from meganet.internet import WIN_INTERNET, forumapi
from meganet.internet.forumscene import ForumScene
from meganet.protocol import Kind
from tests.test_server import ServerTest

TOKEN = "a1" * 32


class FakeApi:
    """Answers as forumapi.ForumClient does; remembers the calls."""

    def __init__(self):
        self.calls = []
        self.revoked = False

    def _check(self, token):
        if token != TOKEN or self.revoked:
            raise forumapi.ForumError("bad_token", "Link again.", 401)

    def pair(self, code, label=""):
        self.calls.append(("pair", code, label))
        if code != "K7QX-2M9P":
            raise forumapi.ForumError("bad_code", "This code is wrong or has expired.", 400)
        return TOKEN, "Bob"

    def boards(self, token):
        self._check(token)
        self.calls.append(("boards",))
        return {"categories": [{"id": 1, "title": "MEGA65", "forums": [
            {"id": 4, "title": "Programming", "unread_topics": 2},
            {"id": 5, "title": "Games", "unread_topics": 0}]}]}

    def topics(self, token, board=0, page=1):
        self._check(token)
        self.calls.append(("topics", board, page))
        return {"forum": {"id": 4, "title": "Programming"} if board else None,
                "page": page, "pages": 2, "topics": [
                    {"id": 42, "title": "Which assembler?", "author": "Ann", "last_author": "Bob",
                     "replies": 4, "pinned": False, "solved": True, "unread": True,
                     "last_post_at": "2026-12-18T14:05:00+00:00"},
                    {"id": 43, "title": "Héllo “world”", "author": "Cid", "replies": 0,
                     "unread": False, "last_post_at": None}]}

    def posts(self, token, topic, page=1, unread=False):
        self._check(token)
        self.calls.append(("posts", topic, page, unread))
        return {"topic": {"id": topic, "title": "Which assembler?", "forum": "Programming",
                          "locked": False}, "page": page, "pages": 3, "posts": [
            {"id": 310, "author": "Ann", "created_at": "2026-12-18T14:05:00+00:00",
             "text": "Ann wrote:\n> Is there a good one for the 45GS02?\nTry BSA.\n\n    lda #$00\n    sta $d020"},
            {"id": 311, "author": "Bob", "solution": True, "text": "64tass works " + "very " * 40 + "well."}]}

    def unlink(self, token):
        self.calls.append(("unlink",))


def gid(win, kind, nth=0):
    return [g for g, x in sorted(win.gadgets.items()) if x["kind"] == kind][nth]


class ForumSceneTest(ServerTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.forum = next(s for s in self.server.screens.internet.services
                          if isinstance(s, ForumScene))
        self.api = FakeApi()
        self.forum.client = lambda: self.api

    async def open(self, c):
        c.pick("Internet")
        w = await c.wait_window("Internet")
        lb = gid(w, Kind.LISTBOX)
        await c.wait_for(lambda: w.gadgets[lb]["rows"], "the services")
        c.select(WIN_INTERNET, lb, w.gadgets[lb]["rows"].index("Forum Scene"), double=True)

    @staticmethod
    def labels(w):
        return [x["text"] for x in w.gadgets.values() if x["kind"] == Kind.LABEL]

    async def linked(self, name="alice"):
        c = await self.signed_on(name)
        await self.open(c)
        w = await c.wait_window("Link Forum Scene")
        c.value(w.id, gid(w, Kind.TEXTBOX), "k7qx 2m9p")
        c.click_text(w.id, "Link")
        f = await c.wait_window("Forum Scene")
        await c.wait_for(lambda: len(f.gadgets[gid(f, Kind.LISTBOX, 1)]["rows"]) == 2, "the topics")
        return c, f

    async def test_not_set_up(self):
        self.forum.client = lambda: None
        c = await self.signed_on("alice")
        await self.open(c)
        await c.wait_for(lambda: c.alerts, "the alert")
        self.assertIn("isn't set up", c.alerts[-1][1])

    async def test_link_with_a_code(self):
        c = await self.signed_on("alice")
        await self.open(c)
        w = await c.wait_window("Link Forum Scene")
        c.value(w.id, gid(w, Kind.TEXTBOX), "AAAA-BBBB")
        c.click_text(w.id, "Link")
        await c.wait_for(lambda: any("wrong" in t for t in self.labels(w)), "refused")
        self.assertIsNone(self.forum.links.get(self.user_id("alice")))
        c.value(w.id, gid(w, Kind.TEXTBOX), "k7qx 2m9p")        # (any case, any separator)
        c.click_text(w.id, "Link")
        f = await c.wait_window("Forum Scene")
        self.assertEqual(self.api.calls[1], ("pair", "K7QX-2M9P", "MegaNet: alice"))
        self.assertEqual(self.forum.links.get(self.user_id("alice")), (TOKEN, "Bob"))
        boards = gid(f, Kind.LISTBOX, 0)
        await c.wait_for(lambda: len(f.gadgets[boards]["rows"]) == 4, "the boards")
        self.assertEqual(f.gadgets[boards]["rows"], ["Latest topics", "MEGA65", "  Programming 2", "  Games"])
        topics = gid(f, Kind.LISTBOX, 1)
        await c.wait_for(lambda: len(f.gadgets[topics]["rows"]) == 2, "the topics")
        rows = f.gadgets[topics]["rows"]
        self.assertTrue(rows[0].startswith("* "), rows[0])
        self.assertIn("[solved] Which assembler? (Bob, 4)", rows[0])
        self.assertIn('Hello "world" (Cid, 0)', rows[1])
        self.assertIn("Latest topics: page 1/2", self.labels(f))

    def user_id(self, name):
        return self.server.db.user(name=name)["id"]

    async def test_boards_pages_and_reading(self):
        c, f = await self.linked()
        boards, topics = gid(f, Kind.LISTBOX, 0), gid(f, Kind.LISTBOX, 1)
        c.select(f.id, boards, 1)                               # a category: nothing
        c.select(f.id, boards, 2)
        await c.wait_for(lambda: "Programming: page 1/2" in self.labels(f), "the board")
        self.assertEqual(self.api.calls[-1], ("topics", 4, 1))
        c.click_text(f.id, "Older >")
        await c.wait_for(lambda: "Programming: page 2/2" in self.labels(f), "page 2")
        c.select(f.id, topics, 0)
        await c.wait_for(lambda: c.enabled(f.id, "Unread"), "Unread")
        c.click_text(f.id, "Unread")
        t = await c.wait_window("Which assembler?")
        view = gid(t, Kind.TEXTVIEW)
        await c.wait_for(lambda: t.gadgets[view]["lines"], "the posts")
        self.assertEqual(self.api.calls[-1], ("posts", 42, 1, True))
        lines = t.gadgets[view]["lines"]
        self.assertTrue(lines[0].startswith("-- Ann, 12-18"), lines[0])
        self.assertIn("> Is there a good one for the 45GS02?", lines)
        self.assertIn("    lda #$00", lines, "code as it is")
        self.assertTrue(any(line.startswith("-- Bob,") and "(solution)" in line for line in lines))
        cols = max(len(line) for line in lines)
        self.assertLessEqual(cols, 76, "wrapped to the view")
        self.assertTrue(any("Programming, page 1/3" in x for x in self.labels(t)))
        c.click_text(t.id, "Next >")
        await c.wait_for(lambda: self.api.calls[-1] == ("posts", 42, 2, False), "page 2")

    async def test_a_revoked_link_asks_again(self):
        c, f = await self.linked()
        self.api.revoked = True
        c.click_text(f.id, "Refresh")
        await c.wait_window("Link Forum Scene")
        await c.wait_for(lambda: c.alerts, "told")
        self.assertIn("link again", c.alerts[-1][1])
        self.assertIsNone(self.forum.links.get(self.user_id("alice")))

    async def test_unlink(self):
        c, f = await self.linked()
        c.click_text(f.id, "Unlink")
        w = await c.wait_window("Unlink")
        c.click_text(w.id, "Unlink")
        await c.wait_for(lambda: ("unlink",) in self.api.calls, "the forum told")
        await c.wait_for(lambda: c.alerts, "done")
        self.assertIsNone(self.forum.links.get(self.user_id("alice")))
        self.assertIn("Unlinked", c.alerts[-1][1])
