# The connector: a tool posts a finished game in the teacher's name

Built for release 3.5.4 on 28 December 2026, on the owner's wish: a tool that has made a game should be able to put it on Teachers.games by itself, in the name of the teacher who uses it. It speaks the Model Context Protocol (MCP), which Claude, ChatGPT, Lovable and others call a connector, a plugin or an MCP server.

It is switched off. `TEACHERS_CONNECTOR_OPEN="1"` opens it. That is a change to the live site and needs the owner's clear yes.

## What a teacher does

1. Account menu, **Connected tools** (`/settings/connections`). The page shows the address `https://teachersgames.org/mcp` with a button that copies it, and where each tool keeps its connectors.
2. In the tool: add an own connector and paste the address.
3. The tool sends the teacher to `/connect/allow`. They sign in as always, see which tool asks and where the answer goes, choose what may happen with the games, and press **Allow** or **Not now**.
4. From then on one sentence in the tool is enough: "Post this game on Teachers.games."

The choice in step 3 has no answer ticked in advance. **Put them online at once** is also the teacher's confirmation that the games are theirs or may be shared, under CC BY 4.0 like the usual choice of the publish form. **Keep them as drafts** never makes anything public. **Disconnect** on the same page as in step 1 ends a connection at once. So does a changed password.

## What a tool can do

| Tool | What it does |
|---|---|
| `post_game` | A new game: one complete HTML page of at most 8 MB, or the link of a game that is published already. |
| `update_game` | A new version of one of the teacher's own games. The older versions stay. |
| `my_games` | Numbers, addresses and states of the teacher's own games, drafts included. |

A tool cannot delete, hide or rename a game, and it sees no password, no email address and nobody else's drafts. Keep it so.

The privacy page has a section **Connected tools** in all ten languages, as long as the connector is open. It says what we store about a connection and what a tool gets to see. Whoever changes one of the two changes that section too; `checks/connector_test.py` compares it with the columns of the table.

A game goes through the publish form's own functions in `app/routes/dashboard.py` (`_read_new_game`, `_store_new_game`, `_add_version`): the same check of the page, the same check for copyright signs, the same review of unknown links, the same picture worker, the same place in the Game Well. A game that is held stays invisible, and the tool is told so in plain words.

A program writes these calls. Sending a page again costs it minutes, so it hears about everything that is wrong at once. A slip in a field that only describes the game (a subject we do not have, an impossible age) is left out with a note. A slip in a field that decides what is posted, under which licence, or who sees it, is refused. The same page with the same name is not posted twice.

## The addresses

| Address | For | What it is |
|---|---|---|
| `/mcp` | tools | the protocol itself, POST only |
| `/.well-known/oauth-protected-resource`, the same with `/mcp` | tools | where the sign-in is |
| `/.well-known/oauth-authorization-server` | tools | how the sign-in works |
| `/connect/register`, `/connect/token`, `/connect/revoke` | tools | register, get and renew keys, say goodbye |
| `/connect/allow` | teachers | the question and its two buttons |
| `/settings/connections` | teachers | the list, the address, how to connect |

The first four rows neither read nor set a cookie. Who is asking follows from the key alone, so they need no form guard, and no web page can act through them with a teacher's sign-in. nginx needs no new rule: it hands everything except `/.well-known/acme-challenge/` to the application already.

Files: `app/routes/connector.py` (the protocol and the machine side of the sign-in), `app/routes/connector_tools.py` (the three tools), `app/routes/connected_tools.py` (the teacher's pages and the list of tools), `app/services/connections.py` (who may post, keys), `app/static/revival/connected-tools.css`, `app/templates/connect/`, `app/templates/dashboard/connected_tools.html`, step 30 in `app/migrations.py`.

## The protocol

Every version since the protocol has this form is answered: 2025-03-26, 2025-06-18 and 2025-11-25, which begin with `initialize`, and 2026-07-28, where each request says for itself which version it speaks. There is no session in either case, so any worker can answer any request. The answers are plain JSON, never a stream.

Whatever goes wrong inside a tool is an answer that the tool can read (`isError`), never a 401 or 403: those would send the teacher to the sign-in again. Every tool says in `_meta.securitySchemes` that it needs a sign-in, because [ChatGPT](https://developers.openai.com/apps-sdk/build/auth) asks for that.

## The sign-in

OAuth 2.1 with PKCE (S256 only), as the protocol asks for it. A tool registers by itself (RFC 7591).

- **A tool that registers leaves nothing behind.** Its number is its own data with the site's signature on it, so strangers cannot fill the database. The first row is written when a signed-in teacher presses Allow.
- **Keys are stored as SHA-256 only.** A code works once, for two minutes. An access key works for an hour. A renewal key works once, for 90 days, and gives a new one. A used one that comes back later than a minute means that somebody has a copy: the whole connection ends.
- **The page with the Allow button always comes**, also for a tool that was allowed before. Anybody can register a tool here under any name, so the page shows the host the answer goes to. For the hosts in `connections.KNOWN` it shows our name for the tool. For all others it says "A tool that calls itself …", warns, and asks for one more tick. `KNOWN` holds exact hosts, never "and everything below": people publish their own pages at addresses like `my-page.v0.app`. Claude and ChatGPT also show pages of their users on their own host, so for these two only the address where their sign-in ends counts (`SIGN_IN_ENDS`), as [OpenAI](https://developers.openai.com/apps-sdk/build/auth) and [Claude](https://claude.com/docs/connectors/building/authentication) document it.
- **Every teacher reads "Allow it only if you started this yourself just now."** Somebody could begin the sign-in in a tool of their own and send the teacher that link. No warning about the tool would come then, because the tool is a real one.
- **The site sends nobody to a stranger's address on its own.** A faulty question from an unknown host ends on a page with a button.
- **A connection belongs to one address.** When the site moves to another domain, every teacher connects once more.
- **Rotating `SECRET_KEY`** makes the tools register again. Connections that exist go on until the tool asks for something with its old number; then it registers again and the teacher presses Allow once more.
- **A question has to fit through nginx.** nginx drops an answer whose header is longer than 4,096 bytes, and the question travels in one. `connections.LONGEST` keeps it below that; 1,000 characters of `state` always fit. `deploy/vps/gunicorn.conf.py` allows request lines of 8,190 bytes for the same reason.

Limits for one teacher: 20 connections, 30 presses of Allow an hour, 20 games and new versions an hour. Links count together with those of the publish form: 10 in ten minutes.

## Which tools can use it

Read in the tools' own help pages on 28 December 2026. Menus and plans change, so look again before the page or a guide is changed.

| Tool | Who can add an own connector | Source |
|---|---|---|
| Claude | every plan; in a team its owner adds it first | [Claude](https://claude.com/docs/connectors/custom/remote-mcp) |
| ChatGPT | Business, Enterprise and Edu, in the browser, by an administrator; personal plans are not confirmed | [OpenAI help](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-connectors), [developer page](https://developers.openai.com/api/docs/guides/developer-mode) |
| Lovable | every plan, unless an administrator switched it off | [Lovable](https://docs.lovable.dev/integrations/custom-mcp) |
| Base44 | Builder plan or higher, by the owner or an administrator of the workspace | [Base44](https://docs.base44.com/documentation/account-and-billing/setting-up-a-custom-mcp) |
| Replit | the page names no plan | [Replit](https://docs.replit.com/build/connect-via-mcp) |
| Bolt | the page names no plan | [Bolt](https://support.bolt.new/building/using-bolt/connect-mcp) |
| v0 | the page names no plan | [v0](https://v0.app/docs/MCP) |
| Gemini app | only adults in the United States with a personal account in English | [Google](https://support.google.com/gemini/answer/17209137) |

None was found for YouWare, Google AI Studio and Websim, or for the places that only keep finished pages (Netlify Drop, Cloudflare Pages, tiiny.host, GitHub Pages, EdgeOne Pages). There a teacher pastes the link of the game into the publish form, as before.

**A tool more:** add its exact host to `connections.KNOWN`, its place to `PLACES` in `routes/connected_tools.py`, and its logo to `static/revival/assets/tool-logos/`. A tool that is missing works too; the teacher sees the warning and ticks one box more.

## Opening, closing, going back

Open it with this line in the settings file, and restart:

```
TEACHERS_CONNECTOR_OPEN="1"
```

`TRUST_PROXY=1` has to be set, as it is in `deploy/vps/teachers-games.service`. Then look at three things from outside:

```bash
curl -s https://teachersgames.org/.well-known/oauth-protected-resource/mcp
curl -s https://teachersgames.org/.well-known/oauth-authorization-server
curl -s -i -X POST https://teachersgames.org/mcp -H "Content-Type: application/json" -d '{}' | head -20
```

The first two are JSON documents that name `https://teachersgames.org`. The third answers 401 with a `WWW-Authenticate` line that points to the first one. If a guard against bots answers instead (a page with a puzzle, or 403), no tool can connect: the addresses in the first four rows of the table above need an exception there.

**Closing at once:** `TEACHERS_CONNECTOR_OPEN="0"` and a restart. The two documents answer 404 then, the POST gets the same 400 as any other form without its guard, no page speaks of the connector, and the connections are still there when it is opened again. Games that came through it are ordinary games and stay.

**One connection:** the teacher's own button. For staff: while an account is suspended, its tools can do nothing. When it is active again, they go on.

**The tables:** `scripts/rollback_connector_tables.py` looks, saves and drops exactly the two tables of step 30. Older code ignores them, so a code rollback does not need it.

`scripts/install_evacuated.py` does not carry this setting to a new server. Set it there by hand.

## What was tried, and what was not

`checks/connector_test.py` goes through all of this with made-up teachers: the closed switch, false questions, used, stolen and expired keys, other people's games, held games, limits, broken messages, long questions and nonsense in every field. The official client library of the protocol (1.27.0, up to version 2025-11-25) signed in and used all three tools on a site on this Mac.

`GameWell/prototype.py` on Ringer opens the connector on a made-up site and starts a small pretend tool next to it, `GameWell/pretend_tool.py`. `prototype_qa.py` follows its game from the Allow button to the Games page and to a window of the Game Well.

Not tried, because it needs the live address: Claude, ChatGPT and the other hosted tools. They connect from their own servers and cannot reach a Mac. Version 2026-07-28 was only tried with our own test program. Step 30 ran on SQLite only, not on MariaDB.
