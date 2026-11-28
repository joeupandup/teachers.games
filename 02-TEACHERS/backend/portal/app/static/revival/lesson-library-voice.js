'use strict';

(() => {
  const entry = document.querySelector('[data-library-entry]');
  if (!entry) return;
  const clips = JSON.parse(entry.dataset.lessonVoiceClips || '[]');
  let audio, current, clicked, sequence = 0;

  function stop() {
    sequence++;
    const previous = current;
    current = undefined;
    if (previous) previous.stop();
    if (clicked) clicked.setAttribute('aria-pressed', 'false');
    clicked = undefined;
  }

  entry.addEventListener('click', async event => {
    const button = event.target.closest('[data-lesson-line-audio]');
    if (!button) return;
    const repeat = button === clicked;
    stop();
    if (repeat) return;
    const turn = sequence;
    const fallback = button.parentElement.querySelector('[data-teacher-reads]');
    fallback.hidden = true;
    clicked = button;
    button.setAttribute('aria-pressed', 'true');
    try {
      audio ||= new AudioContext();
      await audio.resume();
      if (turn !== sequence) return;
      const clip = clips[Number(button.dataset.lessonLineAudio)];
      const bytes = Uint8Array.from(atob(clip), char => char.charCodeAt(0));
      const decoded = await audio.decodeAudioData(bytes.buffer);
      if (turn !== sequence) return;
      const player = audio.createBufferSource();
      player.buffer = decoded;
      player.connect(audio.destination);
      player.addEventListener('ended', () => {
        if (current !== player) return;
        current = undefined;
        clicked = undefined;
        button.setAttribute('aria-pressed', 'false');
      }, {once: true});
      player.start();
      current = player;
    } catch {
      if (turn !== sequence) return;
      stop();
      fallback.hidden = false;
    }
  });
  window.addEventListener('pagehide', stop);
})();
