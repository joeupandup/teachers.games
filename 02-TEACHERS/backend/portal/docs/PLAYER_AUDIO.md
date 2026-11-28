# Game sound in the Portal player

Games support sound after a player clicks or taps inside the game. This works
in published games and the creator's private draft preview. The game controls
its own sound; include its audio files in the browser-ready ZIP and use relative
paths such as `sounds/correct.mp3`.

The current sandbox supports HTML audio elements, `new Audio(...)`, Web Audio
synthesized sounds and media elements connected to a Web Audio graph. MP3, WAV
and OGG playback are covered by a real Chromium regression. ZIP ingestion also
accepts M4A, AAC and FLAC; individual browser codec support still applies.

Start playback or call `AudioContext.resume()` from a click/tap handler. Browser
autoplay restrictions are respected. For a media element routed through Web
Audio, set `audio.crossOrigin = "anonymous"` before assigning its relative
`src`; the player serves package assets with credential-free CORS.

Network APIs including `fetch` and XHR remain blocked. Games that fetch an audio
file and then call `decodeAudioData` must use a media element or bundle their
audio bytes directly instead. Microphone recording is not enabled. No
`allow-same-origin`, autoplay permission, or broader sandbox/CSP permission was
added for sound.

Verification is reproducible with `scripts/verify_player_browser.py`. Its
synthetic ZIP goes through the real publish and draft-save UI. After real clicks,
all three media formats advance their playback clock and yield nonzero Web
Audio analyser samples; a separate oscillator resumes and renders too. The
same run checks blocked account/storage/network/top-navigation access and
reports unexpected requests. This establishes browser rendering, not the
volume/mute state of a user's physical speakers.
