"""Internet > Forum Scene: read the Forum Scene forum (https://forumscene65.alwaysdata.net) as
the member who linked their account, through its read-only API (forumapi.py).

First time (no link yet), a small window asks for the one-time code the member creates on the
forum, in My account > Linked apps:

    +----------------------------------------------------------+
    | Link your Forum Scene account                            |
    | 1. On the forum, open My account > Linked apps.          |
    | 2. Click Create a code: 8 letters and digits.            |
    | 3. Type it here within 10 minutes.                       |
    | Code: [K7QX-2M9P   ]                                     |
    | (status)                          [Link]  [Cancel]       |
    +----------------------------------------------------------+

Then the forum (a dynamic id, 624x166, like the News Feeds):

    +-----------------------------------------------------------------------------+
    | Boards             | Latest topics: page 1/3                                |
    | [Latest topics   ] | [* 12-18 Which assembler?        (Bob, 4)            ] |
    | [MEGA65          ] | [  12-17 ...                                         ] |
    | [  Programming 1 ] |                                                        |
    | ...                | [< Newer] [Older >]   [Unread]  [Read]                 |
    | [Refresh][Unlink]  | (status: linked as Bob)                                |
    +-----------------------------------------------------------------------------+

"* " marks a topic with posts the member hasn't read. Read (or a double click) opens the topic
in its own window, 10 posts a page, as plain text wrapped to the window; Unread opens it at the
first unread post. The pages read are marked as read on the forum, as there.

Every call runs in a thread (they block), with the member's token; the token never goes to the
MEGA65. A token the forum no longer knows (the member removed the access, changed their
password, or was banned) is forgotten here, and the member is asked to link again.
"""

import asyncio
import datetime
import logging

from .. import permissions
from ..protocol import GFlag, WFlag, clean_text
from ..ui import Window, Label, TextBox, TextView, ListBox, Button, MARGIN, confirm
from . import forumapi, webtext
from .base import Integration

log = logging.getLogger("meganet")
FORUM = permissions.register("internet.forum", "Read Forum Scene", like="internet.use")
TITLE = "Forum Scene"
WIN_W, WIN_H = 624, 166
LIST_X, LIST_W = 8, 176          # the boards
RIGHT_X, RIGHT_W = 192, 424      # the topics
LINK_W, LINK_H = 400, 92
TOPIC_W, TOPIC_H = 624, 171      # (the most the screen holds: CLIENT_MAX_H)
LATEST = 0                       # the "board" of the latest active topics


def short_date(iso):
    """'2026-12-18T14:05:00+01:00' -> '12-18 14:05' in this server's time; '' if unreadable."""
    try:
        when = datetime.datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return ""
    return when.strftime("%m-%d %H:%M")


def text_of(s):
    """Forum text (UTF-8) -> what the client shows (printable ASCII)."""
    return clean_text(webtext.ascii_text(str(s or "")).replace("\n", " "))


class Reader:
    """One user's Forum Scene windows."""

    def __init__(self, session):
        self.session = session
        self.win = None              # the forum window
        self.link_win = None         # the window asking for the code
        self.topic_win = None        # the topic being read
        self.boards = []             # boards list row -> board id, or None (a category)
        self.board = LATEST
        self.page, self.pages = 1, 1
        self.topics = []             # the topics shown
        self.topic = None            # the topic read: its id
        self.topic_page, self.topic_pages = 1, 1
        self.topic_title = ""
        self.busy = False


class ForumScene(Integration):
    name = TITLE
    description = ("Read the Forum Scene forum, the independent home of MEGA65 users, with "
                   "your own forum account: link it once with a code from the forum.")
    permission = FORUM
    order = 30

    def __init__(self, server):
        super().__init__(server)
        self.readers = {}            # session -> Reader
        self.client = lambda: forumapi.client_from_db(self.server.db)   # (tests replace it)
        self._links = None

    @property
    def links(self):
        if self._links is None:
            self._links = forumapi.Links(self.server.db)
        return self._links

    def open(self, session):
        api = self.client()
        if api is None:
            return session.alert(TITLE, "Forum Scene isn't set up on this server yet.")
        r = self.readers.get(session) or Reader(session)
        self.readers[session] = r
        if self.links.get(session.user_id) is None:
            return self._link_window(r)
        return self._forum_window(r)

    # ---- calling the forum ----

    @staticmethod
    def bg(coro):
        """Run a call to the forum in the background: the session goes on reading the client
        meanwhile (a slow forum mustn't freeze the member's desktop)."""
        asyncio.ensure_future(coro)

    async def call(self, r, method, *args, **kwargs):
        """api.method(token, ...) in a thread. Returns its answer, or None after telling the
        member what went wrong (and forgetting a link the forum no longer knows)."""
        api = self.client()
        link = self.links.get(r.session.user_id)
        if api is None or link is None:
            self._unlinked(r, "Forum Scene isn't set up on this server any more."
                           if api is None else None)
            return None
        try:
            return await asyncio.to_thread(getattr(api, method), link[0], *args, **kwargs)
        except forumapi.ForumError as e:
            if r.session.closed:
                return None
            if e.unlinked:
                r.session.log("forum: link to %s no longer valid" % link[1])
                self.links.forget(r.session.user_id)
                self._unlinked(r, "The forum doesn't know this link any more: link again.")
            else:
                self.say(r, str(e))
            return None
        except Exception as e:                       # (a bug: told, logged)
            log.exception("forum: %s: %r", method, e)
            self.say(r, "Something went wrong talking to the forum.")
            return None

    def say(self, r, text):
        """A line on the status line of the window in front: the topic's, else the forum's."""
        for win in (r.topic_win, r.win, r.link_win):
            if win is not None:
                win.status.set_text(text_of(text)[:win.status.w // 8])
                return

    def _unlinked(self, r, why):
        for name in ("topic_win", "win"):
            win = getattr(r, name)
            if win is not None:
                win.on_close = None
                win.close()
                setattr(r, name, None)
        if why:
            r.session.alert(TITLE, why)
        if self.client() is not None and not r.session.closed:
            self._link_window(r)

    # ---- linking ----

    def _link_window(self, r):
        if r.link_win is not None:
            return None
        win = Window.centred("Link Forum Scene", LINK_W, LINK_H,
                             flags=WFlag.CLOSE | WFlag.MOVABLE, on_close=lambda w: self._link_closed(r))
        y = 2
        for line in ("Link your Forum Scene account, once:",
                     "1. On the forum, open My account > Linked apps.",
                     "2. Click Create a code: 8 letters and digits.",
                     "3. Type it here within 10 minutes."):
            win.add(Label(MARGIN, y, LINK_W - 2 * MARGIN, 10, line))
            y += 11
        win.add(Label(MARGIN, y + 3, 48, 10, "Code:"))
        win.code = win.add(TextBox(60, y + 1, 8 * 10 + 17, 12))
        win.status = win.add(Label(MARGIN, LINK_H - 18, 224, 10, "Your password is never asked."))
        win.add(Button(LINK_W - 168, LINK_H - 20, 72, 16, "Link", GFlag.DEFAULT, needs=win.code,
                       on_click=lambda b: self.bg(self.link(r))))
        win.add(Button(LINK_W - 88, LINK_H - 20, 80, 16, "Cancel", on_click=lambda b: self._close_link(r)))
        r.link_win = win
        win.show(r.session)
        return None

    def _link_closed(self, r):
        r.link_win = None

    def _close_link(self, r):
        if r.link_win is not None:
            r.link_win.close()
            r.link_win = None

    async def link(self, r):
        win, s = r.link_win, r.session
        api = self.client()
        if win is None or api is None or r.busy:
            return None
        code = "".join(ch for ch in win.code.value.upper() if ch.isalnum())
        if len(code) != 8:
            return win.status.set_text("The code has 8 letters and digits.")
        win.status.set_text("Linking...")
        r.busy = True
        try:
            token, name = await asyncio.to_thread(api.pair, code[:4] + "-" + code[4:],
                                                  "MegaNet: %s" % (s.user or "")[:40])
        except forumapi.ForumError as e:
            if r.link_win is not None:
                r.link_win.status.set_text(text_of(e)[:28])
            return None
        finally:
            r.busy = False
        if s.closed:
            return None
        self.links.save(s.user_id, token, name)
        s.log("forum: linked to %s" % name)
        self._close_link(r)
        return self._forum_window(r)

    def ask_unlink(self, r):
        link = self.links.get(r.session.user_id)
        if link is None:
            return None
        return confirm(r.session, "Unlink", ["Unlink your Forum Scene account %s?" % text_of(link[1])[:20],
                                             "You can link it again with a new code."],
                       lambda: self.bg(self.unlink(r)), None, command="Unlink")

    async def unlink(self, r):
        api, link = self.client(), self.links.get(r.session.user_id)
        if link is None:
            return None
        if api is not None:
            try:                                     # (the forum forgets the token too)
                await asyncio.to_thread(api.unlink, link[0])
            except forumapi.ForumError:
                pass                                 # (gone already, or unreachable: the
        self.links.forget(r.session.user_id)         #  member can remove it on the forum)
        r.session.log("forum: unlinked from %s" % link[1])
        self._unlinked(r, None)
        self._close_link(r)
        return r.session.alert(TITLE, "Unlinked. On the forum, My account > Linked apps "
                                      "shows what can read your account.")

    # ---- the forum window: boards and topics ----

    def _forum_window(self, r):
        if r.win is not None:
            return self.bg(self.load_boards(r))
        win = Window(TITLE, 4, 13, WIN_W, WIN_H, on_close=lambda w: self._closed(r))
        win.add(Label(LIST_X, 2, LIST_W, 10, "Boards"))
        r.list = win.add(ListBox(LIST_X, 14, LIST_W, 124, ["Latest topics"],
                                 on_select=lambda g, i, d: self.pick_board(r, i)))
        r.head = win.add(Label(RIGHT_X, 2, RIGHT_W, 10, "Latest topics"))
        r.list_t = win.add(ListBox(RIGHT_X, 14, RIGHT_W, 104, [],
                                   on_select=lambda g, i, d: self.pick_topic(r, i, d)))
        y = WIN_H - 40
        r.newer_b = win.add(Button(RIGHT_X, y, 72, 16, "< Newer", GFlag.DISABLED,
                                   on_click=lambda b: self.bg(self.load_topics(r, r.page - 1))))
        r.older_b = win.add(Button(RIGHT_X + 80, y, 72, 16, "Older >", GFlag.DISABLED,
                                   on_click=lambda b: self.bg(self.load_topics(r, r.page + 1))))
        r.unread_b = win.add(Button(RIGHT_W + RIGHT_X - 144, y, 64, 16, "Unread", GFlag.DISABLED,
                                    on_click=lambda b: self.read(r, unread=True)))
        r.read_b = win.add(Button(RIGHT_W + RIGHT_X - 72, y, 72, 16, "Read", GFlag.DISABLED | GFlag.DEFAULT,
                                  on_click=lambda b: self.read(r)))
        y = WIN_H - 20
        win.add(Button(LIST_X, y, 80, 16, "Refresh", on_click=lambda b: self.bg(self.load_boards(r))))
        win.add(Button(LIST_X + 88, y, 88, 16, "Unlink", on_click=lambda b: self.ask_unlink(r)))
        link = self.links.get(r.session.user_id)
        win.status = win.add(Label(RIGHT_X, y + 3, RIGHT_W, 10,
                                   "Linked as %s." % text_of(link[1]) if link else ""))
        r.win = win
        win.show(r.session)
        return self.bg(self.load_boards(r))

    def _closed(self, r):
        r.win = None

    async def load_boards(self, r):
        data = await self.call(r, "boards")
        if data is None or r.win is None:
            return None
        rows, r.boards = ["Latest topics"], [LATEST]
        for cat in data.get("categories", []):
            rows.append(text_of(cat.get("title"))[:ListBox.ROW_MAX])
            r.boards.append(None)
            for f in cat.get("forums", []):
                n = int(f.get("unread_topics") or 0)
                title = text_of(f.get("title"))
                rows.append(("  %s%s" % (title[:18], " %d" % n if n else ""))[:ListBox.ROW_MAX])
                r.boards.append(int(f["id"]))
        r.list.set_rows(rows)
        if r.board in r.boards:
            r.list.selected = r.boards.index(r.board)
            r.list.set_value(r.list.selected)
        else:
            r.board = LATEST
        return await self.load_topics(r, r.page if r.topics else 1)

    def pick_board(self, r, index):
        if index is None or index >= len(r.boards) or r.boards[index] is None:
            return None                              # (a category: nothing to show)
        r.board = r.boards[index]
        return self.bg(self.load_topics(r, 1))

    async def load_topics(self, r, page):
        if r.win is None:
            return None
        r.head.set_text("Loading...")
        data = await self.call(r, "topics", board=r.board, page=max(1, page))
        if data is None or r.win is None:
            return None
        r.page, r.pages = int(data.get("page", 1)), int(data.get("pages", 1))
        r.topics = data.get("topics", [])
        r.list_t.set_rows([self._topic_row(t) for t in r.topics])
        board = data.get("forum")
        name = text_of(board["title"]) if board else "Latest topics"
        r.head.set_text(("%s: page %d/%d" % (name, r.page, r.pages))[:RIGHT_W // 8])
        r.newer_b.enable(r.page > 1)
        r.older_b.enable(r.page < r.pages)
        r.read_b.enable(False)
        r.unread_b.enable(False)
        if not r.topics:
            r.win.status.set_text("No topics here yet.")
        return None

    @staticmethod
    def _topic_row(t):
        mark = "*" if t.get("unread") else " "
        flags = ("[pin] " if t.get("pinned") else "") + ("[solved] " if t.get("solved") else "")
        when = short_date(t.get("last_post_at"))[:5]
        row = "%s %s %s%s (%s, %d)" % (mark, when, flags, text_of(t.get("title")),
                                       text_of(t.get("last_author") or t.get("author")),
                                       int(t.get("replies") or 0))
        return row[:ListBox.ROW_MAX]

    def pick_topic(self, r, index, double):
        if index is None or index >= len(r.topics):
            return None
        r.read_b.enable(True)
        r.unread_b.enable(bool(r.topics[index].get("unread")))
        if double:
            return self.read(r, unread=bool(r.topics[index].get("unread")))
        return None

    # ---- reading a topic ----

    def read(self, r, unread=False):
        i = r.list_t.selected if r.win is not None else None
        if i is None or i >= len(r.topics):
            return None
        t = r.topics[i]
        r.topic, r.topic_title = int(t["id"]), text_of(t.get("title"))
        return self.bg(self.load_posts(r, 1, unread=unread))

    def _topic_window(self, r):
        if r.topic_win is not None:
            return
        win = Window(r.topic_title[:40] or TITLE, 4, 11, TOPIC_W, TOPIC_H,
                     on_close=lambda w: self._topic_closed(r))
        r.text = win.add(TextView(MARGIN, 2, TOPIC_W - 2 * MARGIN, TOPIC_H - 26, [], from_top=True))
        y = TOPIC_H - 20
        r.prev_b = win.add(Button(MARGIN, y, 72, 16, "< Prev", GFlag.DISABLED,
                                  on_click=lambda b: self.bg(self.load_posts(r, r.topic_page - 1))))
        r.next_b = win.add(Button(MARGIN + 80, y, 72, 16, "Next >", GFlag.DISABLED,
                                  on_click=lambda b: self.bg(self.load_posts(r, r.topic_page + 1))))
        win.status = win.add(Label(MARGIN + 168, y + 3, TOPIC_W - 2 * MARGIN - 168, 10, ""))
        r.topic_win = win
        win.show(r.session)

    def _topic_closed(self, r):
        r.topic_win = None
        if r.win is not None:                        # (what was read is no longer unread)
            self.bg(self.load_topics(r, r.page))

    async def load_posts(self, r, page, unread=False):
        if r.topic is None:
            return None
        data = await self.call(r, "posts", r.topic, page=max(1, page), unread=unread)
        if data is None:
            return None
        topic = data.get("topic") or {}
        if topic.get("title"):
            r.topic_title = text_of(topic["title"])
        if r.topic_win is not None and r.topic_win.title != r.topic_title[:40]:
            r.topic_win.on_close = None              # (another topic: a fresh window)
            r.topic_win.close()
            r.topic_win = None
        self._topic_window(r)
        r.topic_page, r.topic_pages = int(data.get("page", 1)), int(data.get("pages", 1))
        r.text.set_lines(self.post_lines(data.get("posts", []), r.text.columns()), top=True)
        r.prev_b.enable(r.topic_page > 1)
        r.next_b.enable(r.topic_page < r.topic_pages)
        state = " (locked)" if topic.get("locked") else ""
        r.topic_win.status.set_text(("%s, page %d/%d%s" % (text_of(topic.get("forum")), r.topic_page,
                                                          r.topic_pages, state))[:56])
        return None

    @staticmethod
    def post_lines(posts, cols):
        """The posts of a page as screen lines: a heading line for each, then its text wrapped
        to `cols` (quotes keep their "> " on every line). At most TextView.CLIENT_LINES."""
        out = []
        for p in posts:
            if out:
                out.append("")
            head = "-- %s, %s%s" % (text_of(p.get("author")), short_date(p.get("created_at")),
                                    " (solution)" if p.get("solution") else "")
            out.append(head[:cols])
            for line in webtext.ascii_text(str(p.get("text") or "")).split("\n"):
                line = clean_text(line.rstrip())
                if line.startswith(">"):
                    body = line.lstrip("> ").strip()
                    out.extend(("> " + part) for part in (webtext.wrap([body], cols - 2) if body else [""]))
                elif line.startswith(("    ", "\t")) or not line.strip():
                    out.append(line[:cols])              # (code and blank lines as they are)
                else:
                    out.extend(webtext.wrap([line], cols))
        limit = TextView.CLIENT_LINES
        if len(out) > limit:
            out = out[:limit - 1] + ["(This page is too long for the screen: the rest is cut.)"]
        return out

    # ---- sessions ----

    def disconnected(self, session):
        self.readers.pop(session, None)

    def permissions_changed(self, session):
        r = self.readers.get(session)
        if r is None or session.can(FORUM) and session.can(permissions.INTERNET_USE):
            return
        for name in ("topic_win", "win", "link_win"):
            win = getattr(r, name)
            if win is not None:
                win.on_close = None
                win.close()
                setattr(r, name, None)
