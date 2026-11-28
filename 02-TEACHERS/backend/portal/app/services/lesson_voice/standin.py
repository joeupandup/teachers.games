"""A fixed synthetic sound for local P5–P8 tests. It never speaks line text."""
from array import array
from dataclasses import dataclass
from math import log10, pi, sin
from pathlib import Path
import shutil
import subprocess
import tempfile


RATE = 24_000
RECIPE = "voicekit-1/stand-in-test-p5"
CLIP_MAX = 180_000
GAIN_DB = -1.3  # VoiceKit v1 voices.json, Ryan
_FFMPEG_ARGS = ("-map_metadata", "-1", "-id3v2_version", "0", "-write_id3v1", "0",
                "-metadata:s:a:0", "encoder=LAME3.100", "-codec:a", "libmp3lame",
                "-b:a", "48k", "-ac", "1", "-ar", "24000")


@dataclass(frozen=True, slots=True)
class Clip:
    payload: bytes
    ms: int
    lead_ms: float
    tail_ms: float
    peak_db: float


def _decode_and_measure(ffmpeg, target):
    raw = target.read_bytes()
    if (len(raw) > CLIP_MAX or raw.startswith(b"ID3") or raw[-128:-125] == b"TAG"
            or b"Info" not in raw[:145] or not raw[133:142].startswith(b"LAME")):
        raise ValueError("The test clip does not meet P5.")
    decoded = subprocess.run([ffmpeg, "-v", "error", "-i", str(target), "-f", "s16le", "-ac", "1", "-ar", "24000", "-"],
                             capture_output=True, check=True, timeout=15).stdout
    samples = array("h", decoded)
    windows = []
    for begin in range(0, len(samples), 120):
        window = samples[begin:begin + 120]
        if sum(value * value for value in window) > len(window) * 103.6 ** 2:
            windows.append(begin)
    if not windows:
        raise ValueError("The test clip contains no measurable tone.")
    lead, tail = windows[0] / 24, (len(samples) - min(windows[-1] + 120, len(samples))) / 24
    peak = 20 * log10(max(map(abs, samples)) / 32768)
    return Clip(raw, round(len(samples) / 24), lead, tail, peak)


class StandIn:
    recipe = RECIPE

    def __init__(self, *, testing=False, ffmpeg=None):
        if testing is not True:
            raise ValueError("The stand-in requires a test worker.")
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg")
        if not self.ffmpeg:
            raise RuntimeError("ffmpeg is required to verify the test MP3 format.")

    def record(self, say, kind):
        """The private worker passes spoken form and kind only. The waveform is fixed."""
        lead, tail = 2400, 3600
        length = 4800 if kind == "cue" else 9600
        gain = 0.2 * 10 ** (GAIN_DB / 20)
        tone = [gain * min(1, (index + 1) / 120, (length - index) / 120) * sin(2 * pi * 440 * index / RATE)
                for index in range(length)]
        # The Info header needs seekable output. One bounded temporary clip is removed after each encode.
        with tempfile.TemporaryDirectory(prefix="cbg-voice-standin-") as scratch:
            target = Path(scratch) / "clip.mp3"
            for _ in range(3):
                pcm = array("f", [0.0] * lead + tone + [0.0] * tail)
                subprocess.run([self.ffmpeg, "-v", "error", "-y", "-f", "f32le", "-ar", "24000", "-ac", "1",
                                "-i", "pipe:0", *_FFMPEG_ARGS, str(target)], input=pcm.tobytes(), capture_output=True,
                               check=True, timeout=15)
                clip = _decode_and_measure(self.ffmpeg, target)
                if clip.peak_db <= -1 and 95 <= clip.lead_ms <= 105 and 140 <= clip.tail_ms <= 160:
                    return clip
                lead = max(0, round(lead + (100 - clip.lead_ms) * 24))
                tail = max(0, round(tail + (150 - clip.tail_ms) * 24))
            if clip.peak_db <= -1 and 90 <= clip.lead_ms <= 110 and 130 <= clip.tail_ms <= 170:
                return clip
        raise ValueError("The test clip does not meet P6 or P7.")
