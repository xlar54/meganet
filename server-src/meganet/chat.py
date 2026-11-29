"""Areas > Chat Rooms (chat.use): rooms with everyone in them seeing every line, one room at
a time.

    2  = the room you are in (titled with its name): the topic, the conversation (TextView),
         who is here (a narrow list at the right, titled "+mod *mute ~away": "+" marks
         moderators and the Sysop (chat.moderate), "*" the muted, "~" anyone Away, in that
         order; sending a message brings them back to Available), a line to type ("/me
         waves" says "* deft waves"; "@deft" rings deft's doorbell if deft is in the room),
         Send,
         Rooms... (the close box leaves the room). Moderators (chat.moderate) also get a
         row of Kick, Mute / Unmute, Ban, Unban..., Karma +, Karma - (for the person picked
         in the list) under the conversation, and Topic (sets the line typed as the topic; nothing
         clears it). Picking a person shows a moderator their Karma Points.
    26 = Chat Rooms (what Areas > Chat Rooms opens, unless you're in a room): the listed
         rooms with how many are in each; Go; then under a line and "Create A Room", a Room
         name box, Private and Create Room (makes a member room: chat.rooms; or joins the
         room of that name, private ones too); moderators also Delete Room (under Go) and
         New Room (a permanent one)
    27 = Unban (moderators): a drop-down of who is banned from the room, Unban

Rooms:
- Permanent rooms are in the chat_rooms table; moderators make and delete them (the Lobby
  can't be deleted). A new database has the Lobby.
- Member rooms (chat.rooms) live only in memory and go when the last person leaves.
- Either kind can be private: not listed (except to moderators), joined by typing its name.
- Kick: out of the room (they may come back). Mute: no talking in that room until unmuted or
  they leave (moderators and the Sysop can't be muted). Ban: kicked and kept out until unbanned or the server restarts (a member room's
  bans go with it). Moderators can't do these to other moderators, unless they are an admin
  (admin.users) acting on a moderator who isn't. Each costs the user Karma Points (karma.py).
"""

import collections
import re
import time

from . import db as dbmod
from . import karma
from . import presence
from .bank import CHAT_MIN
from . import permissions as perms
from .protocol import (WFlag, GFlag, clean_text, CLIENT_MAX_H, STATUS_DOT, AWAY_DOT,
                       DOTS_BUILD, BOLD_BUILD, LINKS_BUILD, bold, unbold)
from .ui import (add_buttons, closer, confirm, Window, Button, Label, TextBox, ListBox,
                 TextView, CheckBox, DropDown, Group, AreaWindow, SCROLLBAR_W, CHAR_W)
from .internet import webtext

USE, MODERATE, ROOMS = "chat.use", "chat.moderate", perms.CHAT_ROOMS
WIN_ROOM = 2
WIN_ROOMS = 26
WIN_UNBAN = 27
WIN_DELETE_ROOM = 50             # "Delete the room X?" (ui.confirm)
TITLE = "Chat Rooms"
RATES_PER_DAY = 2                # Karma +/- one moderator may give one user a day
HISTORY = 20                     # messages a room keeps for whoever comes in next


def refuse(session, key):
    """An action the user's role doesn't allow (chat.use, or chat.moderate for moderators)."""
    session.warn("refused chat: no %s" % key)
    session.alert(TITLE, "Your account can't use the chat rooms." if key == USE
                  else "Only moderators can do that.")


def room_key(name):
    return name.strip().lower()


def check_room_name(name):
    if not 1 <= len(name) <= dbmod.ROOM_NAME_MAX:
        return "Room names are 1-%d characters." % dbmod.ROOM_NAME_MAX
    if not all(" " <= ch <= "~" for ch in name):
        return "Room names are plain letters, digits and punctuation."
    return None


class Room:
    def __init__(self, name, room_id=None, private=False, topic=""):
        self.name = name
        self.room_id = room_id           # chat_rooms id, or None: a member room
        self.private = private
        self.topic = topic
        self.windows = {}                # session -> RoomWindow
        self.muted = set()               # user ids

    @property
    def key(self):
        return room_key(self.name)

    @property
    def permanent(self):
        return self.room_id is not None


class Chat:
    def __init__(self, server):
        self.server = server
        self.rooms = {}                  # key -> Room with people in it, and member rooms
        self.where = {}                  # session -> Room
        self.lists = {}                  # session -> RoomList
        self.bans = {}                   # room key -> {user_id}
        self.history = {}                # room key -> its last HISTORY messages, (when, line)

    @property
    def db(self):
        return self.server.db

    # ---- rooms ----

    def find(self, name):
        """The Room called `name` (any case): active, or permanent from the database."""
        key = room_key(name)
        if key in self.rooms:
            return self.rooms[key]
        row = next((r for r in self.db.chat_rooms() if room_key(r["name"]) == key), None)
        if row is None:
            return None
        room = Room(row["name"], row["id"], bool(row["private"]), row["topic"])
        self.rooms[key] = room
        return room

    def all_rooms(self):
        """Every room: the permanent ones and the active member rooms, by name."""
        for row in self.db.chat_rooms():
            self.find(row["name"])
        return sorted(self.rooms.values(), key=lambda r: r.key)

    def _tidy(self, room):
        """A room nobody is in: a member room goes (with its bans), a permanent one is
        forgotten until it's next used (its bans and topic stay)."""
        if room.windows or self.rooms.get(room.key) is not room:
            return
        if not room.permanent:
            self.bans.pop(room.key, None)
            self.history.pop(room.key, None)     # (a permanent room's stays for the next)
        del self.rooms[room.key]

    def changed(self):
        """Who is where changed: every open room list follows."""
        for rl in list(self.lists.values()):
            rl.refresh()

    # ---- joining and leaving ----

    def open(self, session):
        """Areas > Chat Rooms: back to your room if you're in one, else the list of rooms to
        pick from (not straight into the Lobby)."""
        if not session.can(USE):
            return refuse(session, USE)
        room = self.where.get(session)
        if room is not None:
            return room.windows[session].show(keep=True)     # (the conversation so far too)
        return self.open_list(session)

    def join(self, session, name, private=False, create=False):
        """Into room `name`; with `create`, a member room is made if there's none. Returns a
        problem (str) or None."""
        if not session.can(USE):
            refuse(session, USE)
            return "You can't use the chat rooms."
        room = self.find(name)
        if room is None:
            if not create:
                return "There is no room called %s." % name
            if not session.can(ROOMS):
                return "There is no room called %s, and you can't make rooms." % name
            room = Room(name, private=private)
            self.rooms[room.key] = room
            session.log("made member room %s%s" % (name, " (private)" if private else ""))
        if session.user_id in self.bans.get(room.key, ()):
            self._tidy(room)
            return "You are banned from %s." % room.name
        old = self.where.get(session)
        if old is room:
            room.windows[session].show(keep=True)
            return None
        if old is not None:
            self.leave(session, closing=False)
        win = RoomWindow(self, room, session)
        room.windows[session] = win
        self.where[session] = room
        win.show()
        self.say(room, "* %s has entered the room" % session.user)
        self.refresh_people(room)
        self.changed()
        return None

    def leave(self, session, closing=True, quiet=False):
        """Out of their room (closing: their window too, if it's still open)."""
        room = self.where.pop(session, None)
        if room is None:
            return
        win = room.windows.pop(session, None)
        room.muted.discard(session.user_id)
        if closing and win is not None and win.win.shown:
            win.win.close()
        if not quiet:
            self.say(room, "* %s has left the room" % session.user)
        self.refresh_people(room)
        self._tidy(room)
        self.changed()

    def kick(self, session):
        """Out of the chat (they may no longer chat): windows close."""
        self.leave(session)
        rl = self.lists.pop(session, None)
        if rl is not None and rl.win.shown:
            rl.win.close()
        unban = session.windows.get(WIN_UNBAN)
        if unban is not None:
            unban.close()

    def permissions_changed(self, session):
        if not session.can(USE):
            return self.kick(session)
        room = self.where.get(session)
        if room is not None:                     # (the moderator buttons may come or go,
            room.windows[session].show(keep=True)
            self.refresh_people(room)            # and their "+" in everyone's list)
        rl = self.lists.get(session)
        if rl is not None and rl.win.shown:
            rl.show()
        return None

    def disconnected(self, session):
        self.leave(session, closing=False)
        self.lists.pop(session, None)

    # ---- talking ----

    def say(self, room, line, keep=False):
        """A line for everyone in the room, after a blank line (so each message stands apart;
        not before the first). keep: a message, kept in the room's history (comings and
        goings aren't) for whoever comes in next."""
        when = time.time()
        if keep:
            self.history.setdefault(room.key, collections.deque(maxlen=HISTORY)).append(
                (when, line))
        for w in room.windows.values():
            w.add_line(when, line)

    def mention(self, room, by, text):
        """@deft in a message rings deft's doorbell, if deft is in the room (session.ring:
        not while Away unless they said so, and once every few seconds at most)."""
        names = {m.lower() for m in re.findall(r"@([A-Za-z0-9_.-]+)", text)}
        names = {n.rstrip(".") for n in names}
        for s in list(room.windows):
            if s is not by and s.user.lower() in names:
                s.ring()

    def refresh_people(self, room):
        for w in room.windows.values():
            w.fill_people()

    @staticmethod
    def is_muted(room, session):
        """Muted in `room`: moderators and the Sysop never are (even if muted before)."""
        return session.user_id in room.muted and not session.can(MODERATE)

    def status_changed(self, session):
        """Someone went Away or came back: the "Here" list of their room says so."""
        for room in list(self.rooms.values()):
            if session in room.windows:
                self.refresh_people(room)

    # ---- the room list ----

    def open_list(self, session):
        if not session.can(USE):
            return refuse(session, USE)
        rl = self.lists.get(session) or RoomList(self, session)
        return rl.show()

    # ---- moderators ----

    @staticmethod
    def protected(actor, target):
        """True if `actor` may not kick, mute, ban or rate `target`."""
        if target is actor:
            return True
        if not target.can(MODERATE):
            return False
        return not (actor.can(perms.ADMIN_USERS) and not target.can(perms.ADMIN_USERS))


class RoomWindow:
    W, H = 624, 160
    H_MAX = CLIENT_MAX_H                 # (171: the moderators' window)
    VIEW_H = 112                         # the conversation and who's here
    LIST_W = 128                         # who's here: the marks (+ * ~) and a name, 16 in all
    MOD_ROW = 20                         # moderators: a row of buttons under the conversation
    VIEW_W = W - 8 - LIST_W - 16         # the conversation's width, and its characters a line
    COLS = (VIEW_W - TextView.PAD - SCROLLBAR_W) // CHAR_W   # (the server wraps its lines)

    def __init__(self, chat, room, session):
        self.chat = chat
        self.room = room
        self.session = session
        self.people = []                 # list row -> session
        self.picked = None               # the session picked in the list
        self.win = None
        self.entries = []                # (when, line): what its conversation shows

    @property
    def mod(self):
        return self.session.can(MODERATE)

    def show(self, keep=False):
        """Send the window: keep, with the conversation so far (after a permissions change);
        else new, starting with the room's last messages."""
        if not (keep and self.win is not None):
            self.entries = list(self.chat.history.get(self.room.key, ()))
        lines = self.conversation()
        room, mod = self.room, self.mod
        # moderators' extra row comes out of the conversation's height (the client's windows
        # are at most CLIENT_MAX_H high)
        view_h = self.VIEW_H - (self.MOD_ROW - (self.H_MAX - self.H) if mod else 0)
        h = self.H_MAX if mod else self.H
        win = Window.centred(room.name, self.W, h, flags=WFlag.CLOSE | WFlag.MOVABLE,
                             win_id=WIN_ROOM, on_close=self._closed)
        lx = self.W - 8 - self.LIST_W                # the people list, at the right
        self.topic = win.add(Label(8, 2, lx - 16, 10, self.topic_text()))
        win.add(Label(lx, 2, self.LIST_W, 10, self.legend()))         # (16: the list's width)
        self.view = win.add(TextView(8, 14, lx - 16, view_h, lines, at_end=True,
                                     on_select=self._link))
        # who's here, then Rooms... under it (the right column; the boxes below, by the line
        # you type in)
        self.list = win.add(ListBox(lx, 14, self.LIST_W, view_h - 18, self.people_rows(),
                                    on_select=self._pick))
        win.add(Button(self.W - 8 - 88, 14 + view_h - 16, 88, 16, "Rooms...",
                       on_click=self._rooms))
        self.on_person = []              # moderators' buttons for the person picked
        self.unban_button = None
        y = 14 + view_h + 2
        if mod:                          # a row of them under the conversation
            for i, (text, fn) in enumerate([("Kick", self._kick), ("Mute", self._mute),
                                            ("Ban", self._ban), ("Unban...", self._unban),
                                            ("Karma +", self._up), ("Karma -", self._down)]):
                b = win.add(Button(8 + i * 80, y, 76, 16, text, on_click=fn))
                if text == "Mute":
                    self.mute_button = b
                if text == "Unban...":
                    self.unban_button = b
                else:
                    self.on_person.append(b)
            win.add(Button(8 + 6 * 80, y, 76, 16, "Topic", on_click=self._topic))
            y += self.MOD_ROW
        # what you type: as wide as the conversation, Send at its right end
        view_w = lx - 16
        self.entry = win.add(TextBox(8, y + 2, view_w - 62, 12, flags=GFlag.LONG))
        win.add(Button(8 + view_w - 56, y, 56, 16, "Send", GFlag.DEFAULT, on_click=self._send))
        self.status = win.add(Label(8, y + 18, self.W - 8 - 136, 10, "You are in %s." % room.name))
        win.add(CheckBox(self.W - 8 - 120, y + 2, 120, 12, "Blank lines",
                         checked=self.session.chat_spaced, on_select=self._spaced))
        win.add(CheckBox(self.W - 8 - 120, y + 17, 120, 12, "Times (UTC)",
                         checked=self.session.chat_times, on_select=self._times))
        self.win = win
        self.buttons()
        win.show(self.session)
        self.entry.focus()               # type straight away
        return self

    def render(self, when, line):
        """A message's screen lines: "12/27 14:00 - xlar54: Hello all!" (UTC) with the Times
        box ticked; the names bold (protocol.bold) and web addresses links (blue, clickable:
        _link) for clients that draw them; wrapped here, to COLS, so the client's lines are
        the server's and a click's line and cell find the link."""
        build = self.session.build or 0
        if build < BOLD_BUILD:
            line = unbold(line)
        if build < LINKS_BUILD:
            line = webtext.plain(line)
        if self.session.chat_times:
            line = time.strftime("%m/%d %H:%M - ", time.gmtime(when)) + line
        return webtext.wrap_links([line], self.COLS) or [""]

    def _link(self, view, value, double):
        """A click on a link in the conversation (clients from 2.6: line * 128 + cell, the
        line counted from the first one the client holds): the Web Browser goes there."""
        lines = self.view.lines
        first = len(lines) - min(len(lines), TextView.CLIENT_LINES)
        url = webtext.link_text_at(lines, first + (value >> 7), value & 127)
        if url:
            return self.chat.server.screens.internet.browse(self.session, url)
        return None

    def _times(self, box, index, double):
        """Times (UTC) ticked or not: kept for them, and the conversation drawn again."""
        s = self.session
        if bool(index) == s.chat_times:
            return None
        s.chat_times = bool(index)
        self.chat.db.set_chat_times(s.user_id, s.chat_times)
        self.view.set_lines(self.conversation())
        return None

    def _spaced(self, box, index, double):
        """Blank lines ticked or not: kept for them, and the conversation drawn again."""
        s = self.session
        if bool(index) == s.chat_spaced:
            return None
        s.chat_spaced = bool(index)
        self.chat.db.set_chat_spaced(s.user_id, s.chat_spaced)
        self.view.set_lines(self.conversation())
        return None

    def conversation(self):
        """The lines its view shows: each entry, a blank line between them (Blank lines)."""
        out = []
        for when, line in self.entries:
            if out and self.session.chat_spaced:
                out.append("")
            out.extend(self.render(when, line))
        return out

    def add_line(self, when, line):
        self.entries.append((when, line))
        del self.entries[:-TextView.KEEP_LINES // 2]
        if self.session.chat_spaced and self.view.lines:
            self.view.append("")
        for part in self.render(when, line):
            self.view.append(part)

    def topic_text(self):
        return ("Topic: %s" % self.room.topic) if self.room.topic else (
            "%s%s" % (self.room.name, " (private)" if self.room.private else ""))

    @property
    def dots(self):
        """This client draws the status dots (else "~" marks the Away)."""
        return (self.session.build or 0) >= DOTS_BUILD

    def legend(self):
        return ("+mod *mute " + AWAY_DOT + "away") if self.dots else "+mod *mute ~away"

    def people_rows(self):
        """Each one: a green dot (Available) or a yellow one (Away), then "+" for moderators,
        "*" for the muted, the name. Clients without the dots get "~" for Away instead."""
        self.people = sorted(self.room.windows, key=lambda s: s.user.lower())
        rows = []
        for s in self.people:
            away = s.status == presence.AWAY
            mark = (AWAY_DOT if away else STATUS_DOT) if self.dots else ("~" if away else "")
            rows.append(("+" if s.can(MODERATE) else "") +
                        ("*" if self.chat.is_muted(self.room, s) else "") + mark + s.user)
        return rows

    def fill_people(self):
        self.list.set_rows(self.people_rows())
        if self.picked in self.people:
            self.list.selected = self.people.index(self.picked)
            self.list.set_value(self.list.selected)
        else:
            self.picked = None
        self.buttons()

    def buttons(self):
        """Grey out the moderator buttons that can't be used: nobody (or someone protected)
        picked, nobody banned."""
        t = self.picked
        ok = t is not None and t in self.room.windows and not self.chat.protected(self.session, t)
        for b in self.on_person:
            b.enable(ok)
        if ok and t.can(MODERATE):               # (moderators and the Sysop can't be muted)
            self.mute_button.enable(False)
        if self.unban_button is not None:
            self.unban_button.enable(bool(self.chat.bans.get(self.room.key)))

    def say(self, text):
        self.status.set_text(text)

    def _closed(self, window):
        if self.room.windows.get(self.session) is self:
            self.chat.leave(self.session, closing=False)

    def _ok(self, key=USE):
        if not self.session.can(key):
            refuse(self.session, key)
            if key == USE:
                self.chat.kick(self.session)
            return False
        return self.room.windows.get(self.session) is self

    # ---- everyone ----

    def _send(self, button):
        if not self._ok():
            return None
        text = clean_text(self.entry.value).strip()
        if not text:
            return None
        if self.chat.is_muted(self.room, self.session):
            return self.say("You are muted in this room.")
        self.entry.set_text("")
        if self.session.status == presence.AWAY:          # talking: they're back
            self.chat.server.screens.presence.set(self.session, presence.AVAILABLE)
        if text.lower().startswith("/me ") and text[4:].strip():   # an action: * deft waves
            line = "* %s %s" % (bold(self.session.user), webtext.linkify(text[4:].strip()))
        else:                                                      # (web addresses: links)
            line = "%s: %s" % (bold(self.session.user), webtext.linkify(text))
        self.chat.say(self.room, line, keep=True)
        self.chat.mention(self.room, self.session, text)
        s = self.session
        s.chat_lines += 1
        if s.chat_lines % karma.CHAT_LINES == 0:
            karma.earn(self.chat.server, s.user_id, "chat")
        if len(text) >= CHAT_MIN and text.lower() != s.last_chat:    # (the bank: a new line)
            self.chat.server.screens.bank.earn(s.user_id, "chat")
        s.last_chat = text.lower()
        return None

    def _pick(self, listbox, index, double):
        if not self._ok() or listbox.selected is None:
            return None
        self.picked = self.people[listbox.selected]
        self.buttons()
        if self.mod:
            u = self.chat.db.user(user_id=self.picked.user_id)
            muted = self.picked.user_id in self.room.muted
            self.mute_button.set_text("Unmute" if muted else "Mute")
            return self.say("%s: Karma Points %s.%s" % (u["name"], karma.describe(u["karma"]),
                                                         self.away_note(self.picked)))
        if self.picked.status == presence.AWAY:
            return self.say(self.away_note(self.picked).strip())
        return None

    @staticmethod
    def away_note(s):
        """ " deft is away: back at 6." (or "" when they're not Away)."""
        if s.status != presence.AWAY:
            return ""
        return " %s is away%s." % (s.user, (": " + s.away_message) if s.away_message else "")

    def _rooms(self, button):
        if self._ok():
            self.chat.open_list(self.session)

    def _leave(self, button):
        if self.room.windows.get(self.session) is self:
            self.chat.leave(self.session)

    # ---- moderators ----

    def _target(self):
        """The picked person, if a moderator may act on them; else says why."""
        if not self._ok(MODERATE):
            return None
        t = self.picked
        if t is None or t not in self.room.windows:
            self.say("Pick someone in the list first.")
            return None
        if self.chat.protected(self.session, t):
            self.say("You can't do that to %s." % ("yourself" if t is self.session else t.user))
            return None
        return t

    def _kick(self, button):
        t = self._target()
        if t is None:
            return None
        self.session.log("chat: kicked %s from %s" % (t.user, self.room.name))
        self.chat.leave(t, quiet=True)
        self.chat.say(self.room, "* %s was asked to leave by %s" % (t.user, self.session.user))
        t.alert(self.room.name, "%s removed you from %s." % (self.session.user, self.room.name))
        karma.lose(self.chat.server, t.user_id, "kicked from chat", by=self.session)
        return self.say("Kicked %s." % t.user)

    def _ban(self, button):
        t = self._target()
        if t is None:
            return None
        self.chat.bans.setdefault(self.room.key, set()).add(t.user_id)
        self.session.log("chat: banned %s from %s" % (t.user, self.room.name))
        self.chat.leave(t, quiet=True)
        self.chat.say(self.room, "* %s was banned from the room by %s" % (t.user,
                                                                         self.session.user))
        t.alert(self.room.name, "%s banned you from %s." % (self.session.user, self.room.name))
        karma.lose(self.chat.server, t.user_id, "banned from a chat room", by=self.session)
        return self.say("Banned %s." % t.user)

    def _mute(self, button):
        t = self._target()
        if t is None:
            return None
        if t.user_id not in self.room.muted and t.can(MODERATE):
            return self.say("Moderators can't be muted.")
        if t.user_id in self.room.muted:
            self.room.muted.discard(t.user_id)
            self.chat.say(self.room, "* %s may talk again" % t.user)
            self.mute_button.set_text("Mute")
        else:
            self.room.muted.add(t.user_id)
            self.chat.say(self.room, "* %s was muted by %s" % (t.user, self.session.user))
            self.mute_button.set_text("Unmute")
            karma.lose(self.chat.server, t.user_id, "muted in chat", by=self.session)
        self.session.log("chat: %s %s in %s" % (
            "muted" if t.user_id in self.room.muted else "unmuted", t.user, self.room.name))
        self.chat.refresh_people(self.room)
        return None

    def _rate(self, step):
        t = self._target()
        if t is None:
            return None
        db = self.chat.db
        if db.karma_given_since(t.user_id, self.session.user_id,
                                karma.day_start()) >= RATES_PER_DAY:
            return self.say("You have rated %s %d times today already." % (t.user,
                                                                          RATES_PER_DAY))
        got = karma.change(self.chat.server, t.user_id, step,
                           "moderator Karma %s" % ("+" if step > 0 else "-"), by=self.session)
        return self.say("%s: Karma Points %s." % (t.user, karma.describe(got[1])))

    def _up(self, button):
        return self._rate(karma.KARMA_STEP)

    def _down(self, button):
        return self._rate(-karma.KARMA_STEP)

    def _topic(self, button):
        if not self._ok(MODERATE):
            return None
        topic = clean_text(self.entry.value).strip()[:60]
        self.room.topic = topic
        if self.room.permanent:
            self.chat.db.set_chat_room_topic(self.room.room_id, topic)
        self.entry.set_text("")
        for w in self.room.windows.values():
            w.topic.set_text(w.topic_text())
        self.chat.say(self.room, "* %s %s" % (self.session.user, "set the topic: " + topic
                                              if topic else "cleared the topic"))
        self.session.log("chat: topic of %s: %r" % (self.room.name, topic))
        return None

    def _unban(self, button):
        if not self._ok(MODERATE):
            return None
        banned = sorted(self.chat.bans.get(self.room.key, ()))
        if not banned:
            return self.say("Nobody is banned from %s." % self.room.name)
        names = [self.chat.db.user(user_id=u)["name"] for u in banned][:DropDown.MAX_ROWS]
        win = Window.centred("Unban", 240, 56, flags=WFlag.MODAL | WFlag.CLOSE | WFlag.MOVABLE,
                             win_id=WIN_UNBAN)
        win.ids = banned
        win.add(Label(8, 4, 224, 10, "Let back into %s:" % self.room.name[:16]))
        win.who = win.add(DropDown(8, 18, 136, names, 0))
        add_buttons(win, [("Unban", self._unban_ok, GFlag.DEFAULT), ("Cancel", closer, 0)])
        win.show(self.session)
        return None

    def _unban_ok(self, button):
        win = button.window
        win.close()
        if not self._ok(MODERATE) or win.who.selected is None:
            return None
        uid = win.ids[win.who.selected]
        self.chat.bans.get(self.room.key, set()).discard(uid)
        self.chat.refresh_people(self.room)          # (Unban... greys out when none are left)
        name = self.chat.db.user(user_id=uid)["name"]
        self.session.log("chat: unbanned %s from %s" % (name, self.room.name))
        return self.say("%s may come back into %s." % (name, self.room.name))


class RoomList:
    W, H = 400, 160

    def __init__(self, chat, session):
        self.chat = chat
        self.session = session
        self.rooms = []
        self.picked = None               # room key
        self.win = None

    @property
    def mod(self):
        return self.session.can(MODERATE)

    def rows(self):
        mod = self.mod
        self.rooms = [r for r in self.chat.all_rooms() if mod or not r.private]
        out = []
        for r in self.rooms:
            kind = "private" if r.private else "" if r.permanent else "member"   # (one word fits)
            out.append(("%-18s %3d  %s" % (r.name[:18], len(r.windows), kind)).rstrip())
        return out

    def heading(self):
        people = sum(len(r.windows) for r in self.rooms)
        return "%d room%s, %d %s chatting." % (len(self.rooms), "" if len(self.rooms) == 1
                                               else "s", people,
                                               "person" if people == 1 else "people")

    def show(self, status=None):
        self.chat.lists[self.session] = self
        a = AreaWindow(TITLE, WIN_ROOMS, on_close=self._closed)
        rows = self.rows()
        self.head = a.heading(self.heading())
        self.list = a.list(rows, self._pick, columns="%-18s %3s  %s" % ("Room", "In", "Kind"))
        self.go_b = a.command("Go", self._go, default=True)
        a.section("Make A Room")                   # (anyone with chat.rooms makes one)
        self.name = a.field("Name:")
        # Create: makes a member room, or joins the room of that name if there is one (the
        # way into a private room, which isn't listed)
        self.private, _ = a.check_and_command("Private", "Create", self._go_named,
                                              needs=self.name)
        self.delete_b = None
        if self.mod:
            a.section("Admin Tools")
            new_b, self.delete_b = a.pair(("New", self._new, self.name),
                                          ("Delete", self._delete))
        self.status = a.status(status or "Pick a room and Go, or make one.")
        self.win = a.win
        self.buttons()
        a.win.show(self.session)
        return self

    def buttons(self):
        """Go needs a room picked; Delete Room a permanent one other than the Lobby."""
        room = next((r for r in self.rooms if r.key == self.picked), None)
        self.go_b.enable(room is not None)
        if self.delete_b is not None:
            self.delete_b.enable(room is not None and room.permanent
                                 and room.key != room_key(dbmod.LOBBY))

    def refresh(self):
        if self.win is None or not self.win.shown:
            return
        self.list.set_rows(self.rows())
        self.head.set_text(self.heading())
        keys = [r.key for r in self.rooms]
        if self.picked in keys:
            self.list.selected = keys.index(self.picked)
            self.list.set_value(self.list.selected)
        self.buttons()

    def say(self, text):
        self.status.set_text(text)

    def _closed(self, window):
        if self.chat.lists.get(self.session) is self:
            del self.chat.lists[self.session]

    def _ok(self, key=USE):
        if not self.session.can(key):
            refuse(self.session, key)
            return False
        return True

    def _pick(self, listbox, index, double):
        if not self._ok() or listbox.selected is None:
            return None
        self.picked = self.rooms[listbox.selected].key
        self.buttons()
        return self._go(None) if double else None

    def _go(self, button):
        if not self._ok():
            return None
        room = next((r for r in self.rooms if r.key == self.picked), None)
        if room is None:
            return self.say("Pick a room first.")
        return self._join(room.name)

    def _join(self, name, **kw):
        problem = self.chat.join(self.session, name, **kw)
        if problem:
            return self.say(problem)
        self.win.close()
        self._closed(self.win)
        return None

    def _typed(self):
        name = clean_text(self.name.value).strip()
        problem = check_room_name(name)
        if problem:
            self.say(problem)
            return None
        return name

    def _go_named(self, button):
        if not self._ok():
            return None
        name = self._typed()
        if name is None:
            return None
        return self._join(name, private=self.private.checked, create=True)

    def _new(self, button):
        if not self._ok(MODERATE):
            return None
        name = self._typed()
        if name is None:
            return None
        if self.chat.find(name) is not None:
            return self.say("There is already a room called %s." % name)
        room_id = self.chat.db.create_chat_room(name, self.private.checked)
        if room_id is None:
            return self.say("There is already a room called %s." % name)
        self.session.log("chat: new room %s%s" % (name, " (private)" if self.private.checked
                                                  else ""))
        self.picked = room_key(name)
        self.chat.changed()
        return self.say("Made %s." % name)

    def _delete(self, button):
        if not self._ok(MODERATE):
            return None
        room = next((r for r in self.rooms if r.key == self.picked), None)
        if room is None:
            return self.say("Pick a room first.")
        if not room.permanent:
            return self.say("%s goes by itself when everyone leaves." % room.name)
        if room.key == room_key(dbmod.LOBBY):
            return self.say("The %s stays." % dbmod.LOBBY)
        n = len(room.windows)
        confirm(self.session, "Delete Room", [
            "Delete the room %s?" % room.name,
            "%d %s in it now." % (n, "person is" if n == 1 else "people are") if n
            else "This can't be undone."], lambda: self._really_delete(room.key), WIN_DELETE_ROOM)
        return None

    def _really_delete(self, key):
        if not self._ok(MODERATE):
            return None
        room = self.chat.rooms.get(key)
        if room is None or not room.permanent:
            return self.say("That room is gone already.")
        self.chat.db.delete_chat_room(room.room_id)
        for s in list(room.windows):
            self.chat.leave(s, quiet=True)
            s.alert(room.name, "%s closed this room." % self.session.user)
        self.chat.rooms.pop(room.key, None)
        self.chat.bans.pop(room.key, None)
        self.session.log("chat: deleted room %s" % room.name)
        self.chat.changed()
        return self.say("Deleted %s." % room.name)
