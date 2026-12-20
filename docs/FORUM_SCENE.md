# Forum Scene link

Read [Forum Scene](https://forumscene65.alwaysdata.net), the independent MEGA65 forum, from
MegaNet, in **Areas > Internet > Forum Scene**. The client is
`server-src/meganet/internet/forumapi.py` (standard library only, tested in
`tests/test_forumapi.py`); the window is `server-src/meganet/internet/forumscene.py` (tested in
`tests/test_forumscene.py`, with the API faked). It's a first version: keep it, change it or
redo it as you like.

## The window

- **Not linked yet**: a small window asks for the code the member creates on the forum (see
  *Linking a member* below), with Link and Cancel. Any case and separator are accepted
  (`k7qx 2m9p`).
- **Linked**: the boards on the left (Latest topics first, then each category and its boards,
  with their unread count), the topics of the board picked on the right, 20 a page (`< Newer`,
  `Older >`). `*` marks a topic with unread posts; `[pin]` and `[solved]` too.
- **Read** (or a double click) opens the topic in its own window, 10 posts a page (`< Prev`,
  `Next >`), wrapped to the window; **Unread** opens it at the first unread post. Closing it
  refreshes the topics (what was read is no longer marked).
- **Refresh** and **Unlink** (the forum forgets the token too) under the boards.
- Every call runs in the background (`asyncio.to_thread`): a slow forum never freezes the
  desktop. Errors go on the status line; a link the forum no longer knows is forgotten and the
  link window comes back.
- New permission `internet.forum` ("Read Forum Scene"), given out like `internet.use`.

## Setting it up (Sysop)

The forum's admin gives the Sysop a **server key**, privately, and lets only this server's IP
address in. In the settings table:

| Key | Value |
|---|---|
| `forum_api_url` | `https://forumscene65.alwaysdata.net/forum/` |
| `forum_api_key` | the server key |

`forumapi.client_from_db(db)` returns `None` until both are set.

## Linking a member

1. On the forum, in **My account > Linked apps**, the member clicks **Create a code**: 8 letters
   and digits like `K7QX-2M9P`, valid 10 minutes, usable once.
2. They type it into MegaNet. `api.pair(code, label)` trades it for a personal token and the
   member's forum name; `Links(db).save(user_id, token, name)` keeps them (table `forum_links`).
3. From then on every call passes the token. If one fails with `e.unlinked` (the member removed
   the access on the forum, changed their password, or was banned), `Links.forget()` it and
   ask them to link again.

Only the short-lived code crosses the MEGA65's link; the token never leaves this server, and
the forum keeps only a hash of it. The member's password is never asked.

## Calls

All blocking: run them with `loop.run_in_executor`, as the News Feeds do.

| Call | Gives |
|---|---|
| `pair(code, label)` | `(token, forum user name)` |
| `me(token)` | the forum's name, the member's name, `unread_topics` |
| `boards(token)` | categories and their boards, with `unread_topics` each |
| `topics(token, board=0, page=1)` | 20 topics a page, pinned first; `board=0`: latest active topics of the whole forum |
| `posts(token, topic, page=1, unread=False)` | 10 posts a page; `unread=True` opens at the first unread post. The page read is marked as read on the forum |
| `unlink(token)` | the forum forgets the token |

A post's `text` is plain UTF-8 text, lines not wrapped (wrap them to the window, and turn
them into the MEGA65's characters, as the Web Browser does):

- quotes are `> ` lines, after a `Name wrote:` line;
- lists are `- ` lines; links are `text <https://...>`;
- images are `[image]`, YouTube videos `[video: https://...]`, spoilers `(spoiler)`;
- code blocks (BASIC 65, assembly) are left exactly as written, indentation included;
- a post from a member the reader ignores comes as `(post from a member you ignore)`, with
  `"ignored": true`.

Errors raise `ForumError`: `code` is the forum's (`bad_code`, `bad_token`, `banned`,
`rate_limited`, `maintenance`, `disabled`, `not_found`, `bad_key`, `forbidden`) or `network` /
`bad_answer`, and `str(e)` is a message to show. A token may make 300 requests per 10 minutes.

## The API itself

`GET` or `POST https://<forum>/forum/index.php?r=api&a=<action>`, with the headers
`X-Api-Key: <server key>` and, except for `pair`, `Authorization: Bearer <token>`. Answers are
JSON; errors are `{"error": "<code>", "message": "<text>"}` with an HTTP status (400, 401, 403,
404, 405, 429, 503). The API only reads: no private messages, no account settings, nothing of
the admin side. Redirects are never followed.
