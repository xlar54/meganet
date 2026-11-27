"""The GUI fonts (meganet/fonts): the files, S.FONT at sign-on, My Account > Font."""
import re
import os
import unittest

from meganet import fonts
from meganet.account import WIN_ACCOUNT
from meganet.protocol import Kind, MENU_MY_ACCOUNT
from tests.test_server import ServerTest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FilesTest(unittest.TestCase):
    def test_every_font_loads(self):
        self.assertEqual(len(fonts.DATA), len(fonts.FONTS))
        for data in fonts.DATA:
            self.assertEqual(len(data), fonts.FONT_BYTES)

    def test_classic_is_the_clients_own(self):
        """Classic must match client-src/lib/font8.asm: picking it puts the built-in one back."""
        built_in = []
        with open(os.path.join(ROOT, "client-src", "lib", "font8.asm"), encoding="latin-1") as f:
            for line in f:
                m = re.match(r"\s*\.byte\s+(.*?)\s*;", line)
                if m:
                    built_in += [int(v.strip().lstrip("$"), 16) for v in m.group(1).split(",")]
        self.assertEqual(fonts.DATA[0][:95 * 8], bytes(built_in[:95 * 8]))

    def test_parse_errors(self):
        with self.assertRaises(ValueError):
            fonts.parse("=A\n#\n")                          # the rest missing
        with self.assertRaises(ValueError):
            fonts.parse("=A\n#########\n")                  # 9 wide
        art = "\n".join("=%s\n#" % ("space" if c == 32 else chr(c)) for c in range(32, 127))
        data = fonts.parse(art)
        self.assertEqual(data[8:16], bytes([0x80, 0, 0, 0, 0, 0, 0, 0]))   # "!": one pixel


class SignOnTest(ServerTest):
    async def open_account(self, c):
        """My Account, with the names filled in (OK needs them)."""
        c.windows.pop(WIN_ACCOUNT, None)
        c.pick_id(MENU_MY_ACCOUNT)
        win = await c.wait_window("My Account")
        boxes = [gid for gid, g in win.gadgets.items() if g["kind"] == Kind.TEXTBOX]
        for gid, text in zip(boxes[:2], ("Bob", "Smith")):
            c.value(WIN_ACCOUNT, gid, text)
        return win

    @staticmethod
    def font_drop(win):
        """My Account's Font drop-down (after the birthdate's three and Look), or None."""
        dd = [gid for gid, g in win.gadgets.items() if g["kind"] == Kind.DROPDOWN]
        return dd[4] if len(dd) > 4 else None

    async def test_sent_at_sign_on_to_new_clients_only(self):
        a = await self.signed_on("alice", build=fonts.FONT_BUILD)
        self.assertEqual(a.fonts, [fonts.DATA[0]])         # Classic: the last user's may show
        b = await self.signed_on("bob", build=fonts.FONT_BUILD - 1)
        self.assertEqual(b.fonts, [])
        win = await self.open_account(b)
        self.assertIsNone(self.font_drop(win))
        self.assertNotIn("Font:", [g.get("text") for g in win.gadgets.values()])

    async def test_pick_sans(self):
        sans = fonts.NAMES.index("Sans")
        c = await self.signed_on("bob", build=fonts.FONT_BUILD)
        win = await self.open_account(c)
        drop = self.font_drop(win)
        self.assertEqual(win.gadgets[drop]["rows"], fonts.NAMES)
        self.assertEqual(win.gadgets[drop]["value"], 0)
        win.find("Font:")
        c.pick_dropdown(WIN_ACCOUNT, drop, sans)
        c.click_text(WIN_ACCOUNT, "OK")
        await c.wait_for(lambda: len(c.fonts) == 2, "S.FONT Sans")
        self.assertEqual(c.fonts[-1], fonts.DATA[sans])
        self.assertEqual(self.server.db.user("bob")["font"], sans)
        # OK with it unchanged sends nothing; it shows in My Account
        win = await self.open_account(c)
        self.assertEqual(win.gadgets[self.font_drop(win)]["value"], sans)
        c.click_text(WIN_ACCOUNT, "OK")
        await c.wait_for(lambda: WIN_ACCOUNT not in c.windows, "closed")
        self.assertEqual(len(c.fonts), 2)
        # and at the next sign-on
        c2 = await self.client("bob again")
        c2.send_hello(fonts.FONT_BUILD)
        await c2.wait_for(lambda: c2.hello, "HELLO")
        ok, msg = await self.login(c2, "bob", "secret")
        self.assertTrue(ok, msg)
        await c2.wait_for(lambda: c2.fonts, "S.FONT at sign-on")
        self.assertEqual(c2.fonts, [fonts.DATA[sans]])
