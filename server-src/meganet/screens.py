"""The screens the server sends: the menu bar, the welcome window, Who's Online, My Account
and the chat lobby. More areas come later.

Fixed window ids (all below session.FIRST_DYNAMIC_WIN):
    1 = welcome, 2 = the chat room you are in (chat.py), 26-27 chat, 3 = games (games/lobby.py),
    4-7 = administration (admin.py), 8 = Who's Online, 9 = My Account, 10 = User Search,
    11 = the Message of the Day editor (admin.py), 12 = Help > Getting Around,
    13-16 = Page Admin and the messages to the admins (pages.py),
    17-18 = Private Messages (mail.py), 19 = Reset Password (account.py),
    22-25 = Message Boards (boards.py), 32-35 = Voting (polls.py), 36-40 = News (news.py),
    41-48 = File Library (filelib.py), 49 = Admin > Server Log (serverlog.py),
    50 = chat's Delete Room confirmation, 51-54 = a game's lobby and chess dialogs
    (games/challenge.py, games/chess.py), 55 = "Loading Chess" (session.send_resource),
    56 = Internet (internet/__init__.py), 57 = its Web Browser (internet/web.py),
    58-63 = Art Gallery (gallery/__init__.py),
    20 = the New User sign-up wizard (signup.py, before sign-on);
    private chats with an admin take dynamic ids

The menu bar (MENU_TREE) offers only what the user's role allows (permissions.py), and every
item checks its permission again when it's picked, since a client can send any MENU_PICK it
likes. Picks of ids that weren't in the menu sent to that session are ignored (ui.Menu).
"""

import os
import time

from . import __version__
from . import permissions as perms
from .account import Account, WIN_ACCOUNT
from .bank import Bank
from .admin import Admin
from .boards import Boards
from .chat import Chat
from .desktop import Desktop
from .livedesk import LiveDesk
from .polls import Polls
from .news import News
from .filelib import FileLibrary
from .sidlib import SidLibrary
from .serverlog import LogWindows
from .internet import InternetArea
from .gallery import Gallery
from .im import IMs
from .presence import Presence, STATUSES, LABELS, AWAY, AWAY_MESSAGE_MAX
from . import karma
from .mail import Mail
from .pages import Pages
from .signup import Signup
from .protocol import (WFlag, GFlag, MENU_SEPARATOR, VERSION, SLOT_STATUS, SLOT_PAGE, SLOT_ADMIN_MAIL,
                       SLOT_MAIL, SLOT_NEW_USER, SLOT_IM, SLOT_NEWS, SLOT_MUSIC, MENU_MY_ACCOUNT, MENU_LATE, Icon,
                       MEGANET_MENU,
                       S, Writer, clean_text, BROADCAST_MAX, BROADCAST_SECS)
from .ui import Window, Button, Label, TextBox, ListBox, TextView, Menu, add_buttons, closer

WIN_WELCOME = 1
WIN_LOBBY = 2
WIN_WHO = 8
WIN_SEARCH = 10
WIN_HELP = 12
SEARCH_MAX = 100             # rows a search shows

# Menu ids. They are fixed, so an item keeps its id whichever others a user's role hides.
# Titles 1-$0F; each title's items in its own block of 16.
M_AREAS, M_MEMBERS, M_HELP = 0x01, 0x02, 0x04
M_ADMIN = MENU_LATE              # $E0: right of the client's Window menu
M_BOARDS, M_CHAT, M_NEWS, M_FILES, M_GAMES = 0x10, 0x11, 0x12, 0x13, 0x14
M_GALLERY, M_MUSIC, M_MAIL = 0x15, 0x16, 0x17
M_VOTING = 0x18
M_INTERNET = 0x19
M_BANK = 0x1A
M_WHO, M_MEMBERS_SEP, M_SEARCH = 0x20, 0x21, 0x23     # $21: no longer used (was a separator)
M_ACCOUNT = MENU_MY_ACCOUNT      # $22: sent by the client's own MegaNet > My Account
M_STATS = 0x25                   # MegaNet > System Stats (under the client's own title)
M_ROLES, M_USERS, M_MOTD, M_ADMIN_MSGS = 0x30, 0x31, 0x32, 0x33
M_ABOUT, M_GETTING_AROUND, M_PAGE_ADMIN = 0x40, 0x41, 0x42
M_STATUS = 0x05                  # the last title before the client's Window menu
M_AVAILABLE, M_AWAY, M_OFFLINE = 0x50, 0x51, 0x52
M_STATUS_SEP, M_AWAY_MESSAGE = 0x54, 0x53
WIN_AWAY_MESSAGE = 59             # Status > Away Message... (modal)
M_SETTINGS = 0x34
M_BROADCAST = 0x35
M_LOG = 0x36
M_TOS = 0x37
M_BANK_SETTINGS = 0x38
STATUS_ITEMS = dict(zip((M_AVAILABLE, M_AWAY, M_OFFLINE), STATUSES))
WIN_WHO_W, WIN_WHO_H = 300, 136

# (id, label, permission or None for everyone signed on, action name on Screens)
MENU_TREE = [
    (M_AREAS, "Areas", [
        (M_NEWS, "News", perms.NEWS_READ, "open_news"),
        (M_BOARDS, "Message Boards", "boards.read", "open_boards"),
        (M_CHAT, "Chat Rooms", "chat.use", "open_chat"),
        (M_MAIL, "Private Messages", perms.MAIL_USE, "open_mail"),
        (M_GALLERY, "Art Gallery", perms.GALLERY_VIEW, "open_gallery"),
        (M_MUSIC, "SID Music", "music.listen", "open_music"),
        (M_FILES, "File Library", "files.download", "open_files"),
        (M_GAMES, "Games", "games.play", "open_games"),
        (M_INTERNET, "Internet", perms.INTERNET_USE, "open_internet"),
        (M_VOTING, "Voting", perms.POLLS_VOTE, "open_voting"),
        (M_BANK, "Bank", perms.BANK_USE, "open_bank"),
    ]),
    (M_MEMBERS, "Members", [
        (M_WHO, "Who's Online", None, "open_who"),
        (M_SEARCH, "User Search...", None, "open_search"),
    ]),
    (M_HELP, "Help", [
        (M_ABOUT, "About MegaNet", None, "about"),
        (M_GETTING_AROUND, "Getting Around", None, "getting_around"),
        (M_PAGE_ADMIN, "Page Admin", None, "page_admin"),
    ]),
    # Your status: the current one is marked "*" (menu_for). Right before Window.
    (M_STATUS, "Status", [
        (M_AVAILABLE, "Available", None, "set_status"),
        (M_AWAY, "Away", None, "set_status"),
        (M_OFFLINE, "Offline", None, "set_status"),
        (M_STATUS_SEP, MENU_SEPARATOR, None, None),
        (M_AWAY_MESSAGE, "Away Message...", None, "ask_away_message"),
    ]),
    # Only for admins (is_admin: Moderators answer pages but don't get it), each item only
    # with its key. Its id puts it right of the client's Window menu.
    (M_ADMIN, "Admin", [
        (M_USERS, "User Editor...", perms.ADMIN_USERS, "open_users"),
        (M_ROLES, "Roles...", perms.ADMIN_ROLES, "open_roles"),
        (M_MOTD, "Message of the Day...", perms.ADMIN_MOTD, "open_motd"),
        (M_TOS, "Terms of Service...", perms.ADMIN_TOS, "open_tos"),
        (M_ADMIN_MSGS, "Messages from users...", perms.ADMIN_PAGES, "open_admin_messages"),
        (M_SETTINGS, "System Settings...", perms.ADMIN_SETTINGS, "open_settings"),
        (M_BANK_SETTINGS, "Bank Settings...", perms.ADMIN_BANK, "open_bank_settings"),
        (M_BROADCAST, "Broadcast...", perms.ADMIN_BROADCAST, "open_broadcast"),
        (M_LOG, "Server Log...", perms.ADMIN_LOG, "open_log"),
    ]),
]

DENIED = "Your account can't use %s."
ADMIN_KEYS = (perms.ADMIN_USERS, perms.ADMIN_ROLES, perms.ADMIN_MOTD, perms.ADMIN_TOS,
              perms.ADMIN_SETTINGS, perms.ADMIN_BANK,
              perms.ADMIN_BROADCAST, perms.ADMIN_LOG)


def is_admin(session):
    """An admin: may edit users, roles or the message of the day (admin.pages alone, a
    Moderator's, isn't enough). Only admins get the Admin menu."""
    return any(session.can(k) for k in ADMIN_KEYS)


TITLE_NEEDS = {M_ADMIN: is_admin}     # titles shown only when this says so


def server_version():
    """The server's version: the newest client release it knows (updates.BUILD_NAMES: kept
    up to date for the updates), and the git commit it was deployed from (DEPLOYED, next to
    the code on the live server), e.g. "2.5 (370a95a)"."""
    from .updates import BUILD_NAMES
    name = BUILD_NAMES[max(BUILD_NAMES)]
    try:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "DEPLOYED")) as f:
            commit = f.read().split(",")[0].strip()
        return "%s (%s)" % (name, commit[:16]) if commit else name
    except OSError:
        return name


def client_version(session):
    """The client's version from its HELLO's build: "2.4 (build 6)"."""
    from .updates import build_name
    if not session.build:
        return "unknown"
    return "%s (build %d)" % (build_name(session.build), session.build)


def version_line():
    """The welcome window's version line."""
    return "MegaNet server %s, protocol %d" % (server_version(), VERSION)


def search_row(name, role, seen, joined):
    """A User Search row (and its heading): the columns line up in the client's font."""
    return "%-11s %-10s %-16s  %s" % (name[:11], role[:10], seen, joined)


def who_row(viewer, s):
    """Who's Online: the name and (Status); admins see the role too."""
    status = "(%s)" % (Presence.away_text(s) if s.status == AWAY else LABELS[s.status])
    if is_admin(viewer):
        return ("%-11s%-12s%s" % (s.user, status, s.role or "-"))[:33]
    return "%-11s%s" % (s.user, status)


class Screens:
    def __init__(self, server):
        self.server = server
        self.chat = Chat(server)
        self.admin = Admin(server)
        self.pages = Pages(server)
        self.mail = Mail(server)
        self.boards = Boards(server)
        self.account = Account(server)
        self.signup = Signup(server)
        self.who = {}                # session -> its open Who's Online window
        self.presence = Presence(server)
        self.ims = IMs(server)
        self.desktop = Desktop(self)
        self.polls = Polls(server)
        self.news = News(server)
        self.files = FileLibrary(server)
        self.music = SidLibrary(server)
        self.logs = LogWindows(server)
        self.internet = InternetArea(server)
        self.gallery = Gallery(server)
        self.bank = Bank(server)
        self.live = LiveDesk(self)       # the ticker, the online line, the icons' badges

    def signed_on(self, session, welcome=True, after=None):
        """Everything a session gets on signing on. The desktop icons come first, under a
        "One moment..." window; then the welcome window, or (`welcome` False) `after()`: the
        sign-up wizard's "account set up" window, which shows the welcome after it."""
        session.send_skin()                   # (first: the rest is drawn in it)
        session.send_font()
        self.send_menu(session)
        self.presence.show_icon(session)
        then = (lambda: self.welcome(session)) if welcome else after
        self.desktop.start(session, then)
        self.pages.signed_on(session)
        self.mail.signed_on(session)
        self.news.signed_on(session)          # (the newspaper icon, if there's unread news)
        self.new_users_changed()          # (a new account is a new user for the admins)
        karma.earn(self.server, session.user_id, "signed on")
        self.refresh_who()
        self.live.signed_on(session, new_member=not welcome)    # (welcome False: sign-up)
        autoplay = os.environ.get("MEGANET_SID_AUTOPLAY")     # (tests: a tune at once)
        if autoplay:
            from . import sidcheck
            with open(autoplay, "rb") as f:
                psid = sidcheck.parse(f.read())
            session.play_sid(psid, psid.start - 1, "autoplay %s" % os.path.basename(autoplay))

    def notify_click(self, session, slot):
        """C.NOTIFY_CLICK for a slot whose icon this session was sent (session.py checks)."""
        if slot == SLOT_STATUS:
            return self.presence.click(session)
        if slot in (SLOT_PAGE, SLOT_ADMIN_MAIL):
            return self.pages.notify_click(session, slot)
        if slot == SLOT_MAIL:
            return self.mail.notify_click(session, slot)
        if slot == SLOT_IM:
            return self.ims.notify_click(session, slot)
        if slot == SLOT_NEWS:
            return self.news.notify_click(session, slot)
        if slot == SLOT_MUSIC:
            return self.music.notify_click(session, slot)
        if slot == SLOT_NEW_USER:
            new = self.server.db.new_users()
            return self.admin.open_users(session, new[0]["id"] if new else None)
        return None

    def new_users_changed(self):
        """The person icon for every signed-on holder of admin.users while there are users
        in the default role (New User); gone when there are none."""
        n = len(self.server.db.new_users())
        for s in self.online():
            if n and s.can(perms.ADMIN_USERS):
                s.set_notify(SLOT_NEW_USER, Icon.PERSON,
                             "1 new user" if n == 1 else "%d new users" % n)
            else:
                s.set_notify(SLOT_NEW_USER, Icon.NONE)

    # ---- the menu bar ----

    def menu_for(self, session):
        """The Menu this session may use: items filtered by session.can(), separators tidied,
        and titles left out when none of their items are left."""
        menu = Menu()
        for title_id, title, items in MENU_TREE:
            if title_id in TITLE_NEEDS and not TITLE_NEEDS[title_id](session):
                continue
            allowed = [it for it in items if it[2] is None or session.can(it[2])]
            # no separator at the start, the end, or twice in a row
            tidy = []
            for it in allowed:
                if it[1] == MENU_SEPARATOR and (not tidy or tidy[-1][1] == MENU_SEPARATOR):
                    continue
                tidy.append(it)
            while tidy and tidy[-1][1] == MENU_SEPARATOR:
                tidy.pop()
            if not tidy:
                continue
            menu.title(title_id, title)
            for item_id, label, key, action in tidy:
                if item_id in STATUS_ITEMS:              # the current status is marked
                    label = ("* " if STATUS_ITEMS[item_id] == session.status else "  ") + label
                if label == MENU_SEPARATOR:
                    menu.separator(item_id, title_id)
                else:
                    menu.item(item_id, title_id, label, self._pick(key, getattr(self, action)))
        # MegaNet > My Account is on the client's own menu: always accepted, never sent.
        menu.client_item(M_ACCOUNT, "My Account", self._pick(None, self.open_account))
        # MegaNet > System Stats: sent, under the client's own title (stats.py)
        menu.item(M_STATS, MEGANET_MENU, "System Stats", self._pick(None, self.open_stats))
        return menu

    def open_stats(self, session, item=None):
        from .stats import StatsWindow
        return StatsWindow(self.server, session).show()

    def send_menu(self, session):
        self.menu_for(session).show(session)

    def _pick(self, key, action):
        """Wrap a menu action so it re-checks `key` when picked."""
        def pick(item):
            session = item.session
            if key is not None and not session.can(key):
                name = item.label.rstrip(".")
                session.warn("refused menu %s: no %s" % (name, key))
                return session.alert(name, DENIED % name)
            return action(session, item)
        return pick

    # ---- menu actions: fn(session, item) ----

    def set_status(self, session, item):
        self.presence.set(session, STATUS_ITEMS[item.id])

    def ask_away_message(self, session, item=None):
        """Status > Away Message...: a short message, then Away."""
        win = Window.centred("Away Message", 320, 46, win_id=WIN_AWAY_MESSAGE,
                             flags=WFlag.MODAL | WFlag.CLOSE | WFlag.MOVABLE)
        win.add(Label(8, 4, 72, 10, "Message:"))
        win.text = win.add(TextBox(80, 2, 8 * AWAY_MESSAGE_MAX + 24, 12, session.away_message))
        add_buttons(win, [("Set Away", self._away_message, GFlag.DEFAULT),
                          ("Cancel", closer, 0)])
        win.show(session)
        return win

    def _away_message(self, button):
        session, win = button.session, button.window
        text = clean_text(win.text.value).strip()[:AWAY_MESSAGE_MAX]
        win.close()
        self.presence.set_message(session, text)
        return None

    def open_settings(self, session, item=None):
        return self.admin.open_settings(session)

    def open_broadcast(self, session, item=None):
        return self.admin.open_broadcast(session)

    def broadcast(self, sender, text):
        """A message to everyone signed on (S.BROADCAST): the bottom row, yellow on red."""
        line = ("To all users:  " + clean_text(text).strip())[:BROADCAST_MAX]
        for s in self.online():
            s.send(S.BROADCAST, Writer().u8(BROADCAST_SECS).str(line))
        sender.log("broadcast: %s" % text)
        return len(self.online())

    def open_files(self, session, item=None):
        return self.files.open(session)

    def open_music(self, session, item=None):
        return self.music.open(session)

    def open_log(self, session, item=None):
        return self.logs.open(session)

    def open_internet(self, session, item=None):
        return self.internet.open(session)

    def open_gallery(self, session, item=None):
        return self.gallery.open(session)

    def open_bank(self, session, item=None):
        return self.bank.open(session)

    def open_bank_settings(self, session, item=None):
        return self.bank.open_settings(session)

    def status_changed(self, session):
        """Someone's status changed: their Status menu and dot, and everyone's Who's Online."""
        self.send_menu(session)
        self.presence.show_icon(session)
        self.refresh_who()
        self.chat.status_changed(session)         # ("deft (away)" in the room's list)
        self.live.update_all()                    # (an Offline member leaves the line)
        self.pages.refresh_icons()                # (an offline admin isn't paged:
        self.pages.check_waiting()                # the last one going Offline drops pages)

    def coming_soon(self, session, item):
        session.alert(item.label, "Coming soon.")

    def open_chat(self, session, item=None):
        return self.chat.open(session)

    def open_games(self, session, item=None):
        return self.server.games.open(session)

    def open_roles(self, session, item):
        return self.admin.open_roles(session)

    def open_users(self, session, item):
        return self.admin.open_users(session)

    def open_motd(self, session, item):
        return self.admin.open_motd(session)

    def open_tos(self, session, item):
        return self.admin.open_tos(session)

    def open_admin_messages(self, session, item):
        return self.pages.open_messages(session)

    def open_boards(self, session, item=None):
        self.live.boards_seen(session)            # (its badge: nothing new now)
        return self.boards.open(session)

    def open_voting(self, session, item=None):
        return self.polls.open(session)

    def open_news(self, session, item=None):
        return self.news.open(session)

    def open_mail(self, session, item):
        return self.mail.open_inbox(session)

    def page_admin(self, session, item):
        return self.pages.page_admin(session)

    GETTING_AROUND = [
        "The menu bar along the top of the screen takes you everywhere. Click a title to "
        "drop down its menu, then click an item.",
        "",
        "Areas: chat, private messages, games and the other parts of MegaNet. Members: who's "
        "online, finding people, your account. Help: this, and Page Admin to ask an admin "
        "for help.",
        "",
        "Window (at the right end of the bar) lists your open windows: pick one to bring it "
        "to the front. Close a window with the box in its title bar.",
        "",
        "In a window, TAB moves to the next box and RETURN presses the button with the "
        "heavy border.",
        "",
        "MegaNet > Exit signs off and goes back to BASIC.",
    ]

    def getting_around(self, session, item=None):
        win = Window.centred("Getting Around", 400, 128, win_id=WIN_HELP, minimize=False)
        win.add(TextView(8, 4, 384, 100, self.GETTING_AROUND))
        add_buttons(win, [("OK", closer, GFlag.DEFAULT)], centre=True)
        win.show(session)

    def about(self, session, item):
        session.alert("About MegaNet", "MegaNet: a graphical BBS for the MEGA65. Server %s, "
                      "protocol %d. Your client: %s. %d signed on." % (
                          server_version(), VERSION, client_version(session),
                          len(self.visible(session))))

    def open_who(self, session, item=None):
        win = Window("Who's Online", 632 - WIN_WHO_W - 8 - 2, 24, WIN_WHO_W, WIN_WHO_H,
                     win_id=WIN_WHO, on_close=self._who_closed)
        win.count = win.add(Label(8, 2, 284, 10, ""))
        win.people = win.add(ListBox(8, 14, 284, 100, on_select=self._who_pick))
        win.im = win.add(Button(8, 118, 136, 16, "Send Message...", on_click=self._who_im))
        win.sessions, win.picked, win.viewer = [], None, session
        self.who[session] = win
        self._fill_who(win, session, send=False)
        win.show(session)

    def _who_pick(self, listbox, index, double):
        win = listbox.window
        if listbox.selected is None or listbox.selected >= len(win.sessions):
            return None
        win.picked = win.sessions[listbox.selected]
        self._who_buttons(win)
        return self._who_im(win.im) if double and win.im.enabled else None

    def _who_buttons(self, win, send=True):
        """Send Message... needs someone picked who can be messaged; if a rule stops it
        (New Users, a role without im.send), the top line says why."""
        viewer = win.viewer
        why = self.ims.rule(viewer, None if win.picked is viewer else win.picked)
        win.im.enable(win.picked is not None and self.ims.problem(viewer, win.picked) is None)
        text = why or win.count_text
        if send:
            win.count.set_text(text)
        else:
            win.count.text = text

    def _who_im(self, button):
        win = button.window
        viewer, partner = win.session, win.picked
        problem = self.ims.problem(viewer, partner)
        if problem:
            return viewer.alert("Instant Message", problem)
        return self.ims.open(viewer, partner)

    def open_account(self, session, item=None):
        return self.account.open(session)

    # ---- User Search ----

    SEARCH_W, SEARCH_H = 480, 160

    def open_search(self, session, item=None):
        """User Search: names, (roles for admins,) when they were last seen (UTC: "Online now"
        while signed on and visible) and when they joined; Send Message... writes to the one
        picked (Private Messages)."""
        w, h = self.SEARCH_W, self.SEARCH_H
        win = Window.centred("User Search", w, h, win_id=WIN_SEARCH)
        win.add(Label(8, 4, 48, 10, "Name:"))
        win.find = win.add(TextBox(56, 2, 280, 12))
        win.add(Button(w - 96, 0, 88, 16, "Search", GFlag.DEFAULT, on_click=self._search))
        win.count = win.add(Label(8, 22, w - 16, 10, "Type part of a name, or nothing for everyone."))
        admin = is_admin(session)
        win.add(Label(8, 36, w - 16, 10, search_row("Name", "Role" if admin else "",
                                                     "Last seen (UTC)", "Joined")))
        win.results = win.add(ListBox(8, 48, w - 16, h - 72,
                                      on_select=lambda g, i, d: self._search_pick(win, i, d)))
        win.found = []
        win.message_b = win.add(Button(w - 152, h - 20, 144, 16, "Send Message...",
                                       GFlag.DISABLED, on_click=lambda b: self._search_mail(win)))
        win.show(session)

    def _search(self, button):
        win = button.window
        find = win.find.value.strip()
        online = {s.user.lower() for s in self.visible(button.session)}
        found = self.server.db.users(find)
        rows = []
        admin = is_admin(button.session)     # (roles: admins only, as in Who's Online)
        for u in found[:SEARCH_MAX]:
            joined = time.strftime("%Y-%m-%d", time.gmtime(u["created"]))
            seen = u["last_seen"] or u["last_login"]
            if u["name"].lower() in online:
                seen = "Online now"
            else:
                seen = time.strftime("%Y-%m-%d %H:%M", time.gmtime(seen)) if seen else "Never"
            rows.append(search_row(u["name"], (u["role"] or "-") if admin else "", seen, joined))
        win.found = [u["name"] for u in found[:SEARCH_MAX]]
        win.message_b.enable(False)
        if not found:
            win.count.set_text("Nobody matches \"%s\"." % find[:20])
        else:
            more = " (first %d)" % SEARCH_MAX if len(found) > SEARCH_MAX else ""
            win.count.set_text("%d found%s." % (len(found), more))
        win.results.set_rows(rows)

    def _search_pick(self, win, index, double):
        if index is None or index >= len(win.found):
            return None
        win.message_b.enable(True)
        if double:
            return self._search_mail(win)
        return None

    def _search_mail(self, win):
        """Send Message...: Private Messages' New Message, to the one picked."""
        i = win.results.selected
        if i is None or i >= len(win.found):
            return None
        return self.mail.compose(win.session, to=win.found[i])

    # ---- the welcome window ----

    WELCOME_W, WELCOME_H = 416, 146          # client area; the window is centred
    MOTD_VIEW = (8, 14, 400, 98)             # the message of the day's TextView in it
    VERSION_Y = 114                          # the server's version, centred under it

    @classmethod
    def motd_columns(cls):
        """Characters per line of the message of the day on the client (it wraps there)."""
        return TextView(*cls.MOTD_VIEW).columns()

    def welcome(self, session, motd=None):
        """The welcome window: the user's role, the message of the day in a read-only text
        view (one APPEND per line; the client wraps and scrolls), and OK. `motd` replaces the
        saved message (the editor's Preview)."""
        lines = self.server.db.motd() if motd is None else list(motd)
        # At sign-on (not the editor's Preview), closing it asks about new news (news.py).
        after = (lambda w: self.news.offer(session)) if motd is None else None
        win = Window.centred("Welcome, %s" % session.user, self.WELCOME_W, self.WELCOME_H,
                             flags=WFlag.CLOSE | WFlag.MOVABLE, win_id=WIN_WELCOME,
                             minimize=False, on_close=after)

        def ok(button):
            button.window.close()
            if after:
                after(button.window)
        win.add(Label(8, 2, 400, 10, "Message of the Day", GFlag.CENTRE))
        win.motd = win.add(TextView(*self.MOTD_VIEW, lines))
        win.version = win.add(Label(8, self.VERSION_Y, 400, 10, version_line(), GFlag.CENTRE))
        add_buttons(win, [("OK", ok, GFlag.DEFAULT)], centre=True)
        win.show(session)
        return win

    # ---- Who's Online ----

    def online(self):
        return [s for s in self.server.sessions if s.user is not None and not s.closed]

    def visible(self, viewer):
        """The signed-on users `viewer` may see (Offline ones only for admins)."""
        return [s for s in self.online() if Presence.visible(viewer, s)]

    def _fill_who(self, win, viewer, send=True):
        people = sorted(self.visible(viewer), key=lambda s: s.user.lower())
        win.sessions = people
        rows = [who_row(viewer, s) for s in people]
        win.count_text = "%d signed on" % len(people)
        if win.picked not in people:
            win.picked = None
        if send:
            win.people.set_rows(rows)
            if win.picked is not None:
                win.people.selected = people.index(win.picked)
                win.people.set_value(win.people.selected)
        else:
            win.people.rows = rows
        self._who_buttons(win, send)

    def refresh_who(self):
        for viewer, win in list(self.who.items()):
            self._fill_who(win, viewer)

    def im_rules_changed(self):
        """Who may message whom changed (System Settings, a role): Send buttons follow."""
        self.ims.settings_changed()
        for win in list(self.who.values()):
            if win.shown:
                self._who_buttons(win)

    def _who_closed(self, window):
        self.who.pop(window.session, None)

    # ---- keeping things in step ----

    def permissions_changed(self, session, old):
        """An admin changed the user's role or its permissions; `old` is (perms, role name)
        from before. Re-send the menu bar, and leave the areas they may no longer use."""
        self.chat.permissions_changed(session)
        self.admin.permissions_changed(session, old[0])
        self.pages.permissions_changed(session)
        self.mail.permissions_changed(session)
        self.boards.permissions_changed(session)
        self.polls.permissions_changed(session)
        self.news.permissions_changed(session)
        self.files.permissions_changed(session)
        self.music.permissions_changed(session)
        self.logs.permissions_changed(session)
        self.internet.permissions_changed(session)
        self.gallery.permissions_changed(session)
        self.bank.permissions_changed(session)
        self.new_users_changed()
        self.im_rules_changed()
        self.desktop.refresh(session)
        if (session.perms, session.role) == old:
            return
        self.send_menu(session)
        win = session.windows.get(WIN_WELCOME)
        if win is not None and hasattr(win, "role"):
            win.role.set_text("Role: %s" % (session.role or "none"))
        self.account.role_changed(session)
        if session.role != old[1]:
            self.refresh_who()

    def disconnected(self, session):
        if session.user_id is not None:          # (User Search's "Last seen")
            self.server.db.set_last_seen(session.user_id)
        self.chat.disconnected(session)
        self.admin.disconnected(session)
        self.mail.disconnected(session)
        self.boards.disconnected(session)
        self.polls.disconnected(session)
        self.news.disconnected(session)
        self.files.disconnected(session)
        self.music.disconnected(session)
        self.logs.disconnected(session)
        self.internet.disconnected(session)
        self.gallery.disconnected(session)
        self.bank.disconnected(session)
        self.ims.disconnected(session)
        self.pages.disconnected(session)
        self.who.pop(session, None)
        if session.user is not None:
            self.refresh_who()
            self.live.update_all()
