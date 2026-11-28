/**
 * Cloudflare Worker boundary for play.classboardgames.com.
 *
 * The Worker proxies only the two Flask surfaces required by the game iframe:
 *
 *   /play-frame/<slug>
 *   /game-asset/<slug>/<asset>
 *
 * Everything else, including login, registration, dashboard, administration,
 * thumbnails, source views, and downloads, fails closed at the edge. Route the
 * Worker over the *entire* player hostname (`play.classboardgames.com/*`) so a
 * denied path cannot fall through to the Spaceship origin.
 */

const DEFAULT_PLAYER_MOUNT = "/";
const MAX_PATH_LENGTH = 4096;
const MAX_QUERY_LENGTH = 2048;
const SLUG = "[A-Za-z0-9][A-Za-z0-9_-]{0,159}";
const FRAME_ROUTE = new RegExp(`^/play-frame/${SLUG}$`);
const ASSET_ROUTE = new RegExp(`^/game-asset/${SLUG}/(.+)$`);
const ACTIVE_ASSET_PATH = /\.html?$/i;
const ACTIVE_RESPONSE_TYPE = /^\s*(?:text\/html|application\/xhtml\+xml)\s*(?:;|$)/i;
const SVG_RESPONSE_TYPE = /^\s*image\/svg\+xml\s*(?:;|$)/i;
const UNSAFE_PATH_ENCODING = /%(?:00|0[1-9a-f]|1[0-9a-f]|25|2e|2f|5c|7f)/i;
const UNSAFE_QUERY_ENCODING = /%(?:00|0[1-9a-f]|1[0-9a-f]|7f)/i;
const PREVIEW_SESSION_MARKS = /[\p{M}\p{Cf}\p{Cc}\p{Zs}]/gu;
const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "if-match",
  "if-modified-since",
  "if-none-match",
  "if-range",
  "if-unmodified-since",
  "range",
];


function previewSessionLike(part) {
  if (/^_preview_session$/i.test(part)) return true;
  const compatible = part.normalize("NFKC").toLowerCase().replace(PREVIEW_SESSION_MARKS, "");
  return compatible.startsWith("_preview_session");
}


function configuredMount(env) {
  const raw = String(env.PLAYER_MOUNT_PATH || DEFAULT_PLAYER_MOUNT).trim();
  if (raw === "/") return "";
  if (!/^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\/?$/.test(raw)) return null;
  return raw.replace(/\/$/, "");
}


function configuredPortalOrigins(env) {
  const raw = String(env?.PORTAL_ORIGINS || "");
  const origins = [];
  for (const item of raw.split(",")) {
    try {
      const value = item.trim();
      const parsed = new URL(value);
      if (
        parsed.protocol !== "https:" ||
        parsed.hostname.includes("*") ||
        parsed.username ||
        parsed.password ||
        parsed.pathname !== "/" ||
        parsed.search ||
        parsed.hash
      ) {
        continue;
      }
      if (!origins.includes(parsed.origin)) origins.push(parsed.origin);
    } catch (_) {
      // Invalid entries are ignored. An explicitly configured list with no
      // valid origin fails closed below instead of falling back to production.
    }
  }
  if (origins.length) return origins;
  return null;
}


function playerCsp(env) {
  const configured = configuredPortalOrigins(env);
  if (!configured) return null;
  const ancestors = ["'self'", ...configured].join(" ");
  return (
    "sandbox allow-scripts allow-pointer-lock; " +
    "default-src 'none'; img-src 'self' data: blob: https:; media-src 'self' data: blob: https:; " +
    "style-src 'self' 'unsafe-inline' https:; script-src 'self' 'unsafe-inline' https: 'unsafe-eval'; " +
    "font-src 'self' data: https:; worker-src 'self' blob:; connect-src 'none'; " +
    "form-action 'none'; frame-src 'none'; child-src 'none'; " +
    `frame-ancestors ${ancestors}; base-uri 'self'; object-src 'none'`
  );
}


function securityHeaders(headers, {
  env,
  isFrame = false,
  isAsset = false,
  isSvg = false,
} = {}) {
  // Never relay portal/authentication state or upstream framing policy.
  // Cookie, CORS companion, and storage-clearing headers must not survive
  // onto the player host. ACAO is restored below only for credential-free assets.
  for (const name of [...headers.keys()]) {
    const lower = name.toLowerCase();
    if (
      lower.startsWith("access-control-") ||
      lower.includes("cookie") ||
      lower === "set-cookie" ||
      lower === "set-cookie2" ||
      lower === "clear-site-data" ||
      lower === "www-authenticate" ||
      lower === "proxy-authenticate" ||
      lower === "authentication-info" ||
      lower === "proxy-authentication-info" ||
      lower === "authorization" ||
      lower === "timing-allow-origin" ||
      lower === "x-frame-options" ||
      lower === "cross-origin-opener-policy" ||
      lower === "cross-origin-embedder-policy" ||
      lower === "content-security-policy-report-only" ||
      lower === "location" ||
      lower === "server" ||
      lower === "x-powered-by"
    ) {
      headers.delete(name);
    }
  }
  headers.set("x-content-type-options", "nosniff");
  headers.set("referrer-policy", "no-referrer");
  headers.set(
    "permissions-policy",
    "geolocation=(), microphone=(), camera=(), payment=(), usb=(), serial=(), " +
    "bluetooth=(), clipboard-read=(), clipboard-write=(), fullscreen=(), " +
    "display-capture=()"
  );
  headers.set(
    "cross-origin-resource-policy",
    isFrame || isAsset ? "cross-origin" : "same-origin"
  );
  if (isAsset) {
    // Sandboxed documents have opaque origins. Wildcard CORS is safe here
    // because credentials are stripped and never permitted.
    headers.set("access-control-allow-origin", "*");
    headers.delete("access-control-allow-credentials");
  }
  headers.set("origin-agent-cluster", "?1");
  headers.set("x-robots-tag", "noindex, nofollow, noarchive");
  if (isFrame) {
    const csp = playerCsp(env || {});
    headers.set(
      "content-security-policy",
      csp || "sandbox; default-src 'none'; child-src 'none'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
    );
    headers.set("cache-control", "no-store");
  } else if (isAsset) {
    // Asset paths follow the current-version pointer, so an old cached script
    // must never be mixed with new HTML after replacement or rollback.
    headers.set("cache-control", "no-store");
  }
  if (isSvg) {
    headers.set(
      "content-security-policy",
      "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; " +
      "script-src 'none'; form-action 'none'; frame-ancestors 'none'; " +
      "base-uri 'none'; object-src 'none'"
    );
  }
  return headers;
}


function plainResponse(message, status, options = {}) {
  const headers = securityHeaders(
    new Headers({ "content-type": "text/plain; charset=UTF-8" }),
    options
  );
  // Even a browser that disregards nosniff treats local error text as inert.
  if (!options.isFrame) {
    headers.set(
      "content-security-policy",
      "sandbox; default-src 'none'; child-src 'none'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
    );
  }
  if (options.allow) headers.set("allow", options.allow);
  return new Response(message, { status, headers });
}


function safeSurfacePath(incoming, env) {
  const mount = configuredMount(env);
  if (mount === null) return { error: "Player mount is misconfigured", status: 500 };
  const pathname = incoming.pathname;
  if (pathname.length > MAX_PATH_LENGTH) return { error: "URI too long", status: 414 };
  if (UNSAFE_PATH_ENCODING.test(pathname)) return { error: "Invalid path", status: 400 };

  let surface;
  if (mount) {
    if (!pathname.startsWith(`${mount}/`)) return { error: "Not found", status: 404 };
    surface = pathname.slice(mount.length);
  } else {
    surface = pathname;
  }
  if (surface === "/") return { error: "Not found", status: 404 };

  let decoded;
  try {
    decoded = decodeURIComponent(surface);
  } catch (_) {
    return { error: "Invalid path", status: 400 };
  }
  if (/[\\\u0000-\u001f\u007f]/u.test(decoded) || /\p{Cf}/u.test(decoded)) {
    return { error: "Invalid path", status: 400 };
  }
  const parts = decoded.split("/").slice(1);
  if (parts.some((part) => !part || part === "." || part === "..")) {
    return { error: "Invalid path", status: 400 };
  }

  const isFrame = FRAME_ROUTE.test(surface);
  const assetMatch = surface.match(ASSET_ROUTE);
  const decodedAssetMatch = decoded.match(ASSET_ROUTE);
  const isAsset = Boolean(assetMatch);
  if (!isFrame && !isAsset) return { error: "Not found", status: 404 };
  // Draft previews are intentionally confined to the authenticated Portal
  // host.  The public player Worker serves published games only and must not
  // proxy a preview-session-shaped path as an ordinary package asset.
  if (
    isAsset &&
    decodedAssetMatch &&
    /^_preview_session(?:\/|$)/i.test(decodedAssetMatch[1])
  ) {
    return { error: "Not found", status: 404 };
  }
  // Nested asset remainders such as foo/_PREVIEW_SESSION/<token> must not
  // reach origin either; URL-normalized %2e%2e collapsing is covered here too.
  if (isAsset && parts.some((part) => /^_preview_session$/i.test(part))) {
    return { error: "Not found", status: 404 };
  }
  // Round-3 leftovers: NFKC/fullwidth, mark/format padding, and prefix-shaped
  // names (_preview_session.js, _preview_session_backup) are still preview-like.
  if (isAsset && parts.some((part) => previewSessionLike(part))) {
    return { error: "Not found", status: 404 };
  }
  if (incoming.search.length > MAX_QUERY_LENGTH) return { error: "URI too long", status: 414 };
  if (UNSAFE_QUERY_ENCODING.test(incoming.search)) {
    return { error: "Invalid query", status: 400 };
  }
  // Frame routes are canonical and accept no parameters. Asset queries are
  // retained for harmless cache-busting used by some browser games.
  if (isFrame && incoming.search) return { error: "Invalid query", status: 400, isFrame };
  if (isAsset && ACTIVE_ASSET_PATH.test(decoded)) {
    return { error: "Active asset type blocked", status: 415 };
  }
  return {
    surface,
    isFrame,
    isAsset,
  };
}


function originRequestUrl(incoming, surface, env) {
  let origin;
  try {
    origin = new URL(String(env.ORIGIN_BASE_URL || ""));
  } catch (_) {
    return null;
  }
  if (
    origin.protocol !== "https:" ||
    origin.hostname.includes("*") ||
    origin.username ||
    origin.password ||
    origin.search ||
    origin.hash ||
    origin.origin === incoming.origin ||
    UNSAFE_PATH_ENCODING.test(origin.pathname)
  ) {
    return null;
  }
  const basePath = origin.pathname.replace(/\/$/, "");
  origin.pathname = `${basePath}${surface}`;
  origin.search = incoming.search;
  return origin;
}


function upstreamRequestHeaders(request) {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  // This marker is operational metadata, not authentication; the Flask app
  // does not trust it as proof that a request came through Cloudflare.
  headers.set("x-cbg-player-proxy", "1");
  return headers;
}


async function discardBody(response) {
  try {
    if (response.body) await response.body.cancel();
  } catch (_) {
    // Nothing else should depend on an error while discarding a blocked body.
  }
}


export default {
  async fetch(request, env = {}) {
    const incoming = new URL(request.url);
    const route = safeSurfacePath(incoming, env);
    if (route.error) {
      return plainResponse(route.error, route.status, {
        env,
        isFrame: Boolean(route.isFrame),
      });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return plainResponse("Method not allowed", 405, {
        env,
        allow: "GET, HEAD",
        isFrame: route.isFrame,
      });
    }
    if (!configuredPortalOrigins(env || {})) {
      return plainResponse("Player origins are misconfigured", 500, {
        env,
        isFrame: true,
      });
    }

    const originUrl = originRequestUrl(incoming, route.surface, env);
    if (!originUrl) {
      return plainResponse("Origin is misconfigured", 500, {
        env,
        isFrame: route.isFrame,
      });
    }

    const upstreamOptions = {
      method: request.method,
      headers: upstreamRequestHeaders(request),
      redirect: "manual",
      cf: { cacheEverything: false },
    };
    // HTML frames must never be satisfied from or written to Cloudflare's
    // subrequest cache, even if a broad Cache Rule is added later.
    if (route.isFrame) upstreamOptions.cache = "no-store";
    let upstream;
    try {
      upstream = await fetch(originUrl, upstreamOptions);
    } catch (_) {
      return plainResponse("Origin request failed", 502, {
        env,
        isFrame: route.isFrame,
      });
    }

    // Player routes are not supposed to redirect. Relaying a redirect could
    // expose an auth/dashboard endpoint on the dedicated active-content host.
    if (upstream.status >= 300 && upstream.status < 400) {
      await discardBody(upstream);
      return plainResponse("Upstream redirect blocked", 502, {
        env,
        isFrame: route.isFrame,
      });
    }

    const responseType = upstream.headers.get("content-type") || "";
    if (route.isAsset && ACTIVE_RESPONSE_TYPE.test(responseType)) {
      const status = upstream.status === 404 ? 404 : 415;
      await discardBody(upstream);
      return plainResponse("Active asset response blocked", status, { env });
    }

    const headers = securityHeaders(new Headers(upstream.headers), {
      env,
      isFrame: route.isFrame,
      isAsset: route.isAsset,
      isSvg: route.isAsset && SVG_RESPONSE_TYPE.test(responseType),
    });
    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers,
    });
  },
};
