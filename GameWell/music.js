// Game Well's optional score. Limit it to this visit and create no audio
// graph until someone explicitly enables the music in Settings.
const Audio = window.AudioContext || window.webkitAudioContext;
const panel = document.querySelector('#panel-layer');
const player = document.querySelector('#game-layer');
const label = {
  en:'Music', 'zh-Hant':'音樂', 'zh-Hans':'音乐', es:'Música', ru:'Музыка',
  vi:'Nhạc', th:'ดนตรี', ms:'Muzik', ko:'음악', ja:'音楽',
};

// Eight bars with a second ending. The bass anchors a soft mallet figure,
// with a little swing on the offbeats and space for the game’s own cues.
const chords = [
  [38,57,61,64,66], [38,57,62,64,69], [35,54,57,62,66], [35,57,61,62,66],
  [31,55,59,62,69], [31,54,57,62,67], [33,55,59,64,69], [33,57,61,64,66],
];
const melody = [
  [78,0,0,76,74,0,0,69], [0,71,74,0,0,0,0,0],
  [0,74,0,78,81,0,0,76], [78,0,0,0,0,0,0,0],
  [83,0,81,0,78,0,0,74], [0,76,0,78,74,0,0,0],
  [76,0,0,74,71,0,69,0], [0,0,0,0,0,0,0,0],
  [0,69,74,0,76,0,78,0], [81,0,0,0,78,0,76,0],
  [0,0,74,0,71,0,0,69], [0,71,0,0,0,0,0,0],
  [71,0,74,0,81,0,0,78], [76,0,0,74,0,0,0,0],
  [0,69,71,0,76,0,74,0], [0,0,0,0,0,0,0,0],
];
const masterMuted = () => window.__portal?.bus?.audio?.()?.muted === true;
let enabled = false;
let score;

function makeScore() {
  const ctx = new Audio();
  const mix = ctx.createGain();
  const echo = ctx.createDelay(1);
  const send = ctx.createGain();
  echo.delayTime.value = 0.45;
  send.gain.value = 0.15;
  mix.gain.value = 0;
  mix.connect(ctx.destination);
  send.connect(echo).connect(mix);
  let timer, next, step = 0, running = false;

  function note(time, midi, level, duration, tone = 'sine', repeat = false) {
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.type = tone;
    osc.frequency.value = 440 * 2 ** ((midi - 69) / 12);
    gain.gain.setValueAtTime(0,time);
    gain.gain.linearRampToValueAtTime(level,time + .024);
    gain.gain.exponentialRampToValueAtTime(.00001,time + duration);
    osc.connect(gain).connect(mix);
    if (repeat) gain.connect(send);
    osc.start(time);
    osc.stop(time + duration + .02);
  }
  function tick() {
    // Drop elapsed beats after a long frame instead of playing a burst.
    const now = ctx.currentTime;
    if (next < now) next = now + .04;
    while (next < now + .48) {
      const bar = Math.floor(step / 8), i = step % 8;
      const c = chords[bar % 8], time = next + (i % 2) * .021;
      if (i === 0 || i === 4) note(time, c[0] + (i === 4 ? 7 : 0), .047, 1.42);
      const key = [1,3,2,4,3,1,4,2][i];
      if ((bar + i) % 5) note(time, c[key], i%2 ? .016 : .029, .87, 'triangle');
      const pitch = melody[bar][i];
      if (pitch) {
        note(time, pitch, .05, 1.34, 'sine', true);
        note(time, pitch + 12, .009, .45);
      }
      step = (step + 1) % 128;
      next += .30;
    }
  }
  function play(yes) {
    if (yes === running) return;
    running = yes;
    clearTimeout(timer);
    clearInterval(timer);
    mix.gain.cancelScheduledValues(ctx.currentTime);
    mix.gain.setTargetAtTime(yes ? .55 : 0,ctx.currentTime,yes ? .10 : .029);
    if (yes) {
      ctx.resume().catch(disable);
      // A short fade may leave the next note queued in the suspended graph.
      next = Math.max(next || 0, ctx.currentTime + .06);
      tick();
      timer = setInterval(tick,155);
    } else {
      timer = setTimeout(() => ctx.suspend().catch(()=>{}),230);
    }
  }
  return {play};
}

function refresh() {
  const playing = enabled && !masterMuted() && !document.hidden && player.hidden &&
    !document.body.classList.contains('field-open') && !document.querySelector('.quick-room[open]');
  score?.play(playing);
  for (const b of panel.querySelectorAll('[data-well-music]')) {
    b.disabled = b.dataset.wellMusic === 'on' && masterMuted();
    b.setAttribute('aria-pressed',String(enabled === (b.dataset.wellMusic === 'on')));
  }
}

function disable() {
  enabled = false;
  refresh();
}

function addMusic() {
  const row = panel.querySelector('.session-settings .full-row');
  const sound = row?.previousElementSibling;
  if (sound?.matches('.settings-toggle:not(.well-music)')) {
    // Reuse the site's own localized On/Off text and keyboard affordances.
    const control = sound.cloneNode(true);
    control.classList.add('well-music');
    const name = label[document.documentElement.lang] || label.en;
    const icon = control.querySelector('.setting-icon');
    icon.removeAttribute('style');
    icon.textContent = '♫';
    control.querySelector('.setting-name span').textContent = name;
    control.querySelector('.segmented').setAttribute('aria-label', name);
    control.querySelectorAll('button').forEach((button,index) => {
      button.dataset.wellMusic = index === 0 ? 'on' : 'off';
      button.addEventListener('click', () => {
        if (index) return disable();
        try {
          score ||= makeScore();
          enabled = true;
          refresh();
        } catch { disable(); }
      });
    });
    row.before(control);
  }
  refresh();
}

if (Audio && panel && player) {
  new MutationObserver(addMusic).observe(panel, {childList:true});
  const pauses = new MutationObserver(refresh);
  pauses.observe(player, {attributes:true,attributeFilter:['hidden']});
  pauses.observe(document.body, {attributes:true,attributeFilter:['class']});
  // The quick-games dialog may be mounted after this module starts.
  pauses.observe(document.documentElement, {subtree:true,attributes:true,attributeFilter:['open']});
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pagehide', () => score?.play(false));
  window.addEventListener('pageshow', refresh);
  addMusic();
}
