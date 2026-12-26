"""Start a teacher's game before its thumbnail is taken, so the picture shows play and not the menu.

Used only by screenshot_browser.py, for hosted games, inside the disposable and offline capture browser. Nothing
here changes the game's files. It does what a player does: it presses the control that says Start, Play, Go or
OK (in the site's ten languages and a few more), types a name where one is asked, and otherwise clicks the game
or presses Space or Enter. Then it takes a few pictures while the game runs and chooses one.

The word lists and the choices are plain functions, so the tests check them without a browser. This module never
imports Playwright; it is handed a page.
"""
import io
import json
import re
import sys
import time
import unicodedata

# Words on a control that starts or continues a game, with a weight. Ten: it starts the game. Six: it moves on
# (a notice, a name form, the next step of a setup). Three: it may open the way (choose, close, skip).
START_WORDS = {
    10: ("start", "play", "begin", "go", "start game", "play game", "play now", "let's play", "lets play",
         "let's go", "lets go", "new game", "start playing", "start race", "start building", "tap to start",
         "click to start", "press start", "start the", "▶", "►", "⏵", "▷",
         "開始", "开始", "開始遊戲", "开始游戏", "開始玩", "开始玩", "出發", "出发", "進入遊戲", "进入游戏", "玩",
         "スタート", "はじめる", "始める", "プレイ", "ゲームスタート", "あそぶ",
         "시작", "게임 시작", "시작하기", "플레이",
         "начать", "старт", "играть", "начать игру",
         "bắt đầu", "chơi", "chơi ngay",
         "เริ่ม", "เริ่มเกม", "เล่น",
         "mula", "main", "mulakan", "mula main",
         "empezar", "comenzar", "jugar", "iniciar",
         "commencer", "jouer", "starten", "spielen", "los", "começar", "jogar"),
    6: ("continue", "next", "ready", "i'm ready", "im ready", "enter", "ok", "okay", "got it", "done", "let's",
        "lets",
        "繼續", "继续", "下一步", "確定", "确定", "好", "我知道了", "準備好了", "准备好了", "進入", "进入",
        "つぎへ", "次へ", "続ける", "다음", "확인", "계속", "далее", "продолжить", "ок", "готов",
        "tiếp tục", "tiếp", "đồng ý", "ต่อไป", "ตกลง", "teruskan", "seterusnya", "siguiente", "continuar",
        "listo", "suivant", "weiter", "próximo"),
    3: ("close", "skip", "dismiss", "accept", "choose", "select", "pick", "open",
        "easy", "normal", "medium", "beginner", "level 1", "簡單", "简单", "初級", "初级", "普通", "かんたん", "やさしい",
        "쉬움", "легко", "dễ", "ง่าย", "mudah", "fácil",
        "關閉", "关闭", "跳過", "跳过", "選擇", "选择", "閉じる", "スキップ", "닫기", "건너뛰기", "закрыть",
        "пропустить", "đóng", "bỏ qua", "ปิด", "ข้าม", "tutup", "langkau", "cerrar", "omitir"),
}
# A control with one of these words is never pressed: it explains, sets up sound or language, or leaves the game.
AVOID_WORDS = (
    "how to", "how", "help", "rule", "rules", "setting", "settings", "option", "options", "sound", "music", "mute",
    "unmute", "volume", "audio", "voice", "fullscreen", "full screen", "language", "about", "credit", "credits",
    "back", "quit", "exit", "home", "menu", "share", "download", "print", "edit", "delete", "remove", "reset",
    "studio", "admin", "login", "log in", "sign in", "sign up", "tutorial", "instruction",
    "instructions", "leaderboard", "high score", "high scores", "privacy", "cookie", "cookies", "install",
    "update",
    "說明", "说明", "規則", "规则", "設定", "设置", "音效", "音樂", "音乐", "聲音", "声音", "靜音", "静音", "全螢幕",
    "全屏", "語言", "语言", "關於", "关于", "返回", "離開", "离开", "分享", "下載", "下载", "列印", "打印", "編輯", "编辑",
    "刪除", "删除", "重設", "重置", "教學", "教学", "教師", "教师", "登入", "登录", "玩法",
    "遊び方", "あそびかた", "ヘルプ", "戻る", "방법", "설정", "도움말", "소리", "뒤로",
    "правила", "настройки", "помощь", "звук", "назад", "как играть",
    "hướng dẫn", "cài đặt", "âm thanh", "trở lại", "วิธีเล่น", "ตั้งค่า", "เสียง", "กลับ",
    "cara main", "tetapan", "bunyi", "kembali", "cómo jugar", "ajustes", "sonido", "volver", "reglas")
# These are avoided unless the control begins or ends with a start word: "Start learning" and "Teacher checks ▶"
# start the game; "Learn the actions", "Review" and "Teacher login" do not.
SOFT_AVOID_WORDS = ("learn", "review", "test", "teacher", "teachers", "practice tips")
# A countdown or a turn banner: the game is about to begin, so its picture waits.
COUNTDOWN_WORDS = ("next up", "get ready", "ready?", "are you ready", "go!", "準備", "准备", "預備", "预备", "倒數", "倒数",
                   "よーい", "준비", "приготовьтесь", "chuẩn bị", "เตรียม", "bersedia", "prepárate", "preparados")
# Words that show a game has ended: a picture with one of them on the screen is not chosen.
OVER_WORDS = (
    "game over", "you lose", "you lost", "you win", "you won", "try again", "play again", "final score", "results",
    "winner", "wins!", "the end", "well done", "congratulations", "time's up", "times up", "time up",
    "遊戲結束", "游戏结束", "再玩一次", "再來一次", "再来一次", "最終", "最终", "結果", "结果", "獲勝", "获胜", "時間到",
    "时间到", "ゲームオーバー", "もう一度", "게임 오버", "다시 하기", "결과", "игра окончена", "ещё раз", "еще раз",
    "результат", "trò chơi kết thúc", "chơi lại", "kết quả", "จบเกม", "เล่นอีกครั้ง", "ผลลัพธ์", "permainan tamat",
    "main lagi", "keputusan", "fin del juego", "jugar de nuevo", "resultados")

PRESS_AT = 3          # the lowest score that is pressed
PROMINENT = 0.01      # share of the screen a control must cover to be pressed once the game is under way
MAX_ACTIONS = 8       # presses, clicks and keys before the pictures
SETTLE_MS = 700       # after each action, before its picture
PLAY_AT = (1.0, 2.5, 4.0)  # seconds after the last action, for the pictures of play
MIN_CHANGE = 0.06     # share of the screen that must change for an action to count
EDGE_LEVEL = 24       # the parent's edge test (automatic_screenshots.edge_fraction)
MIN_EDGE_FRACTION = 0.001
PLAYER_NAME = "Player"
# A job with play may take this long in the browser; the worker waits PLAY_SECONDS + 15 for it.
PLAY_SECONDS = 80

_CJK = re.compile(r"[฀-๿぀-ヿ㐀-鿿가-힯豈-﫿]")


def normalise(text):
    """Lower case, one space between words, without the punctuation and emoji round a control's words."""
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" !?.,:;…~*-_–—()[]{}<>\"'«»“”‘’·•|/\\🎮🚀⭐✨🎉👉👈😀🙂🏁🔥💥⚡✅")


def _has(text, word):
    """A word inside a control's text: whole words for Latin script, anywhere for CJK and Thai."""
    if _CJK.search(word) or not re.search(r"[a-z0-9]", word):
        return word in text
    return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text) is not None


def _framed_by_start_word(text):
    return any(text == word or text.startswith(word + " ") or text.endswith(" " + word) for word in START_WORDS[10])


def _line_score(line):
    if any(_has(line, word) for word in SOFT_AVOID_WORDS) and not _framed_by_start_word(line):
        return -100, "avoid"
    for weight in sorted(START_WORDS, reverse=True):
        for word in START_WORDS[weight]:
            if _has(line, word):
                # A sentence that happens to contain "play" is not a button's label.
                length = len(line) if _CJK.search(line) else len(line.split())
                limit = 12 if _CJK.search(line) else 5
                return (weight if length <= limit else weight - 4), word
    return 0, ""


def words_score(text):
    """(weight, word): how strongly a control's own text asks to start the game. Negative: never press it.

    A control's text is read line by line: a card that says "Age 3 / 5 levels / Choose age" is scored by its
    best line. A word to avoid anywhere in it rules the control out."""
    lines = [normalise(line) for line in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return 0, ""
    if any(_has(line, word) for line in lines for word in AVOID_WORDS):
        return -100, "avoid"
    scores = [_line_score(line) for line in lines]
    if any(weight < 0 for weight, _ in scores):
        return -100, "avoid"
    return max(scores, key=lambda item: item[0])


def score(candidate, viewport=(1280, 720)):
    """A candidate is a dict from CANDIDATES_JS. Returns (score, weight, word); the weight is the words' alone."""
    if candidate.get("away") or candidate.get("disabled"):
        return -100, -100, "skip"
    weight, word = words_score(candidate.get("text", ""))
    if weight <= 0:
        return weight, weight, word
    value = weight
    width, height = viewport
    area = min(1.0, candidate["w"] * candidate["h"] / float(width * height))
    centre = abs(candidate["x"] + candidate["w"] / 2 - width / 2) / (width / 2)
    value += min(2.0, area * 40) + (1 - min(1.0, centre)) + (1 if candidate.get("native") else 0)
    if candidate["y"] + candidate["h"] < 0.08 * height and area < 0.01:
        value -= 2  # a small control in the top bar: settings and sound live there
    if not candidate.get("onscreen", True):
        value -= 1
    return value, weight, word


def pick(candidates, tried=(), viewport=(1280, 720)):
    """The control to press next, as {score, weight, word, candidate}, or None.

    tried: keys of controls already pressed without effect."""
    best = None
    for candidate in candidates:
        if key(candidate) in tried:
            continue
        value, weight, word = score(candidate, viewport)
        if weight >= PRESS_AT and value >= PRESS_AT and (best is None or value > best["score"]):
            best = {"score": value, "weight": weight, "word": word, "candidate": candidate}
    return best


def key(candidate):
    return (normalise(candidate.get("text", "")), round(candidate["x"] / 8), round(candidate["y"] / 8))


def prominent(candidate, viewport=(1280, 720)):
    """A control of real size: a small arrow or speaker icon inside a game is not a way into it."""
    return candidate["w"] * candidate["h"] >= PROMINENT * viewport[0] * viewport[1]


def symbol_only(text):
    """A control labelled only by a sign (▶, ›, a speaker), with no word or number on it."""
    return not re.search(r"[^\W_]", normalise(text).replace("▶", "").replace("►", ""))


def under_way(candidate):
    """Once the game is under way, a control labelled only by a sign is pressed only if it is of real size:
    the small ▶ arrows inside a game page through its questions or play a sound."""
    return prominent(candidate) or not symbol_only(candidate.get("text", ""))


def countdown(text, big=()):
    """True for a 'next up' or 'get ready' banner in the middle, or a lone 1 to 5 or Go in very large text."""
    lines = [normalise(line) for line in str(text or "").splitlines()]
    return any(normalise(token) in ("1", "2", "3", "4", "5", "go") for token in big) or any(
        _has(line, word) for line in lines for word in COUNTDOWN_WORDS)


def over(text):
    """True when the visible text says the game has ended."""
    text = normalise(text)
    return any(_has(text, word) for word in OVER_WORDS)


def _grey(png):
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        return image.convert("L").resize((160, 90), Image.BILINEAR)


def change(first, second):
    """Share of the screen that differs between two pictures."""
    from PIL import ImageChops
    histogram = ImageChops.difference(_grey(first), _grey(second)).histogram()
    return sum(histogram[24:]) / float(160 * 90)


def usable(png):
    """The parent's own test (automatic_screenshots.check_usable): not blank, solid or only a gradient."""
    from PIL import Image, ImageChops, ImageStat
    with Image.open(io.BytesIO(png)) as image:
        rgb = image.convert("RGB")
    if max(ImageStat.Stat(rgb.resize((160, 90))).stddev) < 2:
        return False
    small = rgb.resize((640, 360), Image.BILINEAR)
    width, height = small.size
    base = small.crop((0, 0, width - 1, height - 1))
    across = ImageChops.difference(base, small.crop((1, 0, width, height - 1)))
    down = ImageChops.difference(base, small.crop((0, 1, width - 1, height)))
    red, green, blue = ImageChops.lighter(across, down).split()
    histogram = ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()
    return sum(histogram[EDGE_LEVEL:]) / max(1, sum(histogram)) >= MIN_EDGE_FRACTION


def choose(frames):
    """Choose the picture. frames: dicts with png, stage ("title" or "play"), over, menu, usable.

    Returns (index, outcome). A picture of play always wins over the title screen, however busy the title is:
    the latest picture of play that is usable, does not show an end screen and no longer shows a start control.
    Then any usable picture of play without an end screen ("gameplay"). Then the first picture after the start,
    when every later one shows an end screen ("ended"). Otherwise the title, and the outcome says so.
    """
    # stuck: the screen still shows a start control that was pressed without effect (a game that asks for a code
    # the worker cannot know, say). That is a menu the game did not get past, whatever came before it.
    play = [i for i, frame in enumerate(frames)
            if frame["stage"] == "play" and frame["usable"] and not frame.get("stuck")]
    for rule in (lambda f: not f["over"] and not f["menu"] and not f.get("countdown"),
                 lambda f: not f["over"] and not f.get("countdown"), lambda f: not f["over"]):
        found = [i for i in play if rule(frames[i])]
        if found:
            return found[-1], "gameplay"
    if play:
        return play[0], "ended"
    titles = [i for i, frame in enumerate(frames) if frame["stage"] == "title" and frame["usable"]]
    return (titles[-1] if titles else None), "title"


CANDIDATES_JS = r"""() => {
  const width = innerWidth, height = innerHeight, found = [], elements = [];
  const pointer = el => { try { return getComputedStyle(el).cursor === 'pointer'; } catch (e) { return false; } };
  const visit = root => {
    for (const el of root.querySelectorAll('*')) {
      if (elements.length >= 400) return;
      if (el.shadowRoot) visit(el.shadowRoot);
      const tag = el.tagName.toLowerCase();
      const native = tag === 'button' || tag === 'summary' ||
        (tag === 'input' && /^(button|submit|image)$/i.test(el.type || ''));
      const role = (el.getAttribute('role') || '').toLowerCase() === 'button';
      const link = tag === 'a' && el.hasAttribute('href');
      const handler = ['onclick', 'onpointerdown', 'onpointerup', 'onmousedown', 'onmouseup', 'ontouchstart']
        .some(name => el.hasAttribute(name));
      const own = pointer(el) && !(el.parentElement && pointer(el.parentElement));
      if (!(native || role || link || handler || own)) continue;
      const style = getComputedStyle(el), box = el.getBoundingClientRect();
      if (box.width < 8 || box.height < 8 || style.visibility === 'hidden' || style.display === 'none' ||
          parseFloat(style.opacity || '1') < 0.05 || style.pointerEvents === 'none') continue;
      let text = (el.innerText || el.value || el.getAttribute('aria-label') || el.title || '').trim();
      if (!text) { const image = el.querySelector('img[alt]'); if (image) text = image.alt; }
      // A link may open another page of the game itself; anything else (another site, a file, a new tab) is away.
      let away = false;
      if (link) {
        const href = (el.getAttribute('href') || '').trim();
        if (!(href === '' || href.startsWith('#') || /^javascript:/i.test(href))) {
          try {
            const target = new URL(href, location.href);
            away = target.origin !== location.origin || el.target === '_blank' || !/\.html?$/i.test(target.pathname);
          } catch (e) { away = true; }
        }
      }
      const x = box.left + box.width / 2, y = box.top + box.height / 2;
      const onscreen = x >= 0 && y >= 0 && x < width && y < height;
      let covered = false;
      if (onscreen) {
        const hit = document.elementFromPoint(x, y);
        covered = !hit || !(hit === el || el.contains(hit));
      }
      if (covered) continue;
      elements.push(el);
      found.push({index: elements.length - 1, text: text.slice(0, 160), x: box.left, y: box.top,
                  w: box.width, h: box.height, native, link, away, onscreen,
                  disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true'});
    }
  };
  visit(document);
  Object.defineProperty(window, Symbol.for('cbg.capture.candidates'), {value: elements, configurable: true});
  return found;
}"""

# Where to press a control: its middle, once it is on the screen, and only if nothing covers it there.
POINT_JS = r"""i => {
  const el = (window[Symbol.for('cbg.capture.candidates')] || [])[i];
  if (!el || !el.isConnected) return null;
  let box = el.getBoundingClientRect();
  if (box.top < 0 || box.left < 0 || box.bottom > innerHeight || box.right > innerWidth) {
    el.scrollIntoView({block: 'center', inline: 'center'});
    box = el.getBoundingClientRect();
  }
  const x = box.left + box.width / 2, y = box.top + box.height / 2, hit = document.elementFromPoint(x, y);
  return {x, y, top: !!hit && (hit === el || el.contains(hit))};
}"""

SCRIPT_CLICK_JS = r"""i => {
  const el = (window[Symbol.for('cbg.capture.candidates')] || [])[i];
  if (!el || !el.isConnected) return false;
  el.click();
  return true;
}"""

INPUTS_JS = r"""() => {
  const empty = [];
  for (const el of document.querySelectorAll('input:not([type]), input[type=text], input[type=search]')) {
    const style = getComputedStyle(el), box = el.getBoundingClientRect();
    if (box.width < 20 || box.height < 10 || style.visibility === 'hidden' || style.display === 'none' ||
        el.disabled || el.readOnly || el.value.trim()) continue;
    empty.push(el);
  }
  Object.defineProperty(window, Symbol.for('cbg.capture.inputs'), {value: empty.slice(0, 4), configurable: true});
  return Math.min(empty.length, 4);
}"""

VISIBLE_TEXT_JS = r"""() => {
  // Large text in the middle of the screen only: an end screen says so there, while the same words on a
  // small control or in the top bar ("Who is the winner?") belong to the game in play.
  // asks: a question in large text anywhere on the screen. Many quizzes put it at the very top.
  const width = innerWidth, height = innerHeight, parts = [], big = [];
  let asks = false;
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let node, count = 0;
  while ((node = walker.nextNode()) && count < 3000) {
    count++;
    const text = node.nodeValue.trim();
    if (!text || !node.parentElement) continue;
    const el = node.parentElement, style = getComputedStyle(el), box = el.getBoundingClientRect();
    if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity || '1') < 0.05) continue;
    if (box.right <= 0 || box.bottom <= 0 || box.left >= width || box.top >= height || box.width < 2) continue;
    if (parseFloat(style.fontSize) >= 18 && /[?？]/.test(text)) asks = true;
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    if (parseFloat(style.fontSize) < 18 || x < 0.1 * width || x > 0.9 * width || y < 0.12 * height ||
        y > 0.92 * height) continue;
    parts.push(text);
    if (parseFloat(style.fontSize) >= 64 && x > 0.3 * width && x < 0.7 * width && text.length <= 4) big.push(text);
  }
  return {text: parts.join(' \n ').slice(0, 20000), big: big.slice(0, 8), asks};
}"""

CANVAS_JS = r"""() => {
  let best = null;
  for (const canvas of document.querySelectorAll('canvas')) {
    const box = canvas.getBoundingClientRect();
    const area = Math.max(0, Math.min(box.right, innerWidth) - Math.max(box.left, 0)) *
                 Math.max(0, Math.min(box.bottom, innerHeight) - Math.max(box.top, 0));
    if (!best || area > best.area) best = {area, x: box.left + box.width / 2, y: box.top + box.height / 2};
  }
  return best && best.area >= 0.2 * innerWidth * innerHeight ? best : null;
}"""

MARK_JS = "() => Object.defineProperty(window, Symbol.for('cbg.capture.page'), {value: 1, configurable: true})"


class Play:
    """One game's start and play, with a log of fixed labels (never the game's own text)."""

    def __init__(self, page, *, shoot, deadline, trial=False, origin=None):
        self.page, self.deadline, self.trial = page, deadline, trial
        self.origin = origin or "/".join(page.url.split("/")[:3])
        self.frames, self.actions, self.progressed, self.slow = [], [], False, False
        self.no_effect = set()

        def timed():
            started = time.monotonic()
            png = shoot()
            # A heavy 3D game in a browser without a graphics card: every picture costs seconds.
            self.slow = self.slow or time.monotonic() - started > 1.5
            return png
        self.shoot = timed
        page.evaluate(MARK_JS)

    @property
    def navigated(self):
        """True when another document replaced the page that was marked."""
        try:
            return self.page.evaluate("() => window[Symbol.for('cbg.capture.page')] !== 1")
        except Exception:
            return True

    def _follow(self):
        """None: the same page. "page": the game opened another page of its own, and play goes on there.

        "left": it went anywhere else, which this offline browser cannot show."""
        if not self.navigated:
            return None
        for state, wait in (("domcontentloaded", 5000), ("load", 3000)):
            try:
                self.page.wait_for_load_state(state, timeout=wait)
            except Exception:
                pass
        if not self.page.url.startswith(self.origin + "/"):
            return "left"
        self.page.wait_for_timeout(800)
        try:
            self.page.evaluate(MARK_JS)
        except Exception:
            return "left"
        return "page"

    def _left(self):
        return self.deadline - time.monotonic()

    def _state(self):
        try:
            found = self.page.evaluate(CANDIDATES_JS)
        except Exception:
            found = []
        try:
            text = self.page.evaluate(VISIBLE_TEXT_JS)
        except Exception:
            text = {"text": "", "big": []}
        return found, text

    def _frame(self, stage, png=None):
        png = png or self.shoot()
        found, text = self._state()
        best = pick([candidate for candidate in found if prominent(candidate)])
        start = key(best["candidate"]) if best and best["weight"] >= 10 else None
        # A banner that has stopped saying "3, 2, 1" may still be on the screen, fading: a picture that looks
        # like the countdown before it belongs to the countdown.
        previous = self.frames[-1] if self.frames else None
        counting = countdown(text["text"], text["big"]) or bool(
            previous and previous.get("countdown") and change(previous["png"], png) < 0.2)
        frame = {"png": png, "stage": stage, "over": over(text["text"]), "usable": usable(png),
                 "menu": start is not None, "start": start, "stuck": start is not None and start in self.no_effect,
                 "countdown": counting}
        self.frames.append(frame)
        return frame, found

    def _press(self, candidate, way="mouse"):
        """Press a control as a player taps it: at its middle. The second way runs the control's own click."""
        try:
            if way == "mouse":
                point = self.page.evaluate(POINT_JS, candidate["index"])
                if point and point["top"]:
                    self.page.mouse.click(point["x"], point["y"])
                    return True
            return bool(self.page.evaluate(SCRIPT_CLICK_JS, candidate["index"]))
        except Exception:
            return False

    def _type_names(self):
        try:
            count = self.page.evaluate(INPUTS_JS)
        except Exception:
            return 0
        for index in range(count):
            handle = self.page.evaluate_handle(
                "i => window[Symbol.for('cbg.capture.inputs')][i]", index).as_element()
            if handle is not None:
                try:
                    handle.fill(PLAYER_NAME if count == 1 else f"{PLAYER_NAME} {index + 1}", timeout=800)
                except Exception:
                    pass
        return count

    def _scroll(self, to=None):
        script = ("p => { const s = document.scrollingElement || document.documentElement;"
                  " if (p) { s.scrollLeft = p[0]; s.scrollTop = p[1]; } return [s.scrollLeft, s.scrollTop]; }")
        try:
            return tuple(self.page.evaluate(script, list(to) if to else None))
        except Exception:
            return (0, 0)

    def _fallback(self, done):
        """Click the game's canvas (or the middle of the page), then Space, then Enter."""
        for name in ("click", "Space", "Enter"):
            if name in done:
                continue
            done.add(name)
            if name == "click":
                try:
                    canvas = self.page.evaluate(CANVAS_JS)
                except Exception:
                    canvas = None
                x, y = (canvas["x"], canvas["y"]) if canvas else (640, 400)
                self.page.mouse.click(x, y)
                return "click:" + ("canvas" if canvas else "page")
            self.page.keyboard.press(name)
            return "key:" + name
        return None

    def log(self, item):
        self.actions.append(item)
        if self.trial:
            sys.stderr.write("CBG_PLAY:" + json.dumps(item) + "\n")

    def _act(self, before, threshold, presses, fallback):
        """One step towards the game. Returns (picture after it, whether it moved the game on), or None to stop."""
        found, _ = self._state()
        if self.progressed:
            found = [candidate for candidate in found if under_way(candidate)]
        best = pick(found, {k for k, count in presses.items() if count >= 2} | self.no_effect)
        position = self._scroll()
        if best is not None:
            typed = self._type_names()
            control = key(best["candidate"])
            # The first press is a player's tap. When it does nothing, the control's own click is run once: a
            # page busy drawing 3D can miss a tap.
            way = "mouse" if presses.get(control, 0) == 0 else "script"
            pressed = self._press(best["candidate"], way)
            presses[control] = presses.get(control, 0) + 1
            label = "press:" + best["word"] + (" by script" if way == "script" else "") + (
                " after typing a name" if typed else "")
        else:
            if self.progressed:
                return None  # nothing left that starts anything: this is the game
            label, control = self._fallback(fallback), None
            if label is None:
                return None
            pressed = True
        self.page.wait_for_timeout(SETTLE_MS)
        moved_to = self._follow()
        if moved_to == "left":
            self.log({"action": label, "result": "left the game page"})
            return None
        if control is None and moved_to is None and self._scroll() != position:
            self._scroll(position)  # Space and Enter scroll a page: that is not the game starting
            self.page.wait_for_timeout(150)
        after = self.shoot()
        moved = change(before, after)
        if best is not None and best["weight"] >= 10 and moved_to is None and moved < threshold and self._left() > 12:
            self.page.wait_for_timeout(1500)  # some games take a moment to leave their title screen
            after = self.shoot()
            moved = change(before, after)
        still = False
        if control is not None and moved_to is None:
            still = control in {key(candidate) for candidate in self._state()[0]}
        # A press that leaves its own control on the screen has not started anything, however much the
        # background moved. One whose control is gone has, even when little else changed (a countdown on the
        # same background). A new page of the game always counts.
        gone = control is not None and moved_to is None and not still
        progress = pressed and (moved_to == "page" or (gone and moved >= 0.02)
                                or (moved >= threshold and not (still and moved < 0.3)))
        self.log({"action": label, "change": round(moved, 3), "progress": progress,
                  **({"new_page": True} if moved_to == "page" else {})})
        if control is not None and not progress and presses.get(control, 0) >= 2:
            self.no_effect.add(control)
        return after, progress

    def run(self):
        first = self.shoot()
        self.page.wait_for_timeout(400)
        title, _ = self._frame("title")
        threshold = max(MIN_CHANGE, 2 * change(first, title["png"]) + 0.02)
        before, presses, fallback = title["png"], {}, set()
        for _ in range(MAX_ACTIONS):
            if self._left() < 8:
                break
            step = self._act(before, threshold, presses, fallback)
            if step is None:
                break
            after, progress = step
            if progress:
                self.progressed, before = True, after
                self._frame("play", after)  # kept, in case a later step leaves the page
        if self.progressed:
            self._watch(presses)
        for frame in self.frames:
            # A start control found to do nothing later makes every picture that shows it a stuck menu.
            frame["stuck"] = frame["start"] is not None and frame["start"] in self.no_effect
        chosen, outcome = choose(self.frames)
        if outcome == "title" and not presses and not self.progressed:
            outcome = "as-loaded"  # nothing on the screen asked to be pressed: this may already be the game
        self.log({"outcome": outcome})
        return (self.frames[chosen]["png"] if chosen is not None else None), outcome

    def _watch(self, presses):
        """Pictures while the game runs. A turn banner or a second start ("Next up: Team 1 - Go!") is pressed."""
        extra, waits = 2, 3
        started, schedule = time.monotonic(), list(PLAY_AT[1:2] if self.slow else PLAY_AT)
        while schedule and self._left() >= 3:
            if self._follow() == "left":
                return
            wait = schedule.pop(0) - (time.monotonic() - started)
            if wait > 0:
                self.page.wait_for_timeout(int(wait * 1000))
            if self._follow() == "left":
                return  # it left during the wait: whatever is on the screen now is not the game
            frame, found = self._frame("play")
            self.log({"picture": round(time.monotonic() - started, 1), "over": frame["over"],
                      "menu": frame["menu"], "stuck": frame["stuck"], "usable": frame["usable"],
                      "countdown": frame["countdown"]})
            if frame["countdown"] and waits and not schedule and self._left() > 6:
                waits -= 1
                schedule.append(time.monotonic() - started + 2.0)  # the game begins in a moment: look again
            best = pick([candidate for candidate in found if prominent(candidate) and under_way(candidate)],
                        set(presses) | self.no_effect)
            if frame["menu"] and extra and best and best["weight"] >= 10 and self._left() > 10:
                extra -= 1
                control = key(best["candidate"])
                presses[control] = presses.get(control, 0) + 1
                self._press(best["candidate"])
                self.log({"action": "press:" + best["word"], "while": "playing"})
                self.page.wait_for_timeout(SETTLE_MS)
                started, schedule = time.monotonic(), list(PLAY_AT[1:2] if self.slow else PLAY_AT)

# Teachers.games only. A false negative leaves a teacher free to supply a screenshot.
# No guessed clicks, forms, consent actions, names, links, or blind keyboard events.
GAMEPLAY_MS = 2500
GAME_CONTROLS = (frozenset(START_WORDS[10]) - {"go", "start the", "▶", "►", "⏵", "▷"}) | {
    "start belt", "start the game", "start round", "start quiz", "start adventure",
    "play solo", "single player", "one player", "start level", "play level 1",
    "easy", "medium", "normal", "beginner", "level 1", "easy mode", "single player game",
    "簡單", "简单", "初級", "初级", "かんたん", "쉬움", "легко", "dễ", "ง่าย", "mudah", "fácil",
}
GUARDED_SCREEN = r"""() => {
  const visible = e => {
    const b = e.getBoundingClientRect(), s = getComputedStyle(e);
    return b.width >= 8 && b.height >= 8 && b.bottom > 0 && b.top < innerHeight &&
      b.right > 0 && b.left < innerWidth && s.visibility === 'visible' &&
      s.display !== 'none' && Number(s.opacity) >= .05;
  };
  const shown = q => Array.from(document.querySelectorAll(q)).filter(visible);
  const unsafe = 'a, area, form, label, input, select, textarea, [contenteditable], [form], [formaction], '+
      '[download], [target], [role=link], [role=alertdialog], iframe, [aria-haspopup], nav';
  const controls = [];
  for (const el of shown('button, [role=button]')) {
    const b = el.getBoundingClientRect(), x = b.x + b.width/2, y = b.y + b.height/2;
    const hit = document.elementFromPoint(x,y);
    if (!hit || !el.contains(hit)) continue;
    const text = (el.innerText || el.getAttribute('aria-label') || el.title || '').trim();
    const blocked = !!(el.disabled || el.form || el.closest(unsafe) || el.querySelector(unsafe) ||
        hit.closest(unsafe) || el.matches(':disabled,[aria-disabled=true]'));
    controls.push({text:text.slice(0,120), x,y, area:b.width*b.height, blocked});
    if (controls.length >= 200) break;
  }
  const canvas = shown('canvas').some(e => {
    const b=e.getBoundingClientRect();
    return b.width*b.height >= .2*innerWidth*innerHeight;
  });
  const game = shown('[role=grid],[data-game-board],[data-score],[data-question],'+
    '[class*=board i],[class*=score i],[class*=puzzle i],[class*=timer i],[class*=question i],'+
    '[id*=board i],[id*=score i],[id*=timer i],[id*=question i],[id*=quiz i],[id*=round i],'+
    '[id*=race i],[id*=mapcards i],[id*=lab i],[id*=belt i],[id*=grid i]').length;
  return {controls, canvas, game,
    blocked: window.__captureDialog || !!shown('input:not([type=range]), textarea, select, form, '+
      '[contenteditable=true], [role=alertdialog], iframe, article, video, audio[controls], [aria-busy=true]').length};
}"""


def _game_label(text):
    return normalise(text).strip("▶►▷⏵️ ")


def _guarded_start(screen):
    choices = [item for item in screen["controls"] if not item["blocked"]
               and _game_label(item["text"]) in GAME_CONTROLS]
    return max(choices, key=lambda item: (_game_label(item["text"]) in START_WORDS[10], item["area"]),
               default=None)


def _has_menu(screen):
    # A prominent unresolved start button, including a disabled one, is a menu.
    return any(_game_label(c["text"]) in GAME_CONTROLS or
               c["area"] >= 9000 and words_score(c["text"])[0] >= 10 for c in screen["controls"])


def verified_play(player):
    """Return an in-play frame, or none if the start cannot be established safely.

    Same-page teacher games only. Assess the UI again after each click. The final
    screenshot comes after a full uninterrupted interval without a visible menu.
    """
    page = player.page

    def inspect():
        if player.navigated or not page.url.startswith(player.origin + "/"):
            return None
        screen = page.evaluate(GUARDED_SCREEN)
        text = page.evaluate(VISIBLE_TEXT_JS)
        if screen["blocked"] or over(text["text"]):
            return None
        screen["countdown"] = countdown(text["text"], text["big"])
        # Once a start button was pressed, a question at the top edge counts as well.
        screen["question"] = bool(re.search(r"[?？]", text["text"]) or (pressed and text.get("asks")))
        return screen

    before = player.shoot()
    pressed = set()
    countdown_steps = 0
    while player._left() > GAMEPLAY_MS / 1000 + 2:
        screen = inspect()
        if not screen:
            break
        control = _guarded_start(screen)
        if control:
            label = _game_label(control["text"])
            if len(pressed) >= MAX_ACTIONS or label in pressed:
                break
            # Re-query before tapping, to avoid a button which moved or became a form.
            current = page.evaluate(GUARDED_SCREEN)
            if current["blocked"] or _guarded_start(current) != control:
                break
            page.mouse.click(control["x"], control["y"])
            pressed.add(label)
            player.log({"action": "start", "step": len(pressed)})
            page.wait_for_timeout(SETTLE_MS)
            continue
        if screen["countdown"]:
            countdown_steps += 1
            if countdown_steps > 12:
                break
            page.wait_for_timeout(SETTLE_MS)
            continue
        if _has_menu(screen):
            break
        page.wait_for_timeout(GAMEPLAY_MS)
        after = inspect()
        if not after:
            break
        if _guarded_start(after) or after["countdown"]:
            continue
        if _has_menu(after):
            break
        active = sum(not c["blocked"] for c in after["controls"])
        board = after["game"] or (after["question"] and active >= 2)
        # Auto-running games need an actual game surface plus controls. Motion
        # alone could be a cover animation or an advertisement.
        if pressed:
            if not (board or after["canvas"]):
                break
        elif not (board and active >= 2):
            break
        image = player.shoot()
        if player.navigated or not usable(image) or (pressed and change(before, image) < 0.02):
            break
        player.log({"outcome": "gameplay", "settled_ms": GAMEPLAY_MS, "actions": len(pressed)})
        return image
    return None
