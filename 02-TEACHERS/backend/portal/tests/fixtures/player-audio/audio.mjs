// Synthetic browser fixture. Actual click handlers exercise normal game APIs.
window.audioResults = {};

async function sampleSignal(context, analyser) {
  let peak = 0;
  const data = new Float32Array(analyser.fftSize);
  const startedAt = context.currentTime;
  // Headless Chrome can report "running" before its audio device clock starts.
  // Sample actual playback, with a five-second bound; a stalled clock or silent
  // signal still fails the unchanged browser assertions.
  for (let count = 0; count < 100; count++) {
    await new Promise(resolve => setTimeout(resolve, 50));
    analyser.getFloatTimeDomainData(data);
    for (const sample of data) peak = Math.max(peak, Math.abs(sample));
    if (count >= 7 && context.currentTime - startedAt >= 0.4 && peak > 0.01) break;
  }
  return { peak, elapsed: context.currentTime - startedAt, state: context.state };
}

for (const format of ["wav", "mp3", "ogg", "oscillator"]) {
  const button = document.createElement("button");
  button.id = `audio-${format}`;
  button.textContent = `Play ${format}`;
  button.onclick = async () => {
    const activated = navigator.userActivation.isActive;
    const context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.connect(context.destination);
    let media;
    let oscillator;
    try {
      const resumed = context.resume();
      if (format === "oscillator") {
        oscillator = context.createOscillator();
        oscillator.frequency.value = 440;
        const gain = context.createGain();
        gain.gain.value = 0.05;
        oscillator.connect(gain).connect(analyser);
        oscillator.start();
        await resumed;
      } else {
        media = new Audio();
        // Opaque-origin games need anonymous CORS for a media element that is
        // routed through Web Audio; ordinary HTMLAudio playback also works.
        media.crossOrigin = "anonymous";
        media.src = `sounds/tone.${format}`;
        context.createMediaElementSource(media).connect(analyser);
        await Promise.all([resumed, media.play()]);
      }
      const sampled = await sampleSignal(context, analyser);
      window.audioResults[format] = {
        ...sampled, activated, done: true,
        ...(media ? { currentTime: media.currentTime, muted: media.muted,
                      mediaError: media.error?.code ?? null } : {}),
      };
    } catch (error) {
      window.audioResults[format] = { done: true, activated, error: error.name };
    } finally {
      media?.pause();
      oscillator?.stop();
      await context.close();
    }
  };
  document.body.append(button);
}
window.audioReady = true;
