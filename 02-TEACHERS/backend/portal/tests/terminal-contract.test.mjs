import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import test from "node:test";

const fixture = JSON.parse(fs.readFileSync(new URL("./fixtures/terminal-launch-capability.json", import.meta.url), "utf8"));

function b64url(value) {
  return Buffer.from(value).toString("base64url");
}

function verify(token) {
  const [header, payload, signature] = token.split(".");
  assert.ok(header && payload && signature);
  const expected = crypto.createHmac("sha256", fixture.secret)
    .update(`${header}.${payload}`)
    .digest("base64url");
  assert.equal(signature, expected);
  return {
    header: JSON.parse(Buffer.from(header, "base64url").toString("utf8")),
    claims: JSON.parse(Buffer.from(payload, "base64url").toString("utf8")),
  };
}

test("Node verifies the canonical Python capability", () => {
  const value = verify(fixture.token);
  assert.deepEqual(value.header, { alg: "HS256", kid: fixture.kid, typ: "JWT" });
  assert.deepEqual(value.claims, fixture.claims);
});

test("Node's Worker member order produces the reverse golden vector", () => {
  const header = b64url(JSON.stringify({ alg: "HS256", typ: "JWT", kid: fixture.kid }));
  const payload = b64url(JSON.stringify(fixture.claims));
  const signature = crypto.createHmac("sha256", fixture.secret)
    .update(`${header}.${payload}`)
    .digest("base64url");
  assert.equal(`${header}.${payload}.${signature}`, fixture.nodeToken);
  assert.deepEqual(verify(fixture.nodeToken).claims, fixture.claims);
});

test("capability claims remain five-minute, scoped, and environment-bound", () => {
  assert.equal(fixture.claims.exp - fixture.claims.iat, 300);
  assert.deepEqual(fixture.claims.scopes, [
    "preview:authorize",
    "snapshot:write",
    "terminal:connect",
    "workspace:control",
  ]);
  assert.equal(fixture.claims.iss, "https://classboardgames.com");
  assert.equal(fixture.claims.aud, "https://terminal.classboardgames.com");
});
