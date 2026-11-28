"""The game page layout the owner asked for on 6 Nov 2026.

- "Made to be shared" sits beside the game, under its details, instead of further down.
- Below the game, the comments sit beside the creator's other games and related games, shown as
  shorter cards so more of them fit. On phones the comments come first.
- "Popular now" stays on the home page only.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
APP = PORTAL / "app/static/revival/app.js"
CSS = PORTAL / "app/static/revival/styles.css"
LOOK = PORTAL / "app/static/revival/teachers-look.css"


def function_source(source, name):
    start = source.index(f"function {name}(")
    end = source.index("\nfunction ", start + 1)
    return source[start:end]


class GamePageLayoutTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_short_cards_and_the_community_block_in_node(self):
        source = APP.read_text()
        script = "\n".join(function_source(source, name) for name in ("gameCover", "card", "playButton", "bagButton", "gameShelf", "gameCommunity")) + r"""
const esc=v=>String(v??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
const T=(key)=>'<span>'+esc(key)+'</span>';
const onMain=false;
const text=(key,params={})=>key.replace(/\{(\w+)\}/g,(m,k)=>params[k]??m);
const A=(key,params={})=>'data-a="'+esc(key)+'" aria-label="'+esc(text(key,params))+'"';
const url=(page,params)=>'/'+page+'/'+esc((params&&(params.id||params.creator))||'');
const icon=name=>'<i class="ico-'+name+'"></i>';
const ageLabel=v=>esc(v);
const lessonUI={bag:{has:()=>false}},state={user:null};
const starBadge=g=>g.stars&&g.stars.count?'<p class="card-stars">'+g.stars.count+'</p>':'';
const creatorLine=g=>'<a class="creator-line">'+esc(g.display_name)+'</a>';
const link=(page,label)=>'<a class="text-link" href="/'+page+'">'+label+'</a>';
let commentsHTML='<section class="panel comments-panel" id="comments"></section>';const commentsPanel=()=>commentsHTML;
const game=n=>({id:n,slug:'g'+n,title:'Game '+n,summary:'Summary '+n,age_band:'5-6',classroom_mode:'Teams',display_name:'Teacher '+n,stars:{count:n}});
const full=card(game(1)),compact=card(game(2),'compact'),by=card(game(3),'compact-by');
const bare=card({id:20,slug:'g20',title:'Bare',summary:'',display_name:'Teacher 20'}),plain=card({...game(21),stars:{count:0}},'compact');
const mapped=[game(4),game(5),game(6)].map(card);
const page={username:'mslin',more_from_creator:[game(7),game(8)],related_games:[game(9)]};
console.log(JSON.stringify({
  full:{compact:/gcard compact/.test(full),desc:/card-desc/.test(full),creator:/creator-line/.test(full),tags:/class="tag/.test(full)},
  compact:{compact:/gcard compact/.test(compact),desc:/card-desc/.test(compact),creator:/creator-line/.test(compact),tags:/class="tag/.test(compact),title:/Game 2/.test(compact),stars:/card-stars/.test(compact)},
  by:{compact:/gcard compact/.test(by),desc:/card-desc/.test(by),creator:/creator-line/.test(by)},
  mapped:mapped.map(html=>/gcard compact/.test(html)),
  foot:{full:/<div class="card-foot"><a class="creator-line">[^]*<p class="card-stars">/.test(full),compact:/<div class="card-foot"><a class="creator-line">[^]*<p class="card-stars">/.test(compact),by:/<div class="card-foot"><a class="creator-line">/.test(by)},
  bare:{desc:/card-desc/.test(bare),meta:/card-meta/.test(bare),foot:/card-foot"/.test(bare)},
  plain:/card-foot/.test(plain),
  empty:[gameShelf('Related games',[],{id:'x'}),gameShelf('Related games',undefined,{id:'x'})],
  shelf:gameShelf('Related games',[game(1)],{id:'related-shelf-title',variant:'compact-by',note:'Shared subjects, categories or topic words.'}),
  community:gameCommunity(page),
  alone:gameCommunity({username:'mslin',more_from_creator:[],related_games:[]}),
  six:(gameShelf('More from this creator',[1,2,3,4,5,6].map(game),{id:'s'}).match(/<article /g)||[]).length,
  three:(gameShelf('More from this creator',[1,2,3].map(game),{id:'s'}).match(/<article /g)||[]).length,
  noComments:(commentsHTML='',gameCommunity(page))
}));"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["full"], {"compact": False, "desc": True, "creator": True, "tags": True})
        self.assertEqual(out["compact"], {"compact": True, "desc": True, "creator": True, "tags": False, "title": True, "stars": True},
                         "the short cards still name their maker, with no extra tags")
        self.assertEqual(out["by"], {"compact": True, "desc": True, "creator": True},
                         "related games keep a slim line naming their creator")
        self.assertEqual(out["mapped"], [False, False, False], "games.map(card) passes an index, which must never make cards short")
        self.assertEqual(out["foot"], {"full": True, "compact": True, "by": True},
                         "the creator and the merit cap share the bottom line of every card")
        self.assertEqual(out["bare"], {"desc": False, "meta": False, "foot": True},
                         "no empty description or tag rows take space on a card")
        self.assertTrue(out["plain"], "the short card retains its maker credit when no merits are available")
        self.assertEqual(out["empty"], ["", ""])
        self.assertNotIn("data-fit-rows", out["shelf"], "a shelf never hides a game to keep its rows even")
        self.assertEqual((out["six"], out["three"]), (4, 3), "at most four games on each shelf, and all of them when there are fewer")
        self.assertIn('aria-labelledby="related-shelf-title"', out["shelf"])
        community = out["community"]
        self.assertTrue(community.startswith('<div class="game-community"><section class="panel comments-panel"'),
                        "the comments come first, so phones and screen readers reach them straight after the game")
        side = community[community.index('<div class="community-side">'):]
        self.assertLess(side.index("More from this creator"), side.index("Related games"))
        self.assertEqual(out["alone"], '<section class="panel comments-panel" id="comments"></section>',
                         "without other games the comments stand alone, with no empty column")
        self.assertTrue(out["noComments"].startswith('<div class="game-community shelves-only"><div class="community-side">'),
                        "drafts have no comments: the shelves take the whole width instead of sitting beside an empty column")

    def test_made_to_be_shared_sits_beside_the_game_and_popular_now_stays_home(self):
        source = APP.read_text()
        page = function_source(source, "gamePage")
        self.assertIn('<div class="panel game-share">', page)
        self.assertIn('${intro}${player}${gameCommunity(g)}${sharing}${about}', page,
                      "comments follow the player in the reading order")
        self.assertNotIn("popularChart(", page)
        self.assertNotIn("api('popular')", page)
        self.assertIn("popularChart(chart,true)", function_source(source, "home"))
        css = LOOK.read_text()
        self.assertIn('"player info" "player share" "about about" "shelves comments"', css)
        self.assertIn('"info" "player" "comments" "share" "about" "shelves"', css)
        self.assertIn('repeat(4,minmax(0,1fr))', css)
        self.assertIn('repeat(2,minmax(0,1fr))', css)

    def test_cards_are_short_and_keep_the_whole_picture(self):
        # Owner, 6 Nov 2026: shorter cards with more of the card given to the picture.
        css = CSS.read_text()
        self.assertRegex(css, r"\.card-desc\{[^}]*min-height:0", "no space is kept for a missing description")
        chosen = LOOK.read_text()
        self.assertRegex(chosen, r"\.gcard \.card-desc[^\{]*\{[^}]*-webkit-line-clamp: 2")
        self.assertIn(".gcard .card-foot { flex-wrap: nowrap;", chosen)
        self.assertNotIn("T('Creator')", function_source(APP.read_text(), "creatorLine"))
        self.assertRegex(css, r"\.card-body h3 a\{[^}]*overflow-wrap:anywhere")
        self.assertNotRegex(css, r"\.card-body h3 a\{[^}]*overflow:hidden", "game titles remain readable")
        self.assertNotRegex(css, r"\.gcard\.compact \.thumb\{[^}]*aspect-ratio",
                            "the short cards show the whole 16:9 picture, not a cropped strip")
        self.assertIn(".gcard .thumb{display:block;aspect-ratio:16/9", css)


if __name__ == "__main__":
    unittest.main()
