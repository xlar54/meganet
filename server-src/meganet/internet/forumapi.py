"""A client for the Forum Scene API: read a MEGA65 forum (https://forumscene65.alwaysdata.net)
from MegaNet, as the member who linked their account. Standard library only. Blocking: run the
calls in a thread (loop.run_in_executor), as the News Feeds do.

    api = client_from_db(db)              # None until the Sysop has set the address and key
    token, name = api.pair("K7QX-2M9P", label="MegaNet: Bob")   # once, with the member's code
    links.save(user_id, token, name)
    data = api.topics(token)              # latest active topics, page 1

Linking: the member creates a one-time code in My account on the forum (8 letters and digits,
valid 10 minutes, usable once) and types it into MegaNet; pair() trades it for a personal
token. Only that short-lived code crosses the MEGA65's unencrypted link; the token stays on
this server, and the forum keeps only a hash of it. The member never gives their password, and
can remove the access from My account at any time (a new password or a ban removes it too).

Every call is made by this server only, over HTTPS, with the server key (X-Api-Key) the forum's
admin gave the Sysop; the forum also accepts only this server's IP address. A token can only
read: boards, topics and posts (already turned into plain text), and the unread count.

Settings (Admin, in the settings table): forum_api_url, the forum's address, for example
https://forumscene65.alwaysdata.net/forum/ ; forum_api_key, the server key.
"""

import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from .webtext import ssl_context

TIMEOUT = 15                      # seconds for the whole request
MAX_BYTES = 2_000_000             # an answer is never that big; more is refused
USER_AGENT = "MegaNet-ForumLink/1.0 (MEGA65)"
SETTING_URL = "forum_api_url"
SETTING_KEY = "forum_api_key"

LINKS_TABLE = """
CREATE TABLE IF NOT EXISTS forum_links (
    user_id   INTEGER PRIMARY KEY REFERENCES users(id),
    token     TEXT NOT NULL,
    forum_name TEXT NOT NULL,
    linked_at INTEGER NOT NULL
)"""


class ForumError(Exception):
    """The forum refused, or couldn't be reached. `code` is the forum's error code
    ("bad_code", "bad_token", "banned", "rate_limited", "maintenance", "disabled",
    "not_found"...) or "network" / "bad_answer"; str(e) is a message for the user."""

    def __init__(self, code, message, status=0):
        super().__init__(message)
        self.code, self.status = code, status

    @property
    def unlinked(self):
        """The link is gone (removed on the forum, new password, account deleted): forget it
        and ask the member to link again."""
        return self.code == "bad_token"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The API never redirects: following one could send the token somewhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ForumError("bad_answer", "The forum answered with a redirect.", code)


class ForumClient:
    def __init__(self, base_url, api_key, timeout=TIMEOUT, context=None):
        """base_url: the forum's folder, for example https://forumscene65.alwaysdata.net/forum/
        (index.php?r=api is added). api_key: the server key."""
        self.endpoint = base_url.rstrip("/") + "/index.php"
        self.api_key = api_key
        self.timeout = timeout
        self.context = context

    # ---- the calls ----

    def pair(self, code, label=""):
        """Trade a member's one-time code for a token: returns (token, forum user name).
        ForumError "bad_code" if it's wrong, used or expired."""
        data = self._call("pair", post={"code": code, "label": label[:60]})
        return data["token"], data["user"]["username"]

    def me(self, token):
        """{"forum": {"name", "url"}, "user": {"id", "username"}, "unread_topics": n}"""
        return self._call("me", token=token)

    def boards(self, token):
        """{"categories": [{"id", "title", "forums": [{"id", "title", "description", "topics",
        "posts", "locked", "unread_topics", "last_post_at"}]}]}"""
        return self._call("forums", token=token)

    def topics(self, token, board=0, page=1):
        """One page (20) of a board's topics, pinned first; board=0: the latest active topics
        of the whole forum. {"forum": {...} or None, "page", "pages", "topics": [{"id", "title",
        "forum_id", "forum", "author", "created_at", "replies", "pinned", "locked", "solved",
        "last_post_at", "last_author", "unread"}]}"""
        return self._call("topics", token=token, query={"forum": board, "page": page})

    def posts(self, token, topic, page=1, unread=False):
        """One page (10) of a topic's posts; unread=True: the page of the first unread one.
        The posts read are marked as read on the forum. {"topic": {"id", "title", "forum_id",
        "forum", "locked", "url"}, "page", "pages", "posts": [{"id", "author", "created_at",
        "edited_at", "solution", "ignored", "text"}]}. "text" is plain text (UTF-8): quotes as
        "> " lines, lists as "- ", links as "text <address>", [image], code as is; its lines
        aren't wrapped."""
        query = {"id": topic, "page": page}
        if unread:
            query["unread"] = 1
        return self._call("topic", token=token, query=query)

    def unlink(self, token):
        """The member unlinks from MegaNet: the forum forgets the token."""
        self._call("unlink", token=token, post={})

    # ---- the request ----

    def _call(self, action, token=None, query=None, post=None):
        params = {"r": "api", "a": action}
        params.update(query or {})
        url = self.endpoint + "?" + urllib.parse.urlencode(params)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json",
                   "X-Api-Key": self.api_key}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = None
        if post is not None:
            body = urllib.parse.urlencode(post).encode("ascii")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST" if post is not None else "GET")
        opener = urllib.request.build_opener(
            _NoRedirect, urllib.request.HTTPSHandler(context=self.context or ssl_context()))
        status = 0
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read(MAX_BYTES + 1)
        except ForumError:
            raise
        except urllib.error.HTTPError as e:              # the forum's errors are JSON too
            status, raw = e.code, e.read(MAX_BYTES + 1)
        except urllib.error.URLError as e:
            if isinstance(e.reason, ForumError):
                raise e.reason from None
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise ForumError("network", "The forum took too long to answer.") from None
            if isinstance(e.reason, ssl.SSLCertVerificationError):
                raise ForumError("network", "The forum's certificate can't be trusted.") from None
            raise ForumError("network", "Can't reach the forum: %s." % e.reason) from None
        except (socket.timeout, TimeoutError):
            raise ForumError("network", "The forum took too long to answer.") from None
        except OSError as e:
            raise ForumError("network", "Can't reach the forum: %s." % e) from None
        if len(raw) > MAX_BYTES:
            raise ForumError("bad_answer", "The forum's answer is too big.", status)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ForumError("bad_answer", "The forum's answer can't be read (%d)." % status,
                             status) from None
        if not isinstance(data, dict):
            raise ForumError("bad_answer", "The forum's answer can't be read.", status)
        if status != 200 or "error" in data:
            raise ForumError(str(data.get("error", "error")),
                             str(data.get("message", "The forum refused (%d)." % status)), status)
        return data


def client_from_db(db, **kwargs):
    """The client for the forum the Sysop set up, or None if the address or key is missing."""
    url, key = db.setting(SETTING_URL), db.setting(SETTING_KEY)
    if not url or not key:
        return None
    return ForumClient(url, key, **kwargs)


class Links:
    """Which MegaNet user is linked to which forum account (their token). One link per user."""

    def __init__(self, db):
        self.conn = db.conn
        with self.conn:
            self.conn.execute(LINKS_TABLE)

    def get(self, user_id):
        """(token, forum user name), or None."""
        row = self.conn.execute("SELECT token, forum_name FROM forum_links WHERE user_id = ?",
                                (user_id,)).fetchone()
        return (row["token"], row["forum_name"]) if row else None

    def save(self, user_id, token, forum_name):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO forum_links VALUES (?, ?, ?, ?)",
                              (user_id, token, forum_name, int(time.time())))

    def forget(self, user_id):
        with self.conn:
            self.conn.execute("DELETE FROM forum_links WHERE user_id = ?", (user_id,))
