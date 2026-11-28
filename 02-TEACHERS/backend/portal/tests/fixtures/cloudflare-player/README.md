# Pinned Cloudflare player fixtures

These two files are safe, source-only copies of the reviewed sibling player
configuration. They make the Portal test suite reproducible from a clean clone
without depending on an unrelated local directory.

| File | SHA-256 |
|---|---|
| `player-worker.js` | `f428fe7a022327ebfb1b7fc1df14cb87fdb7f2d1ba2c0b26866f30d5e2853d02` |
| `wrangler.toml.example` | `1b05b79aafe453b8019483c14402b38c332459b9df941993896f8d5b6ed7f617` |

Tests assert these hashes before inspecting the security boundary. Updating a
fixture requires a new review and an explicit expected-hash change; generated
preview artefacts are never committed.
