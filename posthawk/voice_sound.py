"""The sums every voice shares: 16-bit sound for a WAV file, and how wide the avatar's mouth should be.

Used by the voices' helper programs (kokoro_worker.py, edge_worker.py, piper_worker.py) and by the ElevenLabs
voice, which has no helper. One copy, so the mouth is measured the same way whichever voice speaks.
Standard library only, and nothing of PostHawk's is imported here, so a helper program can use it as it is.
"""
import array
import math
import sys

FRAME_SECONDS = 0.024                           # one mouth value per 24 milliseconds of sound


def pcm16(floats, volume=1.0):
    """Sound as numbers from -1 to 1 -> 16-bit samples for a WAV file, at `volume` (0 to 1), clipped so it never
    crackles."""
    v = min(max(float(volume), 0.0), 1.0)
    out = array.array("h", [int(32767 * (1.0 if x > 1.0 else -1.0 if x < -1.0 else x)) for x in (s * v for s in floats)])
    if sys.byteorder == "big":
        out.byteswap()                          # WAV files are little-endian
    return out.tobytes()


def loudness(samples, rate, frame=FRAME_SECONDS, span_db=22.0, floor_db=-52.0, full=1.0):
    """How wide the mouth should be: one number (0 closed to 1 wide open) per `frame` seconds of sound.
    The loud parts of the sentence open it fully, parts `span_db` quieter or more close it, and near-silence
    (below `floor_db`, a breath or a pause) is closed. `full` is the loudest a sample can be: 1.0 for numbers
    from -1 to 1, 32768 for 16-bit samples."""
    n = max(1, int(round(rate * frame)))
    count = len(samples) // n
    if count == 0:
        return []
    scale = full * full * n
    dbs = []
    for i in range(count):
        part = samples[i * n:(i + 1) * n]
        dbs.append(10.0 * math.log10(sum(x * x for x in part) / scale + 1e-12))
    voiced = sorted(d for d in dbs if d > floor_db)
    if not voiced:
        return [0.0] * count
    ref = _percentile(voiced, 0.92)
    levels = []
    for d in dbs:
        if d <= floor_db:
            levels.append(0.0)
            continue
        x = (d - (ref - span_db)) / span_db
        levels.append(round(min(max(x, 0.0), 1.0) ** 0.9, 3))
    return levels


def _percentile(ordered, share):
    k = (len(ordered) - 1) * share
    lo, hi = math.floor(k), math.ceil(k)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)
