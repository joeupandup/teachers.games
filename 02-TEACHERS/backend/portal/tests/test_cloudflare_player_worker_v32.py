"""Static and executable checks for the Cloudflare player-host boundary."""
import base64
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path


PORTAL_ROOT = Path(__file__).resolve().parents[1]
# Pinned, reviewed contract fixtures keep this security suite reproducible in a
# clean checkout of the Portal repository. The deployable Worker remains owned
# by its separate source repository; fixture drift must be reviewed explicitly.
FIXTURE_ROOT = PORTAL_ROOT / "tests" / "fixtures" / "cloudflare-player"
WORKER_PATH = FIXTURE_ROOT / "player-worker.js"
DEPLOYABLE_PATH = PORTAL_ROOT.parent / "cloudflare" / "player-worker.js"
WRANGLER_PATH = FIXTURE_ROOT / "wrangler.toml.example"
REVIEWED_PLAYER_WORKER_SHA256 = (
    "f428fe7a022327ebfb1b7fc1df14cb87fdb7f2d1ba2c0b26866f30d5e2853d02"
)


class CloudflarePlayerWorkerV32Tests(unittest.TestCase):
    def test_reviewed_clean_checkout_fixtures_have_expected_hashes(self):
        self.assertNotEqual(WORKER_PATH.resolve(), DEPLOYABLE_PATH.resolve())
        expected = {
            WORKER_PATH: REVIEWED_PLAYER_WORKER_SHA256,
            DEPLOYABLE_PATH: REVIEWED_PLAYER_WORKER_SHA256,
            WRANGLER_PATH: "1b05b79aafe453b8019483c14402b38c332459b9df941993896f8d5b6ed7f617",
        }
        for path, digest in expected.items():
            with self.subTest(path=str(path)):
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_wrangler_mount_and_whole_hostname_route_are_explicit(self):
        text = WRANGLER_PATH.read_text(encoding="utf-8")
        self.assertIn('ORIGIN_BASE_URL = "https://portal.classboardgames.com"', text)
        self.assertIn('PLAYER_MOUNT_PATH = "/"', text)
        self.assertIn('PORTAL_ORIGINS = "https://portal.classboardgames.com"', text)
        self.assertIn('pattern = "play.classboardgames.com/*"', text)
        self.assertNotIn('pattern = "play.classboardgames.com/upload/*"', text)
        self.assertIn("route the entire hostname", text.lower())

    def test_worker_source_has_a_narrow_allowlist_and_active_type_backstop(self):
        text = WORKER_PATH.read_text(encoding="utf-8")
        self.assertIn("FRAME_ROUTE", text)
        self.assertIn("ASSET_ROUTE", text)
        self.assertIn("ACTIVE_RESPONSE_TYPE", text)
        self.assertNotIn('"/game-thumb/"', text)
        self.assertNotIn('"/download/"', text)
        self.assertIn('upstreamRequestHeaders', text)
        self.assertIn('headers.delete(name)', text)

    def test_worker_runtime_fails_closed_and_preserves_cross_origin_player(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for Worker execution tests")
        encoded_worker = base64.b64encode(DEPLOYABLE_PATH.read_bytes()).decode("ascii")
        harness = f"""
const mod = await import("data:text/javascript;base64,{encoded_worker}");
const worker = mod.default;
const calls = [];

globalThis.fetch = async (url, init = {{}}) => {{
  const target = String(url);
  const requestHeaders = Object.fromEntries(new Headers(init.headers).entries());
  calls.push({{ url: target, method: init.method, headers: requestHeaders, redirect: init.redirect, cache: init.cache || null }});
  const responseHeaders = {{
    "set-cookie": "portal_session=must-not-cross",
    "x-frame-options": "SAMEORIGIN",
    "access-control-allow-origin": "*",
    "access-control-allow-credentials": "true",
    "server": "origin-server",
  }};
  if (target.includes("redirect-me.js")) {{
    return new Response(null, {{ status: 302, headers: {{ ...responseHeaders, location: "/login" }} }});
  }}
  if (target.includes("network-error.js")) {{
    throw new Error("simulated origin transport failure");
  }}
  if (target.includes("disguised-asset")) {{
    return new Response("<script>top.location='/dashboard'</script>", {{
      status: 200,
      headers: {{ ...responseHeaders, "content-type": "text/html; charset=utf-8" }},
    }});
  }}
  if (target.includes("missing-asset")) {{
    return new Response("<html>origin error page</html>", {{
      status: 404,
      headers: {{ ...responseHeaders, "content-type": "text/html" }},
    }});
  }}
  if (target.includes("icon.SVG")) {{
    return new Response(`<svg onload="top.location='/escape'"></svg>`, {{
      status: 200,
      headers: {{
        ...responseHeaders,
        "content-type": "image/svg+xml",
        "content-security-policy": "default-src *",
      }},
    }});
  }}
  const isFrame = target.includes("/play-frame/");
  const body = init.method === "HEAD" ? null : (isFrame ? "<html>game</html>" : "window.ok=true");
  return new Response(body, {{
    status: 200,
    headers: {{
      ...responseHeaders,
      "content-type": isFrame ? "text/html; charset=utf-8" : "application/javascript",
      "content-security-policy": "default-src *",
      location: "/must-be-removed",
    }},
  }});
}};

const env = {{
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://classboardgames.com, https://staging.classboardgames.com, https://ignored.example/path, https://*.wild.example",
}};

async function run(path, init = {{}}, customEnv = env) {{
  const response = await worker.fetch(
    new Request(`https://play.classboardgames.com${{path}}`, init),
    customEnv
  );
  return {{
    status: response.status,
    headers: Object.fromEntries(response.headers.entries()),
    body: await response.text(),
  }};
}}

const beforeDenied = calls.length;
const denied = {{}};
for (const path of [
  "/", "/login", "/upload/login", "/register", "/dashboard",
  "/admin", "/download/game.html", "/game-thumb/game",
  "/games/game/source", "/play-frame/game/../../login",
  "/play-frame/draft/_preview_session/" + "a".repeat(40),
  "/game-asset/draft/_preview_session/" + "a".repeat(40) + "/game.js",
  "/game-asset/draft/_PREVIEW_SESSION/" + "a".repeat(40) + "/game.js",
  "/game-asset/draft/_Preview_Session/" + "a".repeat(40) + "/game.js",
  "/game-asset/draft/%5fpreview_session/" + "a".repeat(80) + "/game.js",
  "/game-asset/draft/_pre%76iew_session/" + "a".repeat(80) + "/game.js",
]) {{
  denied[path] = (await run(path)).status;
}}
const afterDenied = calls.length;

const frame = await run("/play-frame/math-game", {{
  headers: {{
    accept: "text/html",
    cookie: "cbg_portal_session=secret",
    authorization: "Bearer secret",
    "cf-access-jwt-assertion": "secret",
    "cf-connecting-ip": "203.0.113.10",
    "x-forwarded-for": "203.0.113.10",
  }},
}});
const frameCall = calls.at(-1);
const frameQuery = await run("/play-frame/math-game?next=/dashboard");
const activeHtml = await run("/game-asset/math-game/extra.html");
const activeSvg = await run("/game-asset/math-game/icon.SVG?cache=1");
const encodedDot = await run("/game-asset/math-game/extra%2Ehtml");
const encodedSlash = await run("/game-asset/math-game/foo%2F..%2Flogin");
const doubleEncoded = await run("/game-asset/math-game/%252e%252e/login");
const disguised = await run("/game-asset/math-game/disguised-asset");
const missingHtml = await run("/game-asset/math-game/missing-asset");
const jsAsset = await run("/game-asset/math-game/game.js?v=7", {{
  headers: {{ cookie: "never-forward", range: "bytes=0-10", accept: "*/*" }},
}});
const jsCall = calls.at(-1);
const redirect = await run("/game-asset/math-game/redirect-me.js");
const networkError = await run("/game-asset/math-game/network-error.js");
const post = await run("/play-frame/math-game", {{ method: "POST", body: "x" }});
const head = await run("/game-asset/math-game/game.js", {{ method: "HEAD" }});
const mountedFrame = await run(
  "/upload/play-frame/math-game",
  {{}},
  {{ ...env, PLAYER_MOUNT_PATH: "/upload" }}
);
const mountedCall = calls.at(-1);
const beforeInvalidPortal = calls.length;
const invalidPortal = await run(
  "/play-frame/math-game",
  {{}},
  {{ ...env, PORTAL_ORIGINS: "https://ignored.example/path, https://*.wild.example" }}
);
const invalidPortalFetches = calls.length - beforeInvalidPortal;
const loop = await run(
  "/play-frame/math-game",
  {{}},
  {{ ...env, ORIGIN_BASE_URL: "https://play.classboardgames.com/upload" }}
);

console.log(JSON.stringify({{
  denied,
  deniedFetches: afterDenied - beforeDenied,
  frame,
  frameCall,
  frameQuery,
  activeHtml,
  activeSvg,
  encodedDot,
  encodedSlash,
  doubleEncoded,
  disguised,
  missingHtml,
  jsAsset,
  jsCall,
  redirect,
  networkError,
  post,
  head,
  mountedFrame,
  mountedCall,
  invalidPortal,
  invalidPortalFetches,
  loop,
}}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)

        self.assertTrue(all(status == 404 for status in result["denied"].values()))
        self.assertEqual(result["deniedFetches"], 0)
        # The next allowed frame call is the first fetch after all denied paths.
        self.assertEqual(result["frameCall"]["url"], "https://classboardgames.com/upload/play-frame/math-game")
        self.assertEqual(result["frameCall"]["redirect"], "manual")
        self.assertEqual(result["frameCall"]["cache"], "no-store")
        forwarded = result["frameCall"]["headers"]
        self.assertEqual(forwarded.get("accept"), "text/html")
        self.assertEqual(forwarded.get("x-cbg-player-proxy"), "1")
        for forbidden in (
            "cookie", "authorization", "cf-access-jwt-assertion",
            "cf-connecting-ip", "x-forwarded-for",
        ):
            self.assertNotIn(forbidden, forwarded)

        frame = result["frame"]
        self.assertEqual(frame["status"], 200)
        csp = frame["headers"]["content-security-policy"]
        self.assertIn("sandbox allow-scripts allow-pointer-lock", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertNotIn("allow-forms", csp)
        self.assertNotIn("allow-downloads", csp)
        self.assertIn("script-src 'self' 'unsafe-inline' https:", csp)
        self.assertIn("style-src 'self' 'unsafe-inline' https:", csp)
        self.assertIn("img-src 'self' data: blob: https:", csp)
        self.assertIn("media-src 'self' data: blob: https:", csp)
        self.assertIn("font-src 'self' data: https:", csp)
        self.assertIn("default-src 'none'", csp)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("frame-src 'none'", csp)
        self.assertIn("child-src 'none'", csp)
        self.assertNotIn("child-src *", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("frame-ancestors 'self' https://classboardgames.com https://staging.classboardgames.com", csp)
        self.assertNotIn("ignored.example", csp)
        self.assertNotIn("wild.example", csp)
        self.assertEqual(frame["headers"]["cross-origin-resource-policy"], "cross-origin")
        self.assertEqual(frame["headers"]["cache-control"], "no-store")
        permissions = frame["headers"]["permissions-policy"]
        self.assertIn("clipboard-read=()", permissions)
        self.assertIn("clipboard-write=()", permissions)
        self.assertIn("fullscreen=()", permissions)
        self.assertIn("display-capture=()", permissions)
        for stripped in (
            "set-cookie", "x-frame-options", "access-control-allow-origin",
            "access-control-allow-credentials", "location", "server",
        ):
            self.assertNotIn(stripped, frame["headers"])

        self.assertEqual(result["frameQuery"]["status"], 400)
        self.assertEqual(result["activeHtml"]["status"], 415)
        self.assertEqual(result["activeSvg"]["status"], 200)
        self.assertIn("<svg", result["activeSvg"]["body"])
        self.assertIn(
            "script-src 'none'",
            result["activeSvg"]["headers"]["content-security-policy"],
        )
        self.assertEqual(
            result["activeSvg"]["headers"]["cross-origin-resource-policy"],
            "cross-origin",
        )
        self.assertEqual(
            result["activeSvg"]["headers"]["access-control-allow-origin"], "*"
        )
        self.assertEqual(result["activeSvg"]["headers"]["cache-control"], "no-store")
        self.assertEqual(result["encodedDot"]["status"], 400)
        self.assertEqual(result["encodedSlash"]["status"], 400)
        self.assertEqual(result["doubleEncoded"]["status"], 400)
        self.assertEqual(result["disguised"]["status"], 415)
        self.assertEqual(result["missingHtml"]["status"], 404)
        self.assertIn("sandbox", result["disguised"]["headers"]["content-security-policy"])

        self.assertEqual(result["jsAsset"]["status"], 200)
        self.assertEqual(result["jsAsset"]["headers"]["cross-origin-resource-policy"], "cross-origin")
        self.assertEqual(result["jsAsset"]["headers"]["access-control-allow-origin"], "*")
        self.assertEqual(result["jsAsset"]["headers"]["cache-control"], "no-store")
        self.assertEqual(
            result["jsCall"]["url"],
            "https://classboardgames.com/upload/game-asset/math-game/game.js?v=7",
        )
        self.assertEqual(result["jsCall"]["headers"].get("range"), "bytes=0-10")
        self.assertNotIn("cookie", result["jsCall"]["headers"])
        self.assertEqual(result["redirect"]["status"], 502)
        self.assertEqual(result["networkError"]["status"], 502)
        self.assertIn(
            "default-src 'none'",
            result["networkError"]["headers"]["content-security-policy"],
        )
        self.assertNotIn("location", result["redirect"]["headers"])
        self.assertEqual(result["post"]["status"], 405)
        self.assertEqual(result["post"]["headers"]["cache-control"], "no-store")
        self.assertIn(
            "frame-ancestors",
            result["post"]["headers"]["content-security-policy"],
        )
        self.assertEqual(result["post"]["headers"].get("allow"), "GET, HEAD")
        self.assertEqual(result["head"]["status"], 200)
        self.assertEqual(result["head"]["body"], "")
        self.assertEqual(result["mountedFrame"]["status"], 200)
        self.assertEqual(
            result["mountedCall"]["url"],
            "https://classboardgames.com/upload/play-frame/math-game",
        )
        self.assertEqual(result["invalidPortal"]["status"], 500)
        self.assertEqual(result["invalidPortalFetches"], 0)
        self.assertEqual(
            result["invalidPortal"]["headers"]["cache-control"], "no-store"
        )
        self.assertIn(
            "frame-ancestors 'none'",
            result["invalidPortal"]["headers"]["content-security-policy"],
        )
        self.assertEqual(result["loop"]["status"], 500)
        self.assertEqual(result["loop"]["headers"]["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
