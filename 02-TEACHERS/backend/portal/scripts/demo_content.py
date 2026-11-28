"""Curated demo source paths and classroom prompts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SHARED_MAC = Path("/Volumes/Ringer/Webmastering/CLASSBOARD-TEACHERS-ECOSYSTEM")
SMALL_MAC = Path.home() / "VibeCoding/!~Sandbox/Claude Code/!CBG/Classroom-Games-v1.0.1"

# Order for a compact demo. The catalogue is the source of every game's copy.
DEFAULT_GAMES = (
    "bomb-game", "conveyor-quest", "tug-of-war", "dice-game", "gold-gang", "spelling-beetle-clash",
    "wonder-windfall", "sky-ring-race", "number-please", "conveyor-quest-kindergarten", "castle-builder-brandless",
    "supermarket-run", "rule-runner", "taipei-bowling-hall", "delve", "dolch",
)

# Two approved contract examples, followed by short original classroom Lessons.
EXAMPLES = ("shape-01-words.sharedLesson.json", "shape-03-questions.storedLesson.json")
LESSONS = (
    ("Weather words", "en", "WORDS", "sunny\ncloudy\nrainy\nwindy\nfoggy\nsnowy"),
    ("Animals around us", "en", "WORDS", "cat\ndog\nfrog\nduck\nhorse\nrabbit"),
    ("Yesterday and Today", "en", "SENTENCES", "I ___ to school yesterday. | walked\nWe ___ in the park. | played\nThey ___ a bird. | saw"),
    ("Numbers to twenty", "en", "WORDS", "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\nten\neleven\ntwelve\nthirteen\nfourteen\nfifteen\nsixteen\nseventeen\neighteen\nnineteen\ntwenty"),
    ("水果", "zh-TW", "WORDS", "蘋果\n香蕉\n葡萄\n西瓜\n橘子"),
    ("Check this word", "en", "WORDS", "apple@example.test\napple\npear\npeach\nplum\ngrape"),
)
