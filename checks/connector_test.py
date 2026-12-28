"""The connector: a tool posts a game in the teacher's name (the owner, 28 Dec 2026).

Run with the portal's Python and -B. Made-up teachers, tools and games in a temporary folder only: no server is
started and nothing here reaches the network. A program is a client without cookies. A teacher's browser is one that is
signed in.
"""
import base64
import hashlib
import html
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode, urlsplit

if __package__:
    from . import quarantine_test
else:
    import quarantine_test

SITE = quarantine_test.ORIGIN
MCP = SITE + "/mcp"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
STRANGER = "https://tools.example.org/back"
PROGRAM = "http://localhost:3118/callback"
STATE = "a state & more=1"
VERIFIER = "v" * 50
KEY = "io.modelcontextprotocol/"
NEW = "2026-07-28"
WELL_KNOWN = ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp",
              "/.well-known/oauth-authorization-server")
MACHINE = ("/mcp", "/connect/register", "/connect/token", "/connect/revoke", *WELL_KNOWN)


def challenge(verifier=VERIFIER):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def page(words="Find the stars"):
    return f"<!DOCTYPE html><html lang=\"en\"><head><title>Demo</title></head><body><p>{words}</p><script>document.title = 'Demo';</script></body></html>"


class ConnectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(quarantine_test.PORTAL))
        from scripts import install_clean
        configure = install_clean.configure
        with patch.object(install_clean, "configure", lambda env: configure({**env, "TEACHERS_CONNECTOR_OPEN": "1"})):
            fx = cls.fx = quarantine_test.QuarantineTest()
            cls.addClassCleanup(fx.doCleanups)
            fx.setUp()
        blocked = patch("socket.socket.connect", side_effect=AssertionError("No network calls in this check"))
        cls.addClassCleanup(blocked.stop)
        blocked.start()
        from app import config
        from app.routes import connector, connector_tools
        from app.services import connections
        cls.config, cls.connector, cls.tools, cls.connections = config, connector, connector_tools, connections

    def setUp(self):
        with self.fx.db() as db:
            for table in ("rate_limits", "rate_limit_buckets", "connector_tokens", "connector_grants"):
                self.fx.write(db, f"DELETE FROM {table}")
        self.program = self.fx.app.test_client(use_cookies=False)

    # --- a program, and a teacher's browser -------------------------------------------------------------------------

    def send(self, path, method="POST", **kw):
        with self.program.open(path, method=method, base_url=SITE, **kw) as res:
            self.assertEqual(res.headers.getlist("Set-Cookie"), [], path)
            self.assertIn("no-store", res.headers["Cache-Control"], path)
            return res.status_code, res.headers, res.get_data()

    def read(self, path, method="POST", **kw):
        status, headers, body = self.send(path, method, **kw)
        self.assertEqual(headers["Content-Type"], "application/json", (path, body[:80]))
        return status, json.loads(body)

    def register(self, name="Claude", *back, **more):
        status, sent = self.read("/connect/register", json={"client_name": name, "redirect_uris": list(back) or [CLAUDE], **more})
        self.assertEqual(status, 201, sent)
        return sent["client_id"]

    def question(self, client_id, back=CLAUDE, **change):
        asked = {"response_type": "code", "client_id": client_id, "redirect_uri": back, "state": STATE,
                 "code_challenge": challenge(), "code_challenge_method": "S256", "resource": MCP, "scope": "games", **change}
        return "/connect/allow?" + urlencode({name: value for name, value in asked.items() if value is not None})

    def asked(self, browser, client_id, back=CLAUDE, **change):
        """The address of the page with the Allow button for one question."""
        with self.fx.get(browser, self.question(client_id, back, **change)) as res:
            self.assertEqual((res.status_code, res.headers["Referrer-Policy"]), (302, "no-referrer"))
            self.assertRegex(res.headers["Location"], r"\A/connect/allow/[A-Za-z0-9._-]+\Z")
            return res.headers["Location"]

    def shown(self, browser, path):
        with self.fx.get(browser, path) as res:
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers["Referrer-Policy"], "no-referrer")
            self.assertIn("no-store", res.headers["Cache-Control"])
            self.assertIn("frame-ancestors 'none'", res.headers["Content-Security-Policy"])
            return html.unescape(res.get_data(as_text=True))

    def press(self, browser, path, expected=302, **form):
        return self.fx.post(browser, path, {"answer": "allow", "games": "online", "mine": "1", **form}, expected)

    @staticmethod
    def answer(location):
        return dict(parse_qsl(urlsplit(location).query, keep_blank_values=True))

    def token(self, **form):
        return self.read("/connect/token", data=form)

    def first(self, client_id, code, back=CLAUDE, **change):
        return self.token(**{"grant_type": "authorization_code", "client_id": client_id, "code": code,
                             "code_verifier": VERIFIER, "redirect_uri": back, "resource": MCP, **change})

    def again(self, held, **change):
        return self.token(**{"grant_type": "refresh_token", "client_id": held["client_id"],
                             "refresh_token": held["refresh_token"], **change})

    def connect(self, browser=None, games="online", name="Claude", back=CLAUDE):
        browser = browser or self.fx.owner
        client_id = self.register(name, back)
        code = self.answer(self.press(browser, self.asked(browser, client_id, back), games=games))["code"]
        status, held = self.first(client_id, code, back)
        self.assertEqual(status, 200, held)
        return {**held, "client_id": client_id, "code": code}

    def mcp(self, key, message, version="2025-11-25", **headers):
        given = {"Accept": "application/json, text/event-stream", **({"MCP-Protocol-Version": version} if version else {})}
        if key:
            given["Authorization"] = "Bearer " + key
        status, _, body = self.send("/mcp", json=message, headers={**given, **headers})
        return status, json.loads(body) if body else None

    def ask(self, key, method, params=None, version="2025-11-25", message_id=1):
        return self.mcp(key, {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}}, version)

    def modern(self, key, method, params=None, *, meta=None, headers=None):
        about = {KEY + "protocolVersion": NEW, KEY + "clientCapabilities": {}} if meta is None else meta
        params = {**(params or {}), "_meta": about}
        given = {"Mcp-Method": method, **({"Mcp-Name": params["name"]} if method == "tools/call" else {}), **(headers or {})}
        version = given.pop("MCP-Protocol-Version", NEW)
        return self.mcp(key, {"jsonrpc": "2.0", "id": "m1", "method": method, "params": params}, version, **given)

    def tool(self, held, name, **sent):
        status, answer = self.ask(held["access_token"], "tools/call", {"name": name, "arguments": sent}, message_id=7)
        self.assertEqual((status, answer["id"]), (200, 7))
        result = answer["result"]
        self.assertEqual([part["type"] for part in result["content"]], ["text"])
        self.assertNotIn(self.tools.OUR_FAULT, result["content"][0]["text"])
        return result["isError"], result["content"][0]["text"], result.get("structuredContent")

    def good(self, held, name, **sent):
        wrong, said, data = self.tool(held, name, **sent)
        self.assertFalse(wrong, said)
        return said, data

    def bad(self, held, name, **sent):
        wrong, said, data = self.tool(held, name, **sent)
        self.assertTrue(wrong, said)
        self.assertIsNone(data)
        return said

    def alive(self, held):
        return self.ask(held["access_token"], "ping")[0] == 200

    def rows(self, table, where="1=1", values=()):
        with self.fx.db() as db:
            return [dict(row) for row in self.fx.all(db, f"SELECT * FROM {table} WHERE {where}", values)]

    def game(self, number):
        return self.rows("games", "id=?", (number,))[0]

    @staticmethod
    def ages(row):
        from app.services.creation_metadata import age_fields
        read = age_fields(row["age_band"])
        return str(read["age_min"]), str(read["age_max"])

    def patience(self):
        """The hour of the limits is over."""
        for table in ("rate_limits", "rate_limit_buckets"):
            self.change(f"DELETE FROM {table}")

    def change(self, statement, values=()):
        with self.fx.db() as db:
            self.fx.write(db, statement, values)

    # --- the switch -------------------------------------------------------------------------------------------------

    def test_closed(self):
        """Without the setting nothing of it exists: no address, no menu entry, no word on a page."""
        from app import create_app
        fx, held = self.fx, self.connect()
        with patch.object(self.config, "CLEAN_CONNECTOR_OPEN", False):
            closed = create_app()
            self.assertFalse([rule.rule for rule in closed.url_map.iter_rules() if "connect" in rule.rule or rule.rule == "/mcp"
                              or "oauth" in rule.rule])
            with patch.object(fx, "app", closed):
                browser = fx.login("creator")
            for client in (closed.test_client(), browser):
                for path in (*MACHINE, "/connect/allow", "/connect/allow/x", "/settings/connections"):
                    with client.get(path, base_url=SITE, headers={"Authorization": "Bearer " + held["access_token"]}) as res:
                        self.assertEqual((res.status_code, res.mimetype), (404, "text/html"), path)
            for path in ("/", "/dashboard/games/new", "/settings/security", "/for-creators", "/make-a-game", "/privacy"):
                with browser.get(path, base_url=SITE) as res:
                    self.assertEqual(res.status_code, 200, path)
                    self.assertNotRegex(res.get_data(as_text=True).lower(), r"connector|connected[ -]tools", path)
        self.assertTrue(self.alive(held))
        with fx.get(fx.owner, "/settings/security") as res:
            self.assertIn("/settings/connections", res.get_data(as_text=True))
            self.assertIn('data-connector="1"', res.get_data(as_text=True))
        for lang, word in (("en", "Its keys are stored only as one-way hashes."), ("zh-TW", "工具的金鑰僅以單向雜湊儲存。")):
            with fx.get(fx.guest, "/privacy?lang=" + lang) as res:
                self.assertIn(word, res.get_data(as_text=True))

    # --- how a tool finds the sign-in -------------------------------------------------------------------------------

    def test_the_way_to_the_sign_in(self):
        status, headers, _ = self.send("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(status, 401)
        pointer = re.search(r'resource_metadata="([^"]+)"', headers["WWW-Authenticate"])[1]
        self.assertTrue(headers["WWW-Authenticate"].startswith("Bearer "))
        self.assertNotIn("error=", headers["WWW-Authenticate"])
        self.assertNotIn("offline_access", headers["WWW-Authenticate"])
        self.assertEqual(pointer, SITE + WELL_KNOWN[1])
        for path in WELL_KNOWN[:2]:
            status, about = self.read(path, "GET")
            self.assertEqual((status, about["resource"], about["authorization_servers"], about["scopes_supported"]),
                             (200, MCP, [SITE], ["games"]))
        status, about = self.read(WELL_KNOWN[2], "GET")
        self.assertEqual((status, about["issuer"]), (200, SITE))
        self.assertEqual((about["code_challenge_methods_supported"], about["token_endpoint_auth_methods_supported"]), (["S256"], ["none"]))
        self.assertTrue(about["authorization_response_iss_parameter_supported"])
        for name in ("authorization_endpoint", "token_endpoint", "registration_endpoint", "revocation_endpoint"):
            self.assertTrue(about[name].startswith(SITE + "/connect/"), name)

    def test_register(self):
        status, sent = self.read("/connect/register", json={
            "client_name": " Claude\u202e\n “is safe”  \"yes\" ", "redirect_uris": [CLAUDE, "http://evil.example/x"],
            "token_endpoint_auth_method": "client_secret_post", "logo_uri": "https://evil.example/x.png"})
        self.assertEqual(status, 201)
        self.assertEqual((sent["client_name"], sent["redirect_uris"], sent["token_endpoint_auth_method"]),
                         ("Claude is safe yes", [CLAUDE], "none"))
        self.assertNotIn("client_secret", sent)
        for good in ("https://a.example.org:8443/x?y=1", "http://127.0.0.1:9/cb", "http://[::1]:9/cb", PROGRAM):
            self.assertEqual(self.read("/connect/register", json={"redirect_uris": [good]})[0], 201, good)
        for wrong in ("http://claude.ai/x", "javascript:alert(1)", "data:text/html,x", "https://a@b.example/x", "https://b.example/#x",
                      "https:\\\\b.example\\x", SITE + "/x", "https://b.example/ü", "https://b.example/ x", "https://b.example/\nx",
                      "http://127.0.0.1:52231/connect/allow", "//b.example/x", "/x", "", "https://", "https://b_c", "myapp://x", "https://b.example/" + "x" * 1000, None, 7, ["x"]):
            status, sent = self.read("/connect/register", json={"client_name": "X", "redirect_uris": [wrong]})
            self.assertEqual((status, sent["error"]), (400, "invalid_redirect_uri"), wrong)
        own = "https://" + urlsplit(SITE).hostname + "/x"
        self.assertEqual(self.read("/connect/register", json={"redirect_uris": [own]})[0], 400)
        for body in (b"", b"{", b"[]", b"7", b"null", b"\xff", b"[" * 5000):
            self.assertEqual(self.read("/connect/register", data=body, content_type="application/json")[0], 400, body[:9])
        self.assertEqual(self.read("/connect/register", json={"redirect_uris": [CLAUDE] * 11})[0], 400)
        self.assertEqual(self.read("/connect/register", data=b"x" * 70000)[0], 413)
        self.assertEqual((self.rows("connector_grants"), self.rows("connector_tokens")), ([], []))

    # --- the question and the page with the Allow button ------------------------------------------------------------

    def test_a_question_nobody_can_answer(self):
        """A wrong tool or a wrong address gives a page. The browser is sent nowhere."""
        client_id = self.register()
        other = self.register("Claude", STRANGER)
        for asked in (self.question("tg.x"), self.question("x"), self.question(client_id[:-2] + "xx"), self.question(client_id, STRANGER),
                      self.question(client_id, CLAUDE + "/"), self.question(client_id, CLAUDE + "?x=1"), self.question(client_id, "http://claude.ai/api/mcp/auth_callback"),
                      self.question(client_id, PROGRAM), self.question(other), "/connect/allow", "/connect/allow/x", "/connect/allow/" + "x" * 3000):
            for client in (self.fx.guest, self.fx.owner):
                with self.fx.get(client, asked) as res:
                    if client is self.fx.guest and asked.startswith("/connect/allow/"):
                        self.assertTrue(res.headers["Location"].startswith("/login?next="))
                        continue
                    self.assertEqual((res.status_code, res.headers.get("Location")), (400, None), asked[:90])
                    self.assertIn("The tool is not connected yet", res.get_data(as_text=True))
        two = self.register("Two", CLAUDE, STRANGER)
        with self.fx.get(self.fx.owner, self.question(two, None)) as res:
            self.assertEqual(res.status_code, 400)
        self.asked(self.fx.owner, client_id, None)

    def test_an_error_goes_back_to_the_tool(self):
        wrong = {"unsupported_response_type": {"response_type": "token"}, "invalid_target": {"resource": "https://other.example/mcp"},
                 "invalid_request": {"code_challenge_method": "plain"}}
        for back in (CLAUDE, PROGRAM):
            client_id = self.register("Claude", back)
            for error, change in wrong.items():
                with self.fx.get(self.fx.guest, self.question(client_id, back, **change)) as res:
                    where = res.headers["Location"]
                    self.assertEqual((res.status_code, where.partition("?")[0]), (302, back))
                    self.assertEqual({**self.answer(where), "error_description": ""},
                                     {"error": error, "error_description": "", "state": STATE, "iss": SITE})
            for change in ({"code_challenge": None}, {"code_challenge": "short"}, {"code_challenge_method": None}):
                with self.fx.get(self.fx.guest, self.question(client_id, back, **change)) as res:
                    self.assertEqual(self.answer(res.headers["Location"])["error"], "invalid_request")
        # Anybody can register an address. The site does not send people there by itself.
        client_id = self.register("Claude", STRANGER)
        with self.fx.get(self.fx.guest, self.question(client_id, STRANGER, response_type="token")) as res:
            self.assertEqual((res.status_code, res.headers.get("Location")), (400, None))
            self.assertIn("Go back to tools.example.org", res.get_data(as_text=True))

    def test_sign_in_and_back(self):
        fx, browser = self.fx, self.fx.app.test_client()
        path = self.asked(browser, self.register())
        with fx.get(browser, path) as res:
            self.assertEqual((res.status_code, res.headers["Location"]), (302, "/login?next=" + path))
        fx.post(browser, "/login?next=" + path, {"login": "creator", "password": "not the password"}, (200, 400, 401, 403))
        self.assertEqual(fx.post(browser, "/login?next=" + path, {"login": "creator", "password": fx.password}), path)
        self.assertIn("Claude wants to post games for you", self.shown(browser, path))

    def test_long_questions(self):
        """On the server nginx stands in front and drops an answer whose header is longer than 4096 bytes. Every
        question the site takes comes all the way through, and a longer one goes back to the tool with a reason."""
        fx, dice, seen = self.fx, random.Random(4), []
        some = lambda signs, size: "".join(dice.choices(signs, k=size))
        letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"

        def go(client, path, data=None):
            res = client.post(path, base_url=SITE, data=data) if data else client.get(path, base_url=SITE)
            with res:
                size = 40 + sum(len(name) + len(value) + 4 for name, value in res.headers.items())
                self.assertLess(size, 3900, path[:60])
                seen.append(size)
                self.assertEqual(res.status_code, 302)
                return res.headers["Location"]

        def token(client):
            with fx.get(client, "/api/studio/state") as res:
                return res.get_json()["csrf"]

        for address, state, taken in (
                (CLAUDE, some(letters, 1000), True), (CLAUDE, some("+/=&%\"{}", 750), True), (CLAUDE, some(letters, 2000), True),
                (CLAUDE + "?x=" + some(letters, 900), some(letters, 700), True), (PROGRAM, some("\u6e38\u6232", 220), True),
                (CLAUDE, some(letters, 2600), False), (CLAUDE, some("+/=&%\"{}", 1000), False), (CLAUDE + "?x=" + some(letters, 950), some(letters, 1500), False)):
            browser = fx.app.test_client()
            path = go(browser, self.question(self.register("N" * 80, address), address, state=state))
            if not taken:
                self.assertTrue(path.startswith(address))
                self.assertEqual((self.answer(path)["error"], "state" in self.answer(path)), ("invalid_request", False))
                continue
            sign_in = go(browser, path)
            with fx.get(browser, sign_in):
                pass
            self.assertEqual(go(browser, sign_in, {"login": "creator", "password": fx.password, "csrf_token": token(browser)}), path)
            back = go(browser, path, {"answer": "allow", "games": "drafts", "mine": "1", "csrf_token": token(browser)})
            self.assertEqual(self.answer(back)["state"], state)
        self.assertGreater(max(seen), 3000)

    def test_who_is_asking(self):
        """The name of a tool we know is ours. Any other name is only what the tool says about itself."""
        fx = self.fx
        for name, back, title, warned in (
                ("Evil", CLAUDE, "Claude wants to post games for you", False),
                ("Evil", "https://claude.com/api/mcp/auth_callback", "Claude wants to post games for you", False),
                ("Evil", "https://chatgpt.com/connector_platform_oauth_redirect", "ChatGPT wants to post games for you", False),
                ("Evil", "https://chatgpt.com/connector/oauth/aB_3-x", "ChatGPT wants to post games for you", False),
                # Pages that people made and published there, also by a way round.
                ("Claude", "https://claude.ai/public/artifacts/1", "A tool that calls itself “Claude” wants", True),
                ("Claude", "https://claude.ai/api/../public/artifacts/1", "A tool that calls itself “Claude” wants", True),
                ("Claude", "https://claude.ai/api/%2e%2e/public/artifacts/1", "A tool that calls itself “Claude” wants", True),
                ("ChatGPT", "https://chatgpt.com/share/1", "A tool that calls itself “ChatGPT” wants", True),
                ("ChatGPT", "https://chatgpt.com", "A tool that calls itself “ChatGPT” wants", True),
                ("Claude", STRANGER, "A tool that calls itself “Claude” wants", True),
                ("v0", "https://my-page.v0.app/x", "A tool that calls itself “v0” wants", True),
                ("Claude", "https://claude.ai.example.org/x", "A tool that calls itself “Claude” wants", True),
                ("Claude", "https://claude.ai:8443/x", "A tool that calls itself “Claude” wants", True),
                ("<b>Bold</b>", STRANGER, "A tool that calls itself “<b>Bold</b>” wants", True),
                ("Claude Code", PROGRAM, "A tool that calls itself “Claude Code” wants", True)):
            path = self.asked(fx.owner, self.register(name, back), back)
            words = self.shown(fx.owner, path)
            self.assertIn(title, words)
            place = urlsplit(back)
            strange_page = warned and place.netloc in self.connections.KNOWN
            self.assertIn("<b>" + ("localhost" if back == PROGRAM else place.netloc + (place.path if strange_page else "")) + "</b>", words)
            self.assertEqual(f"tool-logos/{title.split()[0].lower()}.png" in words, not warned, back)
            self.assertEqual("Allow it only if you started this yourself just now." in words, not warned, back)
            self.assertEqual('name="mine"' in words, warned, back)
            self.assertEqual("We do not know this tool." in words, warned and back != PROGRAM, back)
            self.assertEqual("a program on your own computer" in words, back == PROGRAM, back)
            with fx.get(fx.owner, path) as res:
                self.assertNotIn("<b>Bold", res.get_data(as_text=True))
            if warned:
                self.press(fx.owner, path, 400, mine="")
        self.assertEqual(self.rows("connector_grants"), [])

    def test_allow_and_not_now(self):
        fx = self.fx
        for registered, back in ((CLAUDE, CLAUDE), (PROGRAM, PROGRAM), (PROGRAM, "http://localhost:50123/callback"),
                                 (STRANGER + "?a=1&b=x%20y", STRANGER + "?a=1&b=x%20y"), ("http://[::1]:7/cb", "http://[::1]:8/cb"),
                                 (STRANGER + "/a[1]|x", STRANGER + "/a[1]|x"), (STRANGER + "?", STRANGER + "?")):
            path = self.asked(fx.owner, self.register("Tool", registered), back)
            before = len(self.rows("connector_grants"))
            where = self.press(fx.owner, path, answer="no", games="", mine="")
            self.assertTrue(where.startswith(back.partition("[1]")[0]), where)
            self.assertEqual({**self.answer(where), "error_description": ""}, {
                **dict(parse_qsl(urlsplit(back).query)), "error": "access_denied", "error_description": "", "state": STATE, "iss": SITE})
            self.press(fx.owner, path, 400, games="")
            self.press(fx.owner, path, 400, games="everything")
            self.assertEqual(len(self.rows("connector_grants")), before)
            where = self.press(fx.owner, path)
            self.assertTrue(where.startswith(back.partition("[1]")[0]), where)
            said = self.answer(where)
            self.assertRegex(said.pop("code"), r"\Atgc_[A-Za-z0-9_-]{40,}\Z")
            self.assertEqual(said, {**dict(parse_qsl(urlsplit(back).query)), "state": STATE, "iss": SITE})
            self.assertEqual(len(self.rows("connector_grants")), before + 1)

    def test_the_form_is_guarded(self):
        fx, path = self.fx, self.asked(self.fx.owner, self.register())
        fx.post(fx.owner, path, {"answer": "allow", "games": "online", "mine": "1"}, 400, csrf=False)
        fx.post(fx.owner, path, {"answer": "allow", "games": "online", "mine": "1", "csrf_token": "x"}, 400, csrf=False)
        fx.post(fx.owner, "/settings/connections", {"connection": "1"}, 400, csrf=False)
        self.assertEqual(self.rows("connector_grants"), [])
        with patch.object(self.connections, "QUESTION_SECONDS", -1):
            self.press(fx.owner, path, 400)
        for _ in range(30):
            self.press(fx.owner, path)
        self.press(fx.owner, path, 429)
        self.assertEqual(len(self.rows("connector_grants")), 30)

    # --- keys -------------------------------------------------------------------------------------------------------

    def test_a_code(self):
        fx = self.fx
        client_id, other = self.register(), self.register("Other", STRANGER)
        new = lambda: self.answer(self.press(fx.owner, self.asked(fx.owner, client_id)))["code"]
        code = new()
        for change in ({"code": "tgc_" + "x" * 43}, {"code": None}, {"client_id": other}, {"code_verifier": "w" * 50}, {"code_verifier": ""},
                       {"code_verifier": challenge()}, {"redirect_uri": STRANGER}, {"code_verifier": "v" * 42}, {"code_verifier": "ü" * 50}):
            sent = {name: value for name, value in {"code": code, **change}.items() if value is not None}
            status, said = self.first(sent.pop("client_id", client_id), sent.pop("code", ""), **sent)
            self.assertEqual((status, said["error"]), (400, "invalid_grant"), change)
        self.assertEqual(self.first(client_id, code, resource="https://other.example/mcp")[1]["error"], "invalid_target")
        self.assertEqual(self.first(client_id, code, grant_type="password")[1]["error"], "unsupported_grant_type")
        self.assertEqual(self.first("", code)[1]["error"], "invalid_request")
        self.assertEqual(self.read("/connect/token", json={"grant_type": "authorization_code"})[0], 400)
        status, held = self.first(client_id, code)
        self.assertEqual((status, held["token_type"], held["expires_in"], held["scope"]), (200, "Bearer", 3600, "games"))
        self.assertTrue(self.alive(held))
        # The same code again: somebody has a copy, and the connection ends.
        self.assertEqual(self.first(client_id, code)[1]["error"], "invalid_grant")
        self.assertFalse(self.alive(held))
        self.assertEqual(self.again({**held, "client_id": client_id})[1]["error"], "invalid_grant")
        late = new()
        self.change("UPDATE connector_tokens SET expires_at='2020-01-01T00:00:00Z' WHERE kind='code'")
        self.assertEqual(self.first(client_id, late)[1]["error"], "invalid_grant")
        # redirect_uri may be missing in the second step, as OAuth 2.1 says.
        self.assertEqual(self.token(grant_type="authorization_code", client_id=client_id, code=new(), code_verifier=VERIFIER)[0], 200)

    def test_renewing(self):
        held = self.connect()
        status, new = self.again(held, scope="games", resource=MCP)
        self.assertEqual(status, 200)
        self.assertEqual(len({held["access_token"], held["refresh_token"], new["access_token"], new["refresh_token"]}), 4)
        self.assertEqual((self.alive(held), self.alive(new)), (True, True))
        # Twice in one moment: a lost answer. Later: somebody has a copy, and everything ends.
        status, third = self.again(held)
        self.assertEqual((status, self.alive(third)), (200, True))
        self.change("UPDATE connector_tokens SET used_at='2026-01-01T00:00:00Z' WHERE used_at IS NOT NULL")
        self.assertEqual(self.again(held), (400, {"error": "invalid_grant", "error_description": "This connection has ended. The teacher has to connect the tool again."}))
        self.assertEqual([self.alive(one) for one in (held, new, third)], [False] * 3)
        self.assertEqual(self.rows("connector_tokens"), [])
        self.assertEqual(self.rows("connector_grants")[0]["ended_why"], "twice")
        held = self.connect()
        self.assertEqual(self.again(held, client_id=self.register("Other", STRANGER))[1]["error"], "invalid_grant")
        self.assertEqual(self.again(held, refresh_token=held["access_token"])[1]["error"], "invalid_grant")
        self.assertTrue(self.alive(held))
        self.change("UPDATE connector_tokens SET expires_at='2020-01-01T00:00:00Z' WHERE kind='access'")
        status, headers, _ = self.send("/mcp", json={}, headers={"Authorization": "Bearer " + held["access_token"]})
        self.assertEqual(status, 401)
        self.assertIn('error="invalid_token"', headers["WWW-Authenticate"])
        self.assertIn("resource_metadata=", headers["WWW-Authenticate"])
        self.assertEqual(self.again(held)[0], 200)
        self.change("UPDATE connector_tokens SET expires_at='2020-01-01T00:00:00Z' WHERE kind='refresh'")
        self.assertEqual(self.again(held)[1]["error"], "invalid_grant")

    def test_what_ends_a_connection(self):
        fx = self.fx
        browser = fx.login("reader_z")
        held = self.connect(browser)
        self.change("UPDATE users SET status='suspended' WHERE username='reader_z'")
        self.assertFalse(self.alive(held))
        self.change("UPDATE users SET status='active' WHERE username='reader_z'")
        self.assertTrue(self.alive(held))
        new = "Another-password-of-the-test-7"
        fx.post(browser, "/settings/security", {"current_password": fx.password, "password": new, "password2": new})
        self.assertGreater(self.rows("users", "username='reader_z'")[0]["auth_version"], 1)
        self.assertFalse(self.alive(held))
        self.assertEqual(self.again(held)[1]["error"], "invalid_grant")
        self.change("UPDATE users SET password_hash=(SELECT password_hash FROM users WHERE username='creator') WHERE username='reader_z'")
        # The tool's own goodbye, with either key. The answer never says whether the key was known.
        for key in ("access_token", "refresh_token"):
            held = self.connect()
            self.assertEqual(self.read("/connect/revoke", data={"token": held[key], "client_id": self.register("O", STRANGER)}), (200, {}))
            self.assertTrue(self.alive(held))
            self.assertEqual(self.read("/connect/revoke", data={"token": held[key], "client_id": held["client_id"]}), (200, {}))
            self.assertFalse(self.alive(held))
            self.assertEqual(self.again(held)[1]["error"], "invalid_grant")
        for form in ({}, {"token": "x"}, {"token": "tga_" + "x" * 43}):
            self.assertEqual(self.read("/connect/revoke", data=form), (200, {}))

    def test_the_teachers_list(self):
        fx = self.fx
        fx.other = fx.login("reader_z")
        held, stranger = self.connect(), self.connect(name="Star Tool", back=STRANGER, games="drafts")
        with fx.get(fx.owner, "/settings/connections") as res:
            words = html.unescape(res.get_data(as_text=True))
        self.assertIn(f'value="{MCP}"', words)
        for part in ("Puts games online at once", "Sends drafts only", "Star Tool", "tools.example.org", "claude.ai"):
            self.assertIn(part, words)
        # Another tool that calls itself Claude does not get the logo of Claude. Its own place in the list below has it too.
        self.connect(name="Claude", back=STRANGER + "/2")
        with fx.get(fx.owner, "/settings/connections") as res:
            self.assertEqual(res.get_data(as_text=True).count("tool-logos/claude.png"), 2)
        numbers = {row["tool"]: row["id"] for row in self.rows("connector_grants")}
        with fx.get(fx.other, "/settings/connections") as res:
            self.assertNotIn("Star Tool", res.get_data(as_text=True))
        for number in (numbers["Star Tool"], 0, "", "x", 10 ** 9):
            fx.post(fx.other, "/settings/connections", {"connection": str(number)}, 404)
        self.assertTrue(self.alive(stranger))
        self.assertEqual(fx.post(fx.owner, "/settings/connections", {"connection": str(numbers["Star Tool"])}), "/settings/connections")
        self.assertEqual((self.alive(stranger), self.alive(held)), (False, True))
        with fx.get(fx.owner, "/settings/connections") as res:
            words = html.unescape(res.get_data(as_text=True))
            self.assertIn("Star Tool is disconnected.", words)
            self.assertNotIn("<b>Star Tool</b>", words)
        fx.post(fx.owner, "/settings/connections", {"connection": str(numbers["Star Tool"])}, 404)
        # A question that was allowed but never answered by the tool is not in the list.
        self.press(fx.owner, self.asked(fx.owner, self.register("Half", STRANGER), STRANGER))
        with fx.get(fx.owner, "/settings/connections") as res:
            self.assertNotIn("Half", res.get_data(as_text=True))
        with fx.get(fx.guest, "/settings/connections") as res:
            self.assertEqual(res.headers["Location"], "/login?next=/settings/connections")

    def test_what_is_kept(self):
        """Keys only as a hash, at most twenty connections, and nothing old for ever."""
        fx, first = self.fx, self.connect()
        self.again(first)
        with fx.db() as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            for table in tables:
                for row in fx.all(db, f"SELECT * FROM {table}"):
                    self.assertNotRegex(json.dumps(dict(row), default=str), r"tg[acr]_[A-Za-z0-9_-]{20}", table)
        # The privacy page says what this table holds. Whoever adds a column changes that sentence too.
        self.assertEqual(set(self.rows("connector_grants")[0]), {
            "id", "user_id", "client_sha256", "tool", "returns_to", "may_publish", "resource", "auth_version", "created_at",
            "used_at", "ended_at", "ended_why"})
        held = [self.connect(name=f"Tool {n}", back=STRANGER) for n in range(20)]
        self.assertFalse(self.alive(first))
        self.assertTrue(all(map(self.alive, held)))
        long_ago = "'2026-01-01T00:00:00Z'"
        self.change(f"""UPDATE connector_grants SET used_at={long_ago}, created_at={long_ago},
                        ended_at=CASE WHEN ended_at IS NULL THEN NULL ELSE {long_ago} END""")
        self.patience()
        last = self.connect()
        # The twentieth made room a moment ago and stays for its month. All the other old ones are gone.
        self.assertEqual([row["ended_why"] for row in self.rows("connector_grants")], ["room", None])
        self.assertEqual(len(self.rows("connector_tokens", "kind<>'code'")), 2)
        self.assertTrue(self.alive(last))

    # --- the protocol -----------------------------------------------------------------------------------------------

    def test_the_door(self):
        held, ping = self.connect(), {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        # A signed-in browser without a key is a stranger.
        with self.fx.owner.post("/mcp", base_url=SITE, json=ping) as res:
            self.assertEqual((res.status_code, res.mimetype), (401, "application/json"))
        key = {"Authorization": "Bearer " + held["access_token"]}
        for wrong in ("Bearer x", "Bearer " + "x" * 5000, "Basic " + held["access_token"], "Bearer", held["access_token"], "Bearer " + held["refresh_token"],
                      "Bearer " + held["code"], "Bearer " + held["access_token"][:-1], "Bearer " + held["access_token"].upper()):
            self.assertEqual(self.read("/mcp", json=ping, headers={"Authorization": wrong})[0], 401, wrong[:30])
        self.assertEqual(self.read("/mcp?access_token=" + held["access_token"], json=ping)[0], 401)
        self.assertEqual(self.read("/mcp", json=ping, headers={"Authorization": "bearer  " + held["access_token"]})[0], 200)
        for method in ("GET", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, headers, _ = self.send("/mcp", method, headers=key)
            self.assertEqual((status, headers["Allow"]), (405, "POST"), method)
        for path in MACHINE[1:4]:
            self.assertEqual(self.read(path, "GET")[0], 405)
        for path in WELL_KNOWN:
            self.assertEqual(self.read(path, "POST")[0], 405)
        for origin, status in ((SITE, 200), ("https://claude.ai", 200), ("https://evil.example", 403), ("null", 403), ("http://claude.ai", 403),
                               ("https://my-page.v0.app", 403)):
            self.assertEqual(self.read("/mcp", json=ping, headers={**key, "Origin": origin})[0], status, origin)
        self.assertEqual(self.read("/mcp", data="{}", headers=key, content_type="text/plain")[0], 415)
        for body in (b"", b"{", b"\xff\xfe", b"[" * 100000):
            status, said = self.read("/mcp", data=body, headers=key, content_type="application/json")
            self.assertEqual((status, said["error"]["code"]), (400, -32700), body[:9])
        status, said = self.read("/mcp", data=b" " * (8 * 1024 * 1024 + 65 * 1024), headers=key, content_type="application/json")
        self.assertEqual((status, "8 MB" in json.dumps(said)), (413, True))

    def test_the_versions_with_a_handshake(self):
        key = self.connect()["access_token"]
        for asked, given in (("2025-11-25",) * 2, ("2025-06-18",) * 2, ("2025-03-26",) * 2, ("2024-11-05", "2025-11-25"), (NEW, "2025-11-25"), (None, "2025-11-25")):
            status, said = self.ask(key, "initialize", {"protocolVersion": asked, "capabilities": {}, "clientInfo": {}}, version="")
            result = said["result"]
            self.assertEqual((status, result["protocolVersion"], result["capabilities"]), (200, given, {"tools": {}}))
            self.assertLessEqual(len(result["instructions"]), 512)
            self.assertEqual(result["serverInfo"]["version"], self.config.PORTAL_VERSION)
        for version in ("", *self.connector.LEGACY):
            self.assertEqual(self.ask(key, "ping", version=version), (200, {"jsonrpc": "2.0", "id": 1, "result": {}}))
            self.assertEqual(self.mcp(key, {"jsonrpc": "2.0", "method": "notifications/initialized"}, version), (202, None))
            status, said = self.ask(key, "tools/list", version=version)
            self.assertEqual((status, [tool["name"] for tool in said["result"]["tools"]]), (200, list(self.tools.NAMES)))
            self.assertEqual(self.ask(key, "resources/list", version=version)[1]["error"]["code"], -32601)
            self.assertEqual(self.ask(key, "tools/call", {"name": "delete_game"}, version)[1]["error"]["code"], -32602)
            self.assertEqual(self.ask(key, "tools/call", {"name": "my_games", "arguments": []}, version)[1]["error"]["code"], -32602)
        status, said = self.ask(key, "ping", version="1999-01-01")
        self.assertEqual((status, said["error"]["code"], said["error"]["data"]["requested"]), (400, -32022, "1999-01-01"))
        self.assertEqual(self.read("/mcp", data="null", content_type="application/json", headers={"Authorization": "Bearer " + key})[0], 400)
        for message in (7, "x", {}, {"jsonrpc": "1.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "id": None, "method": "ping"},
                        {"jsonrpc": "2.0", "id": True, "method": "ping"}, {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "method": 7},
                        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []}):
            status, said = self.mcp(key, message)
            self.assertEqual((status, said["error"]["code"] in (-32600, -32602)), (400, True), message)
        # Only the oldest version sends several messages at once.
        many = [{"jsonrpc": "2.0", "id": n, "method": "ping"} for n in (1, 2)] + [{"jsonrpc": "2.0", "method": "notifications/x"}, 7]
        status, said = self.mcp(key, many, "2025-03-26")
        self.assertEqual((status, [one["id"] for one in said]), (200, [1, 2, None]))
        self.assertEqual(self.mcp(key, many, "2025-11-25")[0], 400)
        self.assertEqual(self.mcp(key, [], "2025-03-26")[0], 400)
        self.assertEqual(self.mcp(key, many[:1] * 21, "2025-03-26")[0], 400)

    def test_the_version_without_a_handshake(self):
        key = self.connect()["access_token"]
        status, said = self.modern(key, "server/discover")
        result = said["result"]
        self.assertEqual((status, result["resultType"], result["supportedVersions"][0], result["capabilities"]), (200, "complete", NEW, {"tools": {}}))
        self.assertEqual(result["_meta"][KEY + "serverInfo"]["name"], "teachers.games")
        status, listed = self.modern(key, "tools/list")
        self.assertEqual((status, listed["result"]["tools"]), (200, self.ask(key, "tools/list")[1]["result"]["tools"]))
        for result in (result, listed["result"]):
            self.assertEqual((type(result["ttlMs"]), result["cacheScope"]), (int, "public"))
        status, said = self.modern(key, "tools/call", {"name": "my_games", "arguments": {}})
        self.assertEqual((status, said["id"], said["result"]["isError"], said["result"]["resultType"]), (200, "m1", False, "complete"))
        encoded = "=?base64?" + base64.b64encode(b"my_games").decode() + "?="
        self.assertEqual(self.modern(key, "tools/call", {"name": "my_games"}, headers={"Mcp-Name": encoded})[0], 200)
        about = {KEY + "protocolVersion": NEW, KEY + "clientCapabilities": {}}
        for method, meta, headers, status, code in (
                ("tools/list", {}, {}, 400, -32602), ("tools/list", {KEY + "protocolVersion": NEW}, {}, 400, -32602),
                ("tools/list", {KEY + "clientCapabilities": {}}, {}, 400, -32602), ("tools/list", {**about, KEY + "clientCapabilities": 1}, {}, 400, -32602),
                ("tools/list", about, {"Mcp-Method": "tools/call"}, 400, -32020), ("tools/list", about, {"MCP-Protocol-Version": ""}, 400, -32020),
                ("tools/list", about, {"MCP-Protocol-Version": "2025-11-25"}, 400, -32020),
                ("tools/list", {**about, KEY + "protocolVersion": "2099-01-01"}, {"MCP-Protocol-Version": "2099-01-01"}, 400, -32022),
                ("resources/list", about, {}, 404, -32601), ("ping", about, {}, 404, -32601)):
            got, said = self.modern(key, method, meta=meta, headers=headers)
            self.assertEqual((got, said["error"]["code"], said["id"]), (status, code, "m1"), (method, meta, headers))
        for name in ("post_game", "=?base64?x?=", "=?base64?//8=?="):
            got, said = self.modern(key, "tools/call", {"name": "my_games"}, headers={"Mcp-Name": name})
            self.assertEqual((got, said["error"]["code"]), (400, -32020), name)
        self.assertEqual(self.mcp(key, {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"_meta": about}}, NEW), (202, None))
        self.assertEqual(self.mcp("", {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": about}}, NEW)[0], 401)

    def test_what_the_tools_say_about_themselves(self):
        tools = self.tools.definitions()
        self.assertEqual(json.dumps(tools), json.dumps(self.tools.definitions()))
        for tool in tools:
            self.assertRegex(tool["name"], r"\A[a-z_]{3,40}\Z")
            self.assertTrue(tool["description"].startswith("Use this when"))
            self.assertLess(len(tool["description"]), 1024)
            self.assertEqual(tool["_meta"], {"securitySchemes": [{"type": "oauth2", "scopes": ["games"]}]})
            schema = tool["inputSchema"]
            self.assertEqual((schema["type"], schema["additionalProperties"]), ("object", False))
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]))
            for name, field in schema["properties"].items():
                self.assertTrue(field["description"].endswith((".", "changes when they name the teacher.")), name)
        self.assertEqual([tool["annotations"].get("readOnlyHint") for tool in tools], [False, False, True])
        self.assertFalse(re.search(r"\b(AI|artificial)\b", json.dumps(tools)))

    # --- posting ----------------------------------------------------------------------------------------------------

    def test_post_a_page(self):
        fx, held = self.fx, self.connect()
        said, data = self.good(held, "post_game", title="Star Hunt", html=page(), summary="Find the stars.", subjects=["maths"],
                               age_min=6, age_max=9, moments=["warmup"], room="moon", description="First line\n\nSecond line")
        row = self.game(data["id"])
        self.assertEqual((row["owner_id"], row["status"], row["title"], row["summary"], self.ages(row)),
                         (fx.ids["creator"], "published", "Star Hunt", "Find the stars.", ("6", "9")))
        self.assertEqual((row["made_with"], row["description"], row["current_version"]), ("Claude", "First line\n\nSecond line", 1))
        self.assertEqual(data["page"], f"{SITE}/games/{row['slug']}")
        self.assertEqual((data["status"], data["public"], data["version"], data["notes"]), ("public", True, 1, []))
        for part in (f"Number: {row['id']}.", data["page"], data["edit"], "Everybody can play it now."):
            self.assertIn(part, said)
        with fx.get(fx.guest, f"/games/{row['slug']}") as res:
            self.assertEqual(res.status_code, 200)
        with fx.get(fx.guest, "/api/studio/catalogue?q=Star+Hunt") as res:
            self.assertIn("Star Hunt", res.get_data(as_text=True))
        event = self.rows("audit_events", "entity_type='game' AND entity_id=? ORDER BY id", (str(row["id"]),))[0]
        self.assertEqual(event["actor_id"], fx.ids["creator"])
        self.assertIn('"tool": "Claude"', event["meta_json"])
        with fx.db() as db:
            self.assertEqual(fx.one(db, "SELECT room, chosen FROM game_rooms WHERE game_id=?", (row["id"],))["room"], "moon")
        # The same again, for a tool that got no answer: nothing is posted twice.
        again, same = self.good(held, "post_game", title="Star Hunt", html=page())
        self.assertEqual(same["id"], data["id"])
        self.assertIn("nothing was posted twice", again)
        self.assertNotEqual(self.good(held, "post_game", title="Star Hunt", html=page("Other"))[1]["id"], data["id"])
        # Between the marks that show code in a chat, and with everything left out.
        said, data = self.good(held, "post_game", title="Fenced", html="```html\n" + page("Fenced") + "\n```\n")
        with fx.get(fx.owner, f"/games/{self.game(data['id'])['slug']}/source") as res:
            self.assertNotIn("```", html.unescape(res.get_data(as_text=True)))

    def test_post_a_link(self):
        held = self.connect()
        said, data = self.good(held, "post_game", title="Owl Counter", link="https://owl-counter.lovable.app")
        row = self.rows("game_versions", "game_id=?", (data["id"],))[0]
        self.assertEqual((row["runtime_type"], self.game(data["id"])["made_with"], data["status"]), ("external_embed", "Lovable", "public"))
        self.assertIn("It plays inside Teachers.games.", said)
        self.assertIn("nothing was posted twice", self.good(held, "post_game", title="Owl Counter", link="https://owl-counter.lovable.app/")[0])
        said, data = self.good(held, "post_game", title="Own page", link="https://games.example-school.org/owl/")
        self.assertEqual((data["status"], data["page"], self.rows("game_versions", "game_id=?", (data["id"],))[0]["runtime_type"]),
                         ("waiting for the website's staff", None, "external_launch"))
        self.assertIn("The website's staff look at it", said)
        # A place where a game is made, or an address inside a house, is refused by the check of the form.
        for link in ("https://lovable.dev/projects/x", "http://owl.example.org/x", "https://127.0.0.1/x", "https://localhost/x", "javascript:alert(1)//",
                     "ftp://owl.example.org/x", "https://user:pw@owl.example.org/", "owl.example.org/game"):
            self.assertIn("nothing was changed", self.bad(held, "post_game", title="Wrong", link=link), link)
        self.assertEqual(self.rows("games", "title='Wrong'"), [])
        self.patience()
        said, data = self.good(held, "update_game", id=data["id"], link="https://my-owl.netlify.app/", play_inside=False)
        self.assertEqual((data["version"], self.rows("game_versions", "game_id=? AND version_number=2", (data["id"],))[0]["runtime_type"]), (2, "external_launch"))
        self.assertIn("disappears again unless it is claimed", said)

    def test_what_is_refused_and_what_becomes_a_note(self):
        held = self.connect()
        before = len(self.rows("games"))
        for sent, words in (
                ({}, ("title is missing", "Send html or link")), ({"title": "X y"}, ("Send html or link",)),
                ({"title": "Both", "html": page(), "link": "https://owl.lovable.app"}, ("exactly one",)),
                ({"title": "ab", "html": page()}, ("title is too short",)), ({"title": "x" * 121, "html": page()}, ("at most 120",)),
                ({"title": 7, "html": ["x"]}, ("title is a text", "html is a text")),
                ({"title": "Field", "html": page(), "delete": True}, ("There is no field delete",)),
                ({"title": "Rights", "html": page(), "licence": "all-mine"}, ("licence is one of",)),
                ({"title": "Draft", "html": page(), "draft": "maybe"}, ("draft is true or false",)),
                ({"title": "Broken", "html": "<p>Only a piece of a page</p>"}, ("complete HTML document",)),
                ({"title": "Frame", "html": page("<iframe src='https://x.example'></iframe>")}, ("<iframe>",))):
            said = self.bad(held, "post_game", **sent)
            for part in words:
                self.assertIn(part, said, sent.get("title"))
        self.assertEqual(len(self.rows("games")), before)
        said, data = self.good(held, "post_game", title="Notes", html=page("Notes"), subjects=["maths", "astrology", 7], age_min=9, age_max="6",
                               kind="toy", moments="warmup", summary="word " * 60, classroom_mode="In space", room="kitchen")
        row, notes = self.game(data["id"]), " | ".join(data["notes"])
        self.assertEqual((self.ages(row), row["creation_type"], row["classroom_mode"]), (("", ""), "game", ""))
        self.assertLessEqual(len(row["summary"]), 220)
        for part in ("left out astrology, 7", "The ages were left out", "kind was left out", "summary was cut", "classroom_mode was left out", "room was left out"):
            self.assertIn(part, notes)
            self.assertIn(part, said)
        # What the play frame does not give a page is said at once, for a new game and for a new version.
        needy = page("<script>try { localStorage.setItem('best', 1) } catch {} window.alert('You win!');</script>")
        said, data = self.good(held, "post_game", title="Needy", html=needy)
        self.assertEqual([word in " ".join(data["notes"]) for word in ("browser storage", "alert, confirm and prompt")], [True, True])
        said, data = self.good(held, "update_game", id=data["id"], html=page("<script>const alertness = () => 1; game.alert('x');</script>"))
        self.assertEqual(data["notes"], [])
        said, data = self.good(held, "post_game", title="Quiet", html=page("Quiet"), draft="true", licence="cc0")
        self.assertEqual((self.game(data["id"])["status"], data["page"]), ("draft", None))
        self.assertIn("Only the teacher sees it.", said)

    def test_update(self):
        fx, held = self.fx, self.connect()
        number = self.good(held, "post_game", title="River Quiz", html=page("one"))[1]["id"]
        said, data = self.good(held, "update_game", id=number, html=page("two"), what_changed="Kinder words")
        self.assertEqual((data["version"], data["status"], self.game(number)["title"]), (2, "public", "River Quiz"))
        self.assertEqual(self.rows("game_versions", "game_id=? AND version_number=2", (number,))[0]["changelog"], "Kinder words")
        self.assertIn("the same already", self.good(held, "update_game", id=str(number), html=page("two"))[0])
        self.assertEqual(self.game(number)["current_version"], 2)
        self.assertIn("nothing was changed", self.bad(held, "update_game", id=number, html="<p>Only a piece of a page</p>"))
        self.assertEqual(self.game(number)["current_version"], 2)
        for wrong in ({"html": page()}, {"id": 0, "html": page()}, {"id": "x", "html": page()}, {"id": True, "html": page()}, {"id": 1.5, "html": page()},
                      {"id": number}, {"id": number, "html": page(), "title": "New name"}):
            self.assertIn("Nothing was changed", self.bad(held, "update_game", **wrong), wrong)
        # Somebody else's game looks the same as no game at all.
        theirs = self.connect(fx.login("reader_z"))
        self.assertEqual(self.bad(theirs, "update_game", id=number, html=page("three")), f"The teacher has no game with the number {number}. my_games shows the right number.")
        self.assertIn("The teacher has no game", self.bad(theirs, "update_game", id=10 ** 9, html=page("three")))
        self.assertEqual(self.game(number)["current_version"], 2)
        self.assertEqual(self.good(theirs, "my_games")[1]["games"], [])
        with fx.get(fx.guest, f"/games/{self.game(number)['slug']}") as res:
            self.assertEqual(res.status_code, 200)

    def test_games_that_are_closed_to_a_tool(self):
        fx, held = self.fx, self.connect()
        number = self.good(held, "post_game", title="Held Quiz", html=page("held"))[1]["id"]
        fx.post(fx.admin, f"/admin/games/{number}/status", {"action": "quarantine", "note": "For the check", "status": "quarantined"}, (200, 302))
        self.change("UPDATE games SET status='quarantined' WHERE id=?", (number,))
        self.assertIn("on hold", self.bad(held, "update_game", id=number, html=page("other")))
        said, data = self.good(held, "my_games", find="held quiz")
        self.assertEqual((data["games"][0]["status"], data["games"][0]["page"], data["games"][0]["edit"]), ("on hold", None, None))
        fx.post(fx.owner, "/dashboard/activities/new", {
            "title": "Word Relay", "summary": "Estimate and draw.", "language_focus": "Maths", "learning_objective": "Explain equivalent fractions using equal parts.",
            "students": "Pairs of students", "materials": "Whiteboard & two markers",
            "steps": "Draw two equal rectangles.\nAsk pairs to shade the same amount in different ways.",
            "prompts": "Show 2/4 and 1/2. Are the shaded areas equal?", "scoring": "Give a point for explaining why.", "prep_minutes": "0", "duration_minutes": "15",
            "activity_format": "whiteboard", "licence_id": str(fx.licence), "action": "publish", "ownership_attested": "1"})
        paper = self.rows("games", "title='Word Relay'")[0]["id"]
        self.assertIn("activity for paper", self.bad(held, "update_game", id=paper, html=page()))
        self.assertEqual(self.game(paper)["current_version"], 1)
        self.assertEqual(self.good(held, "my_games", find="word relay")[1]["total"], 0)

    def test_a_possible_sign_waits(self):
        """A game that a tool posts is held like any other, and the tool says so."""
        fx, held = self.fx, self.connect()
        said, data = self.good(held, "post_game", title="Pikachu Counting", html=page("Catch Pikachu"))
        self.assertEqual((self.game(data["id"])["status"], data["page"], data["public"]), ("pending_review", None, False))
        self.assertNotIn("Everybody can play it", said)
        with fx.get(fx.guest, f"/games/{self.game(data['id'])['slug']}") as res:
            self.assertEqual(res.status_code, 404)

    def test_drafts_only(self):
        fx = self.fx
        public = self.good(self.connect(), "post_game", title="Public Quiz", html=page("public"))[1]["id"]
        held = self.connect(games="drafts")
        said, data = self.good(held, "post_game", title="Draft Quiz", html=page("draft"), draft=False)
        self.assertEqual((self.game(data["id"])["status"], data["page"]), ("draft", None))
        self.assertIn("The teacher allowed this tool to send drafts only.", said)
        said, new = self.good(held, "update_game", id=data["id"], html=page("draft 2"))
        self.assertEqual((new["version"], self.game(data["id"])["status"]), (2, "draft"))
        self.assertIn("drafts only", self.bad(held, "update_game", id=public, html=page("changed")))
        self.assertEqual(self.game(public)["current_version"], 1)
        with fx.get(fx.guest, f"/games/{self.game(data['id'])['slug']}") as res:
            self.assertEqual(res.status_code, 404)

    def test_find(self):
        held = self.connect()
        for title in ("Blue Whale Quiz", "Blue Bird Bingo", "100% Blue_x"):
            self.good(held, "post_game", title=title, html=page(title))
        said, data = self.good(held, "my_games", find="blue QUIZ")
        self.assertEqual([game["title"] for game in data["games"]], ["Blue Whale Quiz"])
        self.assertIn('"Blue Whale Quiz" (public, version 1) ' + SITE, said)
        self.assertEqual(self.good(held, "my_games", find="%")[1]["total"], 1)
        self.assertEqual(self.good(held, "my_games", find="zebra 9")[1]["games"], [])
        with patch.object(self.tools, "MOST_LISTED", 2):
            said, data = self.good(held, "my_games")
            self.assertEqual((len(data["games"]), data["total"] > 2, "the newest 2:" in said), (2, True, True))

    def test_too_many(self):
        held = self.connect()
        for number in range(20):
            self.good(held, "post_game", title=f"Many {number}", html=page(str(number)))
        said = self.bad(held, "post_game", title="Many 20", html=page("20"))
        self.assertRegex(said, r"\AToo many games came in a short time\. Try again in \d+ minutes?\. Nothing was changed\.\Z")
        self.assertIn("nothing was posted twice", self.good(held, "post_game", title="Many 3", html=page("3"))[0])
        self.good(held, "my_games")
        self.assertEqual(self.rows("games", "title='Many 20'"), [])

    def test_a_big_game(self):
        """A page of six megabytes with a picture in it, as a tool writes it."""
        held = self.connect()
        big = page('<img alt="" src="data:image/png;base64,' + base64.b64encode(random.Random(5).randbytes(4_500_000)).decode() + '">')
        said, data = self.good(held, "post_game", title="Big picture", html=big)
        self.assertEqual(data["status"], "public")
        with self.fx.get(self.fx.guest, f"/games/{self.game(data['id'])['slug']}") as res:
            self.assertEqual(res.status_code, 200)

    def test_nonsense(self):
        """Whatever a tool writes into the fields, it gets a sentence, and the website never stumbles."""
        held, dice = self.connect(), random.Random(354)
        values = (None, "", " ", 0, -1, 7, 1.5, 1e300, 10 ** 40, True, False, [], [[]], ["maths"], [None], {}, {"a": 1}, "x" * 3000, "\u0000\ud800", "'; DROP TABLE games; --",
                  "<script>alert(1)</script>", "maths", "true", "moon", "https://owl.lovable.app", "https://[", "http://\ud83d", page("n"), "\u202etest", "0", "游戏", "a\nb")
        logged = []
        with patch.object(self.tools, "check_rate_limit", lambda *a, **k: (True, 0)), patch.object(self.tools.dash, "_count_external_change", lambda: None), \
                patch.object(self.fx.app.logger, "exception", lambda *a, **k: logged.append((a, sys.exc_info()[1]))):
            for _ in range(700):
                name = dice.choice(self.tools.NAMES)
                fields = list(next(tool for tool in self.tools.definitions() if tool["name"] == name)["inputSchema"]["properties"])
                sent = {field: dice.choice(values) for field in dice.sample(fields, dice.randint(0, len(fields)))}
                if name == "post_game" and dice.random() < .6:
                    sent = {**sent, "title": dice.choice(("Dice " + str(dice.randint(1, 99)), "\u0000Dice", "游戏时间")), "link": None, "html": page(str(dice.random()))}
                status, answer = self.ask(held["access_token"], "tools/call", {"name": name, "arguments": sent})
                self.assertEqual(status, 200)
                if answer["result"]["content"][0]["text"] == self.tools.OUR_FAULT:
                    logged.append((name, sent))
        self.assertEqual(logged, [])

    # --- the way back -----------------------------------------------------------------------------------------------

    def test_the_way_back(self):
        """scripts/rollback_connector_tables.py: look, save, drop. The games stay, and the next start makes empty tables."""
        from app import migrations
        from scripts import rollback_connector_tables as script
        self.assertEqual(script.CONNECTOR_TABLES, migrations.CONNECTOR_TABLES)
        self.assertIn(script.LEDGER, [(number, name) for number, name, _ in migrations.MIGRATIONS])
        held = self.connect()
        number = self.good(held, "post_game", title="It stays", html=page("stays"))[1]["id"]
        root = self.fx.root
        run = lambda *more: subprocess.run([sys.executable, "-B", str(quarantine_test.PORTAL / "scripts/rollback_connector_tables.py"),
                                            "--sqlite", str(root / "test.sqlite3"), *more], capture_output=True, text=True)
        done = run()
        self.assertEqual((done.returncode, json.loads(done.stdout)["dropped"], json.loads(done.stdout)["ledger_row_30"]), (0, False, True), done.stderr)
        self.assertNotEqual(run("--drop").returncode, 0)
        self.assertTrue(self.alive(held))
        saved = root / "connections.json"
        done = run("--export", str(saved), "--drop", "--confirm", script.CONFIRM)
        self.assertEqual((done.returncode, json.loads(done.stdout)["dropped"]), (0, True), done.stderr)
        self.assertEqual({name: len(rows) for name, rows in json.loads(saved.read_text()).items()}, {"connector_grants": 1, "connector_tokens": 3})
        from app import create_app
        create_app()
        self.assertEqual((self.rows("connector_grants"), self.game(number)["status"]), ([], "published"))
        self.assertFalse(self.alive(held))
        self.assertTrue(self.alive(self.connect()))


if __name__ == "__main__":
    unittest.main()
