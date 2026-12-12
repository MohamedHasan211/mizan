"""mizan_audio -- speech timing and pace from the decoded soundtrack.

Everything here works on the waveform itself, in plain code: no model, no
network, no training. The speech/silence split is an energy envelope with two
thresholds; the pace number is a syllable-nuclei estimate, which is a proxy and
is labelled as one wherever it is shown.
"""
import array
import math
import os
import wave

FRAME_S = 0.010          # 10 ms hop
WIN_S = 0.025            # 25 ms analysis window
ONSET_RATIO = 0.10       # a frame is speech when it reaches 10% of the p98 level
HOLD_RATIO = 0.05        # it stays speech until it drops under 5% (hysteresis)
HANG_S = 0.15            # ... for 150 ms
MERGE_GAP_S = 0.30       # speech pieces closer than this are one phrase
MIN_SPAN_S = 0.12
PAUSE_S = 0.30           # a gap this long counts as a pause
SYL_MIN_GAP_S = 0.08     # fastest syllable rate we can count: 12.5 per second
BAND_HZ = 1000.0


def _biquad_bandpass(rate):
    w0 = 2.0 * math.pi * BAND_HZ / rate
    alpha = math.sin(w0) / (2.0 * 0.7)
    a0 = 1.0 + alpha
    return (alpha / a0, 0.0, -alpha / a0, -2.0 * math.cos(w0) / a0, (1.0 - alpha) / a0)


def _apply(x, coeffs):
    b0, b1, b2, a1, a2 = coeffs
    out = [0.0] * len(x)
    x1 = x2 = y1 = y2 = 0.0
    for i, v in enumerate(x):
        r = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1 = x1, v
        y2, y1 = y1, r
        out[i] = r
    return out


def load_wav(path):
    with wave.open(path, "rb") as wav:
        rate = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        raw = wav.readframes(wav.getnframes())
    if width != 2:
        raise ValueError("الصوت لازم يكون 16-bit، الملف ده %d bytes" % width)
    samples = array.array("h")
    samples.frombytes(raw)
    if channels > 1:
        samples = array.array("h", samples[::channels])
    return samples, rate


def envelope(samples, rate):
    x = [float(v) for v in samples]
    coeffs = _biquad_bandpass(rate)
    filtered = _apply(_apply(x, coeffs), coeffs)
    hop = max(1, int(rate * FRAME_S))
    win = max(hop, int(rate * WIN_S))
    env = []
    for i in range(0, len(filtered) - win, hop):
        total = 0.0
        for v in filtered[i:i + win]:
            total += v * v
        env.append(math.sqrt(total / win))
    return env


def _percentile(sorted_values, p):
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, int(len(sorted_values) * p))
    return sorted_values[idx]


def speech_spans(env):
    """[start, end] pairs, in seconds, of everything that is speech."""
    ordered = sorted(env)
    p98 = _percentile(ordered, 0.98)
    hi = ONSET_RATIO * p98
    lo = HOLD_RATIO * p98
    spans = []
    active = False
    start = last_on = 0.0
    for i, value in enumerate(env):
        t = i * FRAME_S
        if not active:
            if value >= hi:
                active, start, last_on = True, t, t
        else:
            if value >= lo:
                last_on = t
            elif t - last_on >= HANG_S:
                spans.append([start, last_on])
                active = False
    if active:
        spans.append([start, last_on])

    merged = []
    for span in spans:
        if merged and span[0] - merged[-1][1] < MERGE_GAP_S:
            merged[-1][1] = span[1]
        else:
            merged.append(span)
    return [s for s in merged if s[1] - s[0] >= MIN_SPAN_S]


def syllables(env, spans):
    """Syllable-nuclei estimate: local maxima of the smoothed envelope.

    This is a proxy for pace, not a word count. It is stable enough to compare
    one video against another because the same rule is applied to both.
    """
    if not env:
        return 0
    ordered = sorted(env)
    p98 = _percentile(ordered, 0.98)
    median = _percentile(ordered, 0.5)
    threshold = max(0.09 * p98, 1.6 * median)
    smooth = []
    for i in range(len(env)):
        lo, hi = max(0, i - 2), min(len(env), i + 3)
        chunk = env[lo:hi]
        smooth.append(sum(chunk) / len(chunk))
    min_gap = int(SYL_MIN_GAP_S / FRAME_S)
    peaks = []
    for i in range(1, len(smooth) - 1):
        if smooth[i] <= threshold:
            continue
        if smooth[i] < smooth[i - 1] or smooth[i] <= smooth[i + 1]:
            continue
        if peaks and i - peaks[-1] < min_gap:
            if smooth[i] > smooth[peaks[-1]]:
                peaks[-1] = i
        else:
            peaks.append(i)
    inside = [p for p in peaks
              if any(s - 0.05 <= p * FRAME_S <= e + 0.05 for s, e in spans)]
    return len(inside)


def analyse(wav_path, trace=False):
    samples, rate = load_wav(wav_path)
    duration = len(samples) / float(rate) if rate else 0.0
    env = envelope(samples, rate)
    ordered = sorted(env)
    noise_floor = _percentile(ordered, 0.10)
    floor_dbfs = (20.0 * math.log10(noise_floor / 32768.0)) if noise_floor > 0 else -96.0
    spans = speech_spans(env)
    speech = sum(e - s for s, e in spans)
    gaps = [spans[i + 1][0] - spans[i][1] for i in range(len(spans) - 1)]
    pauses = [g for g in gaps if g >= PAUSE_S]
    pauses_sorted = sorted(pauses)
    segments = [e - s for s, e in spans]
    result = {
        "duration_s": duration,
        "noise_floor_dbfs": round(max(-96.0, floor_dbfs), 1),
        "speech_s": round(speech, 2),
        "speech_pct": round(100.0 * speech / duration, 1) if duration else 0.0,
        "dead_air_s": round(duration - speech, 2),
        "dead_air_pct": round(100.0 * (duration - speech) / duration, 1) if duration else 0.0,
        "onset_s": round(spans[0][0], 2) if spans else 0.0,
        "tail_silence_s": round(duration - spans[-1][1], 2) if spans else round(duration, 2),
        "segments": len(spans),
        "mean_segment_s": round(sum(segments) / len(segments), 2) if segments else 0.0,
        "max_segment_s": round(max(segments), 2) if segments else 0.0,
        "pause_count": len(pauses),
        "pauses_per_min": round(len(pauses) * 60.0 / (duration / 60.0) / 60.0, 1) if duration else 0.0,
        "mean_pause_s": round(sum(pauses) / len(pauses), 2) if pauses else 0.0,
        "median_pause_s": round(_percentile(pauses_sorted, 0.5), 2) if pauses else 0.0,
        "max_pause_s": round(max(pauses), 2) if pauses else 0.0,
        "syllables": syllables(env, spans),
    }
    result["syllables_per_s"] = (round(result["syllables"] / speech, 2) if speech else 0.0)
    result["pauses_per_min"] = (round(len(pauses) / (duration / 60.0), 1) if duration else 0.0)
    if trace:
        # every number above has a place inside the video; this is where.
        result["trace"] = {
            "speech_spans": [[round(a, 2), round(b, 2)] for a, b in spans],
            "pauses": [
                {"start": round(spans[i][1], 2), "end": round(spans[i + 1][0], 2),
                 "dur": round(spans[i + 1][0] - spans[i][1], 2)}
                for i in range(len(spans) - 1)
                if spans[i + 1][0] - spans[i][1] >= PAUSE_S
            ],
        }
    return result
