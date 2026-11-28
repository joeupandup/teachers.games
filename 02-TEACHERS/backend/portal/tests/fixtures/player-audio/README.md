# Synthetic player audio

These files contain a one-second 440 Hz sine wave created for this repository's
audio regressions, with no third-party recording or network dependency.

`tone.wav`: mono, 22,050 Hz, signed 16-bit PCM, amplitude 3,000/32,768.
For sample `i`, the integer value is
`int(3000 * sin(2 * pi * 440 * i / 22050))` for `0 <= i < 22050`.

`tone.mp3` and `tone.ogg` were encoded from that WAV using FFmpeg packaged in
`imageio-ffmpeg==0.6.0`, with `-map_metadata -1 -c:a libmp3lame` and
`-map_metadata -1 -c:a libvorbis` respectively. Encoding is not required to run
the tests; the small fixtures are checked in. The encoder is not a Portal
runtime dependency.

`audio.mjs` requires a real click inside the sandboxed player. It verifies media
time advances and a Web Audio analyser receives nonzero audio samples for each
format, plus a separate synthesized oscillator. It does not fetch data, inspect
account storage or require an autoplay-policy bypass.

The sampler allows up to five seconds for actual audio-clock progress and a
nonzero signal. This accommodates device startup latency in headless Chrome;
a stalled clock or silent output still fails the browser assertions.
