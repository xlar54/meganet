"""The text browser's insides (internet/web.py): fetching a page safely, and turning HTML into
lines of plain ASCII with numbered links. Standard library only, no JavaScript.

    page = fetch("example.com")           # (blocking: run it in a thread) -> Page
    page.paragraphs, page.links, page.title

Safety: only http and https, and never an address on a private network (the server's own
machine, the LAN, link-local...), redirects included: otherwise anyone could use the server to
reach the router's admin page. At most MAX_BYTES are read, with a TIMEOUT.
"""

import html.parser
import ipaddress
import re
import socket
import ssl
import textwrap
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from ..protocol import LINK_ON, LINK_OFF, BOLD_ON, BOLD_OFF, BUTTON_ON, BUTTON_OFF, BUTTON2_ON

TIMEOUT = 15                     # seconds for the whole request
MAX_BYTES = 1_000_000            # read at most this much of a page
USER_AGENT = "MegaNet-TextBrowser/0.1 (MEGA65)"
SEARCH_URL = "https://lite.duckduckgo.com/lite/?q=%s"     # words in the address box


class WebError(Exception):
    """Something the user is told: "Can't find example.invalid." and so on."""


class Page:
    def __init__(self, url, title, paragraphs, links, note=None, forms=None, images=None):
        self.url = url               # where it ended up (after redirects)
        self.title = title
        self.paragraphs = paragraphs # text lines, unwrapped; "" = a blank line
        self.links = links           # [(text, url)], link n shown as [n] (n from 1)
        self.note = note             # e.g. "Only the first 1,000,000 bytes."
        self.forms = forms or []     # [Form], form n shown as [Form n] (n from 1)
        self.images = images or []   # [(alt text, url)], picture n: [ Picture n ] (from 1)


# ---- forms ----

TEXT_INPUTS = {"text", "search", "email", "url", "tel", "number", "date", "time",
               "datetime-local", "month", "week", "color", "range"}


class Field:
    """One thing in a form. kind: "text", "password", "textarea", "select", "radio" (one per
    name: its buttons are the options), "checkbox", "hidden" or "submit" (a button: `label`
    on it, `name` / `value` sent when it's the one pressed)."""

    def __init__(self, kind, name, value="", label="", options=None, checked=False,
                 field_id=None):
        self.kind = kind
        self.name = name
        self.value = value           # text: the default; select / radio: the chosen value
        self.label = label           # what the user is shown (from <label>, placeholder...)
        self.options = options if options is not None else []   # select / radio: [(text, value)]
        self.checked = checked       # checkbox
        self.id = field_id


class Form:
    """A <form>: where it goes (action, GET or POST, its encoding) and its fields."""

    def __init__(self, action, method="get", enctype=""):
        self.action = action
        self.method = method
        self.enctype = enctype
        self.fields = []
        self.files = False           # it has a file upload (not supported: left out)

    def buttons(self):
        return [f for f in self.fields if f.kind == "submit"]

    def visible(self):
        return [f for f in self.fields if f.kind not in ("hidden", "submit")]

    def summary(self):
        """A few words for the list: its first box's label, or its button's."""
        for f in self.visible():
            if f.label:
                return f.label
        for f in self.buttons():
            if f.label:
                return f.label
        return "a form"

    def pairs(self, values=None, pressed=None):
        """What it sends: [(name, value)] in page order. values: {field index: what the
        user chose} (text for boxes, True / False for a check box, an option index for a
        drop-down or radio group); pressed: the submit field's index, if any."""
        values = values or {}
        out = []
        for i, f in enumerate(self.fields):
            if not f.name:
                continue
            v = values.get(i)
            if f.kind in ("text", "password", "textarea", "hidden"):
                out.append((f.name, f.value if v is None else v))
            elif f.kind == "checkbox":
                if f.checked if v is None else v:
                    out.append((f.name, f.value or "on"))
            elif f.kind in ("select", "radio"):
                if v is not None and 0 <= v < len(f.options):
                    out.append((f.name, f.options[v][1]))
                elif f.kind == "select" and f.options:
                    out.append((f.name, f.value if f.value is not None else f.options[0][1]))
                elif f.kind == "radio" and f.value is not None:
                    out.append((f.name, f.value))
            elif f.kind == "submit" and i == pressed:
                out.append((f.name, f.value))
        return out

    def request(self, values=None, pressed=None):
        """(url, body bytes or None, content type or None) for submitting it."""
        pairs = self.pairs(values, pressed)
        if self.method != "post":
            parts = urllib.parse.urlsplit(self.action)
            query = urllib.parse.urlencode(pairs)
            return urllib.parse.urlunsplit(parts._replace(query=query, fragment="")), None, None
        if self.enctype == "multipart/form-data":
            boundary = "----MegaNetForm%08x" % (abs(hash(tuple(pairs))) & 0xFFFFFFFF)
            body = b"".join(b'--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                            % (boundary.encode(), n.replace('"', "%22").encode("utf-8"),
                               v.encode("utf-8")) for n, v in pairs)
            body += b"--%s--\r\n" % boundary.encode()
            return self.action, body, "multipart/form-data; boundary=%s" % boundary
        return (self.action, urllib.parse.urlencode(pairs).encode("ascii"),
                "application/x-www-form-urlencoded")


# ---- addresses ----

def to_url(text):
    """What the user typed -> a URL: an address as it is (https:// added when there's no
    scheme), anything with spaces or without a dot a search."""
    text = text.strip()
    if not text:
        raise WebError("Type an address or something to search for.")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        return text
    if " " in text or "." not in text.split("/")[0]:
        return SEARCH_URL % urllib.parse.quote_plus(text)
    return "https://" + text


def check_url(url, resolve=socket.getaddrinfo):
    """Raise WebError unless `url` is http(s) to a host whose every address is public."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise WebError("Only http and https addresses can be opened.")
    host = parts.hostname
    if not host:
        raise WebError("That address has no host name.")
    try:
        infos = resolve(host, parts.port or (443 if parts.scheme == "https" else 80),
                        type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise WebError("Can't find %s." % host) from None
    for info in infos:
        addr = ipaddress.ip_address(info[4][0].split("%")[0])
        if not addr.is_global or addr.is_multicast:
            raise WebError("%s is on a private network: it can't be opened." % host)


_ssl = {"context": None}


def set_cafile(path):
    """Trust the certificates in `path` (a PEM file) for https (the server's --cafile), for
    a Python without a certificate list of its own."""
    _ssl["context"] = ssl.create_default_context(cafile=path)


def ssl_context():
    if _ssl["context"] is None:
        _ssl["context"] = ssl.create_default_context()
    return _ssl["context"]


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)                           # (a redirect to the LAN: refused too)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def unwrap_search_link(url):
    """DuckDuckGo's result links go through /l/?uddg=<the real one>: take the real one."""
    parts = urllib.parse.urlsplit(url)
    if parts.hostname and parts.hostname.endswith("duckduckgo.com") and parts.path == "/l/":
        real = urllib.parse.parse_qs(parts.query).get("uddg")
        if real:
            return real[0]
    return url


class Fetched:
    """What fetch_raw got: the final URL, the content type and charset, the bytes (at most
    MAX_BYTES), and a note if they were cut."""

    def __init__(self, url, ctype, charset, data, note):
        self.url, self.ctype, self.charset, self.data, self.note = url, ctype, charset, data, note

    def text(self):
        return self.data.decode(self.charset or sniff_charset(self.data) or "utf-8",
                                errors="replace")


def fetch_raw(url, accept="text/html, text/plain;q=0.9", resolve=socket.getaddrinfo,
              jar=None, body=None, body_type=None, max_bytes=None):
    """Fetch `url` (blocking), refusing private networks (check_url, redirects too). Raises
    WebError with a message for the user. jar: a http.cookiejar.CookieJar the site's
    cookies are kept in (one per browser window); body: POST these bytes (body_type).
    max_bytes: read at most that much (default MAX_BYTES; more is cut, and noted)."""
    limit = max_bytes or MAX_BYTES
    check_url(url, resolve)
    handlers = [_Redirects, urllib.request.HTTPSHandler(context=ssl_context())]
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    opener = urllib.request.build_opener(*handlers)
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if body is not None:
        headers["Content-Type"] = body_type or "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            final = resp.geturl()
            ctype = resp.headers.get_content_type()
            charset = resp.headers.get_content_charset()
            data = resp.read(limit + 1)
    except WebError:
        raise
    except urllib.error.HTTPError as e:
        raise WebError("The site answered %d %s." % (e.code, e.reason)) from None
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, WebError):
            raise reason from None
        if isinstance(reason, socket.timeout):
            raise WebError("The site took too long to answer.") from None
        if isinstance(reason, ssl.SSLCertVerificationError):
            if not ssl_context().cert_store_stats().get("x509_ca"):
                raise WebError("The server has no list of trusted certificates: start it "
                               "with --cafile.") from None
            raise WebError("The site's certificate can't be trusted.") from None
        raise WebError("Can't open that page: %s." % reason) from None
    except (socket.timeout, TimeoutError):
        raise WebError("The site took too long to answer.") from None
    except (OSError, ValueError) as e:
        raise WebError("Can't open that page: %s." % e) from None
    note = None
    if len(data) > limit:
        data = data[:limit]
        note = "(Only the first %d KB of this page.)" % (limit // 1000)
    return Fetched(final, ctype, charset, data, note)


def fetch(text_or_url, resolve=socket.getaddrinfo, jar=None, body=None, body_type=None):
    """Fetch and convert a page (blocking). Raises WebError with a message for the user.
    jar, body, body_type: as fetch_raw (cookies; a form's POST)."""
    url = text_or_url if body is not None else to_url(text_or_url)
    got = fetch_raw(url, resolve=resolve, jar=jar, body=body, body_type=body_type)
    if got.ctype not in ("text/html", "application/xhtml+xml", "text/plain"):
        raise WebError("That's a %s file: the text browser shows only web pages." % got.ctype)
    text = got.text()
    if got.ctype == "text/plain":
        lines = [ascii_text(line.rstrip()) for line in text.splitlines()]
        return Page(got.url, got.url, lines, [], got.note)
    return html_to_page(text, got.url, got.note)


def sniff_charset(data):
    m = re.search(rb"""<meta[^>]+charset\s*=\s*["']?([a-zA-Z0-9_-]+)""", data[:4096], re.I)
    if m:
        name = m.group(1).decode("ascii")
        try:
            "".encode(name)
            return name
        except LookupError:
            return None
    return None


# ---- text ----

ASCII = {"‘": "'", "’": "'", "‚": ",", "“": '"', "”": '"',
         "„": '"', "–": "-", "—": "--", "―": "--", "…": "...",
         " ": " ", "•": "*", "·": "*", "©": "(c)", "®": "(r)",
         "™": "(tm)", "×": "x", "«": "<<", "»": ">>", "€": "EUR",
         "£": "GBP", "°": " deg", "←": "<-", "→": "->", "½": "1/2",
         "¼": "1/4", "¾": "3/4", "ß": "ss", "æ": "ae", "Æ": "AE",
         "ø": "o", "Ø": "O", "′": "'", "″": '"', "​": ""}


def ascii_text(s):
    """Plain printable ASCII: curly quotes straight, accents off, the rest dropped."""
    out = []
    for ch in s:
        if " " <= ch <= "~":
            out.append(ch)
        elif ch in ASCII:
            out.append(ASCII[ch])
        elif ch == "\n":
            out.append("\n")             # (kept: <pre> needs it; elsewhere it's a space)
        elif ch.isspace():
            out.append(" ")
        else:
            base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
            out.append(base if base.isprintable() else "")
    return "".join(out)


CENTER = "\x0e"          # a paragraph's first character: centre its lines (wrap_links takes
                         # it off: never sent)
NBSP = "\x0f"            # a space wrapping mustn't break at (a button's): wrap_links makes it
                         # a space again, so it's never sent either
FORM_BUTTON = re.compile(r"\[ Form (\d+) \]")
PICTURE_BUTTON = re.compile(r"\[ Picture (\d+)(?:: .*)? \]")
PICTURE_ALT_MAX = 24             # a picture button's alt text (characters)
PICTURE_MIN = 32                 # pictures the page says are smaller (icons, spacers): no button


def picture_button(n, alt):
    """Picture n's button in the text, like a form's but white on green (BUTTON2_ON: forms
    are blue), clickable: the Web Browser fetches it, converts it and shows it over the
    whole screen."""
    alt = re.sub(r"\s+", " ", alt or "").strip()
    if len(alt) > PICTURE_ALT_MAX:
        alt = alt[:PICTURE_ALT_MAX - 3].rstrip() + "..."
    text = ("[ Picture %d: %s ]" % (n, alt) if alt else "[ Picture %d ]" % n)
    return (LINK_ON + BUTTON2_ON + BOLD_ON + text.replace(" ", NBSP) + BOLD_OFF + BUTTON_OFF +
            LINK_OFF)


def form_button(n):
    """Form n's button in the text: bold, white on light blue, never split by wrapping, and
    clickable like a link (it's inside one)."""
    text = ("[ Form %d ]" % n).replace(" ", NBSP)
    return LINK_ON + BUTTON_ON + BOLD_ON + text + BOLD_OFF + BUTTON_OFF + LINK_OFF


def old_client(line):
    """A line for clients before 2.6: bold text in capitals (upper_bold), buttons plain."""
    return (upper_bold(line).replace(BUTTON_ON, "").replace(BUTTON2_ON, "")
            .replace(BUTTON_OFF, ""))


BLOCK = {"p", "div", "br", "li", "tr", "table", "section", "article", "header", "footer",
         "nav", "ul", "ol", "dl", "dt", "dd", "blockquote", "pre", "hr", "form", "figure",
         "figcaption", "main", "aside", "address", "h1", "h2", "h3", "h4", "h5", "h6",
         "fieldset", "details", "summary", "center", "body", "html"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "source", "track", "wbr"}            # (no end tags)
SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "head", "object",
        "canvas", "select", "button", "textarea", "math", "nav"}


class _Text(html.parser.HTMLParser):
    """only_main: the page has a <main>: everything outside it (menus, sidebars, footers)
    is left out, reader-mode style."""

    def __init__(self, base, only_main=False):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.only_main = only_main
        self.main = 0                # <main> depth
        self.hide = None             # [tag, depth] of a hidden element being skipped
        self.paras = []
        self.cur = []
        self.skip = 0
        self.pre = 0
        self.title = None
        self.in_title = False
        self.links = []
        self.link = None             # [href, text parts] of the <a> being read
        self.lists = []              # "ul" / "ol" counters
        self.heading = None
        self.blocks = []             # [tag, centred?] of the block elements open
        self.images = []             # [(alt, url)]: the pictures with a button in the text

        # forms: read wherever they are, hidden parts too (a site's search box is often in
        # a role="search" part the text leaves out)
        self.forms = []
        self.form = None             # the <form> being read
        self.select = None           # the <select> field being read
        self.capture = None          # [what, its object, text parts]: a textarea, option, button
        self.label_stack = []        # [for id, text parts, fields started inside]
        self.labels = {}             # id -> its <label>'s text
        self.radio_ids = {}          # a radio button's id -> (its group, option index)
        self.since_field = []        # text since the form's last field (not in a <label>)

    # forms
    @staticmethod
    def _words(parts):
        return re.sub(r"\s+", " ", ascii_text("".join(parts))).strip().rstrip(":").strip()

    def _form_start(self, tag, a):
        if tag == "form":
            action = (a.get("action") or "").strip()
            self.form = None
            if action.lower().startswith("javascript:"):
                return                               # (a script's form: can't be sent)
            self.since_field = []
            self.form = Form(urllib.parse.urljoin(self.base, action),
                             (a.get("method") or "get").strip().lower(),
                             (a.get("enctype") or "").strip().lower())
            self.forms.append(self.form)
            return
        if tag == "label":
            self.label_stack.append([a.get("for"), [], []])
            return
        f = self.form
        if f is None:
            return
        name = a.get("name") or ""
        hint = a.get("aria-label") or a.get("placeholder") or a.get("title") or ""
        fld = None
        if tag == "input":
            kind = (a.get("type") or "text").strip().lower()
            if kind in TEXT_INPUTS or kind == "password":
                fld = Field("password" if kind == "password" else "text", name,
                            a.get("value") or "", hint, field_id=a.get("id"))
            elif kind == "hidden":
                fld = Field("hidden", name, a.get("value") or "")
            elif kind == "checkbox":
                fld = Field("checkbox", name, a.get("value") or "on", hint,
                            checked="checked" in a, field_id=a.get("id"))
            elif kind == "radio":
                group = next((x for x in f.fields if x.kind == "radio" and x.name == name), None)
                if group is None:
                    group = Field("radio", name, None)
                    f.fields.append(group)
                value = a.get("value") or "on"
                group.options.append([hint or value, value])
                if "checked" in a:
                    group.value = value
                where = (group, len(group.options) - 1)
                if a.get("id"):
                    self.radio_ids[a["id"]] = where
                if self.label_stack:
                    self.label_stack[-1][2].append(where)
                self.since_field = []
                return
            elif kind in ("submit", "image"):
                fld = Field("submit", name, a.get("value") or "",
                            a.get("value") or a.get("alt") or "Submit")
            elif kind == "file":
                f.files = True
        elif tag == "textarea":
            fld = Field("textarea", name, "", hint, field_id=a.get("id"))
            self.capture = ["textarea", fld, []]
        elif tag == "select":
            fld = Field("select", name, None, hint, field_id=a.get("id"))
            self.select = fld
        elif tag == "option" and self.select is not None:
            self._option_end()
            self.capture = ["option", (a.get("value"), "selected" in a), []]
        elif tag == "button" and (a.get("type") or "submit").strip().lower() == "submit":
            fld = Field("submit", name, a.get("value") or "", "")
            self.capture = ["button", fld, []]
        if fld is not None:
            if not fld.label and fld.kind != "submit":
                # no label: the words just before it ("Web search: [____]"), if any
                before = self._words(self.since_field)
                fld.guess = before[-24:].strip() if before else ""
            self.since_field = []
            f.fields.append(fld)
            if self.label_stack and fld.kind != "submit":
                self.label_stack[-1][2].append(fld)

    def _option_end(self):
        if self.capture is None or self.capture[0] != "option" or self.select is None:
            return
        (value, selected), parts = self.capture[1], self.capture[2]
        self.capture = None
        text = self._words(parts)
        value = text if value is None else value
        self.select.options.append([text or value, value])
        if selected:
            self.select.value = value

    def _form_end(self, tag):
        cap = self.capture
        if tag == "textarea" and cap and cap[0] == "textarea":
            cap[1].value = "".join(cap[2]).lstrip("\r\n")
            self.capture = None
        elif tag == "option":
            self._option_end()
        elif tag == "select":
            self._option_end()
            self.select = None
        elif tag == "button" and cap and cap[0] == "button":
            cap[1].label = self._words(cap[2]) or cap[1].value or "Submit"
            self.capture = None
        elif tag == "label" and self.label_stack:
            for_id, parts, inside = self.label_stack.pop()
            text = self._words(parts)
            if for_id:
                self.labels[for_id] = text
            elif text:
                for x in inside:
                    if isinstance(x, tuple):
                        x[0].options[x[1]][0] = text
                    elif not x.label or x.label == x.name:
                        x.label = text
        elif tag == "form":
            self.form = None

    def finish_forms(self):
        """After the page: <label for=...> texts onto their fields; a label for the rest."""
        self._option_end()
        for f in self.forms:
            for fld in f.fields:
                if fld.id and self.labels.get(fld.id):
                    fld.label = self.labels[fld.id]
                if not fld.label:
                    fld.label = getattr(fld, "guess", "") or (
                        fld.name.replace("_", " ").strip() if fld.name else "")
                fld.label = ascii_text(fld.label).strip()
        for rid, (group, i) in self.radio_ids.items():
            if self.labels.get(rid):
                group.options[i][0] = self.labels[rid]
        for f in self.forms:
            for fld in f.fields:
                fld.options = [(ascii_text(t), v) for t, v in fld.options]

    # paragraphs
    def flush(self, blank=False):
        line = "".join(self.cur).replace(LINK_ON + LINK_OFF, "")
        if not self.pre:
            line = re.sub(r"\s+", " ", line).strip()
        if self.heading in ("h1", "h2") and line:    # bold (in capitals for clients before
            line = BOLD_ON + line + BOLD_OFF         # 2.6: upper_bold)
        if re.match(r"^\s*(\*|\d+\.)\s*$", line):    # a bullet with nothing left after it
            line = ""
        if line and not self.pre and any(c for _, c in self.blocks):
            line = CENTER + line                     # (wrap_links centres its lines)
        if line:
            self.paras.append(line)
        if blank and self.paras and self.paras[-1] != "":
            self.paras.append("")
        self.cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self._form_start(tag, a)
        if tag == "title":
            self.in_title = True
            return
        if tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
        if tag == "main":
            self.main += 1
        if tag in SKIP:
            self.skip += 1
            return
        if self.hide is not None:                    # inside a hidden element: count its
            if tag == self.hide[0]:                  # own tag, to find where it ends
                self.hide[1] += 1
            return
        if tag not in VOID and ("hidden" in a or a.get("aria-hidden") == "true"
                                or a.get("role") in ("navigation", "search")):
            self.hide = [tag, 1]
            return
        if self.skip or (self.only_main and not self.main):
            return
        if tag in BLOCK:
            self.flush(blank=tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "table",
                                     "blockquote", "pre", "ul", "ol", "hr"))
            if tag not in VOID:
                style = re.sub(r"\s+", "", (a.get("style") or "").lower())
                self.blocks.append([tag, tag == "center" or
                                    (a.get("align") or "").lower() == "center" or
                                    "text-align:center" in style])
        if tag == "form" and self.form is not None:      # a button to fill it in (Fill In)
            self.cur.append(form_button(len(self.forms)) + " ")
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.heading = tag
        elif tag == "pre":
            self.pre += 1
        elif tag in ("ul", "ol"):
            self.lists.append(0 if tag == "ol" else None)
        elif tag == "li":
            depth = max(0, len(self.lists) - 1)
            if self.lists and self.lists[-1] is not None:
                self.lists[-1] += 1
                mark = "%d. " % self.lists[-1]
            else:
                mark = "* "
            self.cur.append("  " * depth + mark)
        elif tag == "hr":
            self.paras.append("-" * 20)
        elif tag in ("td", "th"):
            if self.cur and "".join(self.cur).strip():
                self.cur.append("  ")
        elif tag == "img":
            alt = ascii_text(a.get("alt") or "").strip()
            src = (a.get("src") or "").strip()
            if not src or src.startswith("data:"):      # (lazy loading: the real one here)
                src = (a.get("data-src") or a.get("data-original") or "").strip()
            sizes = [a.get(k) or "" for k in ("width", "height")]
            tiny = any(s.isdigit() and int(s) < PICTURE_MIN for s in sizes)
            url = urllib.parse.urljoin(self.base, src) if src else ""
            # (inside a link too, as most pictures are: a click finds the innermost marks,
            # the button's)
            if (url.startswith(("http://", "https://")) and not tiny
                    and not urllib.parse.urlparse(url).path.lower().endswith(".svg")):
                self.images.append((alt, url))           # a button: the browser shows it
                self.cur.append(picture_button(len(self.images), alt) + " ")
            elif alt:
                self.cur.append("[%s] " % alt)
        elif tag == "input":
            kind = (a.get("type") or "text").lower()
            if kind in ("submit", "button") and a.get("value"):
                self.cur.append("[%s]" % a["value"])
            elif kind in ("text", "search", "email", "url", "password"):
                self.cur.append("[______]")
        elif tag == "a":
            href = (a.get("href") or "").strip()
            if href and not href.startswith(("javascript:", "#", "mailto:", "tel:")):
                self.link = [unwrap_search_link(urllib.parse.urljoin(self.base, href)), []]
                self.cur.append(LINK_ON)             # (its text blue on the client)

    def handle_endtag(self, tag):
        self._form_end(tag)
        if tag == "title":
            self.in_title = False
            return
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.hide is not None:
            if tag == self.hide[0]:
                self.hide[1] -= 1
                if self.hide[1] == 0:
                    self.hide = None
            return
        if tag == "main":
            self.flush(blank=True)
            self.main = max(0, self.main - 1)
            return
        if self.skip or (self.only_main and not self.main):
            return
        if tag == "a" and self.link is not None:
            href, parts = self.link
            self.link = None
            text = re.sub(r"\s+", " ", "".join(parts)).strip()
            self.cur.append(LINK_OFF)
            if text:
                self.links.append((ascii_text(text), href))
                self.cur.append("[%d]" % len(self.links))
            return
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        if tag in BLOCK:
            self.flush(blank=tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "table",
                                     "blockquote", "pre", "ul", "ol"))
            if tag.startswith("h") and len(tag) == 2:
                self.heading = None
            for i in range(len(self.blocks) - 1, -1, -1):    # it, and any left open in it
                if self.blocks[i][0] == tag:
                    del self.blocks[i:]
                    break
        if tag == "pre":                             # (after its last line is flushed)
            self.pre = max(0, self.pre - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title = (self.title or "") + data
            return
        if self.capture is not None:                 # a textarea's text, an option, a button
            self.capture[2].append(data)
        if self.label_stack:
            self.label_stack[-1][1].append(data)
        elif self.form is not None and self.capture is None:
            self.since_field.append(data)
        if self.skip or self.hide is not None or (self.only_main and not self.main):
            return
        data = ascii_text(data)
        if self.pre:
            lines = data.split("\n")
            for i, line in enumerate(lines):
                if i:
                    self.flush()
                self.cur.append(line)
            return
        self.cur.append(data)
        if self.link is not None:
            self.link[1].append(data)


def html_to_page(text, url, note=None):
    p = _Text(url, only_main=re.search(r"<main[\s>]", text, re.I) is not None)
    try:
        p.feed(text)
        p.close()
    except Exception:                    # (html.parser is forgiving; a page mustn't crash us)
        pass
    p.flush()
    p.finish_forms()
    paras = []
    for line in p.paras:                 # no runs of blank lines, none at the ends
        if line == "" and (not paras or paras[-1] == ""):
            continue
        paras.append(line)
    while paras and paras[-1] == "":
        paras.pop()
    title = ascii_text(re.sub(r"\s+", " ", p.title or "")).strip() or url
    return Page(url, title, paras, p.links, note, p.forms, p.images)


def wrap_links(paragraphs, width):
    """wrap(), for text with links (LINK_ON ... LINK_OFF) and bold (BOLD_ON ... BOLD_OFF:
    headings) marked: one that goes on to the next line starts it again (the client starts
    each line plain), and the lines are two characters shorter to leave room for that (the
    client counts the marks when it wraps, so it never wraps these again). A paragraph that
    starts with CENTER has its lines centred (spaces in front)."""
    out = []
    for para in paragraphs:
        link = bold = False
        button = None                    # (the button mark open: BUTTON_ON or BUTTON2_ON)
        centre = para.startswith(CENTER)
        for line in wrap([para.lstrip(CENTER)], max(10, width - 3)):
            if line:
                line = ((LINK_ON if link else "") + (button or "") +
                        (BOLD_ON if bold else "") + line)
                if centre:
                    room = width - len(line)                 # (the marks count on the client)
                    line = " " * max(0, min(room, (width - len(plain(line))) // 2)) + line
            for ch in line:
                if ch in (LINK_ON, LINK_OFF):
                    link = ch == LINK_ON
                elif ch in (BOLD_ON, BOLD_OFF):
                    bold = ch == BOLD_ON
                elif ch in (BUTTON_ON, BUTTON2_ON, BUTTON_OFF):
                    button = None if ch == BUTTON_OFF else ch   # (which kind: it reopens)
            out.append(line.replace(NBSP, " "))
    return out


BOLD_SPAN = re.compile(BOLD_ON + "([^" + BOLD_OFF + "]*)(?:" + BOLD_OFF + "|$)")


def upper_bold(line):
    """A line for clients before 2.6, which don't draw bold: its bold text in capitals
    instead (as headings were before)."""
    return BOLD_SPAN.sub(lambda m: m.group(1).upper(), line)


LINK_NUMBER = re.compile(r"\[(\d+)\]")
NO_ROOM = (LINK_ON + LINK_OFF + BOLD_ON + BOLD_OFF + BUTTON_ON + BUTTON_OFF + BUTTON2_ON)  # marks the client
                                                                            # draws in no room


def link_at(lines, row, col):
    """What's on screen line `row` of `lines` at character cell `col` (as the client counts
    them: marks take no room): ("link", n) for link n (1, 2...), ("form", n) for form n's
    button, or None. A link's number is the "[n]" written after its end (html_to_page),
    found by reading on to the end of the link, over the next lines if it goes on."""
    if not 0 <= row < len(lines) or col < 0:
        return None
    line, on, cell, hit = lines[row], False, 0, None
    for i, ch in enumerate(line):
        if ch in NO_ROOM:
            on = {LINK_ON: True, LINK_OFF: False}.get(ch, on)
            continue
        if cell == col:
            hit = i if on else None
            break
        cell += 1
    if hit is None:
        return None
    text = line[line.rfind(LINK_ON, 0, hit) + 1:hit]         # (the link's text: its start)
    for r in range(row, min(len(lines), row + 20)):
        s = line[hit:] if r == row else lines[r]
        k = s.find(LINK_OFF)
        if k < 0:
            text += s
            continue
        m = FORM_BUTTON.fullmatch(plain(text + s[:k]))
        if m:
            return ("form", int(m.group(1)))
        m = PICTURE_BUTTON.fullmatch(plain(text + s[:k]))
        if m:
            return ("picture", int(m.group(1)))
        after = s[k + 1:] or (lines[r + 1] if r + 1 < len(lines) else "")
        m = LINK_NUMBER.match(after)
        return ("link", int(m.group(1))) if m else None
    return None


# https://..., www...., or a bare name.domain with a common ending (mega65.org,
# en.wikipedia.org/wiki/...): not every word with a dot in it (file.txt, e.g.)
URL_TLDS = ("com|org|net|io|edu|gov|info|dev|app|ai|me|tv|co|uk|us|ca|au|nz|de|nl|fr|it|"
            "es|se|no|dk|fi|ch|at|be|pl|cz|jp|ru|br|in")
URL_IN_TEXT = re.compile(r"(?:https?://|www\.)[^\s<>\"']+"
                         r"|\b(?:[a-z0-9-]+\.)+(?:%s)\b(?:/[^\s<>\"']*)?" % URL_TLDS, re.I)


def linkify(text):
    """Web addresses typed in text (a chat message: https://..., http://..., www....)
    marked as links (LINK_ON ... LINK_OFF): blue on the client, and clickable where the
    view's owner handles clicks (link_text_at). Punctuation just after one isn't part of it."""
    def mark(m):
        url = m.group(0)
        tail = ""
        while url and url[-1] in ".,;:!?)]}":
            tail = url[-1] + tail
            url = url[:-1]
        return LINK_ON + url + LINK_OFF + tail if url else m.group(0)
    return URL_IN_TEXT.sub(mark, text)


def _ends_in_link(line):
    return line.rfind(LINK_ON) > line.rfind(LINK_OFF)


def link_text_at(lines, row, col):
    """The whole text of the link on screen line `row` of `lines` at character cell `col`
    (marks take no room), read back and on over the lines it wraps across (wrap_links
    starts each one with LINK_ON again); None if that cell isn't a link's."""
    if not 0 <= row < len(lines) or col < 0:
        return None
    line, on, cell, hit = lines[row], False, 0, None
    for i, ch in enumerate(line):
        if ch in NO_ROOM:
            on = {LINK_ON: True, LINK_OFF: False}.get(ch, on)
            continue
        if cell == col:
            hit = i if on else None
            break
        cell += 1
    if hit is None:
        return None
    start = line.rfind(LINK_ON, 0, hit)
    text = line[start + 1:hit]
    r, cur = row, line
    while (r > 0 and not cur[:start].strip(" " + NO_ROOM) and _ends_in_link(lines[r - 1])):
        r -= 1                                   # (a continued link: its start further up)
        cur = lines[r]
        start = cur.rfind(LINK_ON)
        text = cur[start + 1:] + text
    s, r = line[hit:], row
    while True:
        k = s.find(LINK_OFF)
        if k >= 0:
            return plain(text + s[:k])
        text += s
        r += 1
        if r >= len(lines):
            return plain(text)
        s = lines[r]
        s = s[s.find(LINK_ON) + 1:] if LINK_ON in s else s


def plain(line):
    """A line without its marks: links, bold, buttons (for clients before LINKS_BUILD; the
    News Feeds' summaries)."""
    return "".join(ch for ch in line if ch not in NO_ROOM and ch != CENTER).replace(NBSP, " ")


def wrap(paragraphs, width):
    """Paragraphs -> screen lines of at most `width` characters (list items indented under
    their bullet)."""
    out = []
    for para in paragraphs:
        if para == "":
            out.append("")
            continue
        m = re.match(r"^(\s*(?:\* |\d+\. )?)", para)
        indent = " " * len(m.group(1)) if m and m.group(1).strip() else ""
        out.extend(textwrap.wrap(para, width, subsequent_indent=indent,
                                 break_long_words=True, break_on_hyphens=True) or [""])
    return out
