"""Run synthetic, intercepted-browser checks; no app, DB or network service."""
import json
from pathlib import Path
import subprocess

from scripts.player_html import force_base


PINNED = "https://classboard-player-test.invalid/game-asset/synthetic/"
PREFIX = '<!doctype html><html><head>'
SUFFIX = '</head><body><p>synthetic fixture</p></body></html>'
CASES = {
    "unicode-offset": 'İ' * 3000 + PREFIX + '<base href="/rogue">' + SUFFIX,
    "initial-bom": '\ufeff' + PREFIX + '<base href="/rogue">' + SUFFIX,
    "initial-bom-no-head": '\ufeff<!doctype html><html><body>game</body></html>',
    "long-quoted": PREFIX + '<base title="' + 'x>' * 20000 + '" href="/rogue">' + SUFFIX,
    "comment-head": '<!-- <head><base href="/comment"></head> -->' + PREFIX + '<base href="/rogue">' + SUFFIX,
    "script-string": PREFIX + '<script>window.literal = \'<base href="/script"><head>\';</script><base href="/rogue">' + SUFFIX,
    "script-double-escape": PREFIX + '<script><!--<script></script>const literal = \'<base href="/script">\';--></script><base href="/rogue">' + SUFFIX,
    "raw-text": PREFIX + '<title data-preserve>literal <base href="/title"></title><style data-preserve>/* <head><base href="/style"> */</style><base href="/rogue">' + SUFFIX,
    "textarea": PREFIX + '</head><body><textarea data-preserve><head><base href="/textarea"></textarea><base href="/rogue"></body></html>',
    "template": '<!doctype html><template data-preserve><head><base href="/inert"></head></template><head><base href="/rogue"></head>',
    "nested-template-content": PREFIX + '<template data-preserve><script>const literal = \'<base href="/script"></template>\';</script><!-- <base href="/comment"> --><template><base href="/nested"></template><base href="/inert"></template><base href="/rogue">' + SUFFIX,
    "svg-head": '<!doctype html><svg><head><base href="/svg"></head></svg><head><base href="/rogue"></head>',
    "svg-template": '<!doctype html><svg><template data-preserve><head><base href="/svg"></head></template></svg><head><base href="/rogue"></head>',
    "svg-cdata": '<!doctype html><svg data-preserve><![CDATA[</svg><base href="/literal"><head>]]></svg><head><base href="/rogue"></head>',
    "svg-foreign-object": '<!doctype html><svg><foreignObject><base href="/rogue"><p data-preserve>foreign text</p></foreignObject></svg><head></head>',
    "math-head": '<!doctype html><math><head><base href="/math"></head></math><head><base href="/rogue"></head>',
    "math-html-integration": '<!doctype html><math><mtext><base href="/rogue"><span data-preserve>math text</span></mtext></math><head></head>',
    "quoted-head": '<!doctype html><html><head title="a > b"><base href="/rogue">' + SUFFIX,
    "doctype-name-quote": '<!doctype "x><base href="/rogue">">',
    "doctype-public": '<!doctype html PUBLIC "identifier <base href=\'/inert\'>" "system"><head><base href="/rogue"></head>',
    "no-head": '<!doctype html><html><body><base href="/rogue"><p data-preserve>content</p></body></html>',
    "select-head": '<!doctype html><select><head></select><base href="/rogue">',
    "select-head-foreign-object": '<!doctype html><select><head></select><svg><foreignObject><base href="/rogue"></foreignObject></svg>',
    "frameset-head": '<!doctype html><frameset><head></frameset><base href="/rogue">',
    "table-head": '<!doctype html><table><head></table><base href="/rogue">',
    "body-head": '<!doctype html><body><head><base href="/rogue"><p data-preserve>content</p>',
}


def main():
    cases = [{"label": label, "original": source, "transformed": force_base(source, PINNED)}
             for label, source in CASES.items()]
    runner = Path(__file__).resolve().parent / "browser" / "verify-player-html.mjs"
    completed = subprocess.run(["node", str(runner)], input=json.dumps({"pinned": PINNED, "cases": cases}),
                               text=True, timeout=120, check=False)
    raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
