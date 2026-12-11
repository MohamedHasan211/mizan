"""mizan_metrics -- the full measurement of one video, and the catalogue that
describes each number in Arabic.

The catalogue is the contract: every number the program prints is listed here
with its label, its unit, its group and how many digits it is shown with.
"""
import os
import shutil
import tempfile

import mizan_audio
import mizan_media

CUT_THRESHOLD = 0.30      # scene score that counts as a cut
STATIC_FRAME = 0.20       # luma difference under this is a still frame
STATIC_RUN_S = 0.50       # a still stretch this long is worth reporting
ACTIVE_FRAME = 0.60       # luma difference above this is real movement

# key, Arabic label, unit, group, digits
CATALOGUE = [
    ("duration_s", "المدة", "ث", "الملف", 2),
    ("width", "العرض", "px", "الملف", 0),
    ("height", "الطول", "px", "الملف", 0),
    ("fps", "الإطارات/ثانية", "fps", "الملف", 2),
    ("bitrate_kbps", "البِتريت", "kbps", "الملف", 0),
    ("lufs_i", "الصوت المدمج", "LUFS", "الصوت", 1),
    ("lra", "مدى الصوت", "LU", "الصوت", 1),
    ("true_peak_dbtp", "أعلى قمة", "dBTP", "الصوت", 1),
    ("noise_floor_dbfs", "أهدأ 10% من الإشارة", "dBFS", "الصوت", 1),
    ("speech_s", "زمن الكلام", "ث", "الكلام", 2),
    ("speech_pct", "نسبة الكلام", "%", "الكلام", 1),
    ("dead_air_s", "الهوا الميت", "ث", "الكلام", 2),
    ("dead_air_pct", "نسبة الهوا الميت", "%", "الكلام", 1),
    ("onset_s", "تأخر أول كلمة", "ث", "الكلام", 2),
    ("tail_silence_s", "سكوت آخر الفيديو", "ث", "الكلام", 2),
    ("segments", "عدد مقاطع الكلام", "مقطع", "الكلام", 0),
    ("mean_segment_s", "متوسط طول المقطع", "ث", "الكلام", 2),
    ("max_segment_s", "أطول مقطع كلام", "ث", "الكلام", 2),
    ("pause_count", "عدد الوقفات 0.3 ث وأكتر", "وقفة", "الوقفات", 0),
    ("pauses_per_min", "وقفات في الدقيقة", "وقفة/د", "الوقفات", 1),
    ("mean_pause_s", "متوسط الوقفة", "ث", "الوقفات", 2),
    ("median_pause_s", "وسيط الوقفة", "ث", "الوقفات", 2),
    ("max_pause_s", "أطول وقفة", "ث", "الوقفات", 2),
    ("syllables", "المقاطع المقدّرة", "مقطع", "الإيقاع", 0),
    ("syllables_per_s", "مقاطع/ثانية (تقديري)", "مقطع/ث", "الإيقاع", 2),
    ("words", "عدد الكلمات", "كلمة", "الإيقاع", 0),
    ("wpm_speech", "كلمات/دقيقة (وقت الكلام)", "ك/د", "الإيقاع", 0),
    ("wpm_total", "كلمات/دقيقة (طول الفيديو)", "ك/د", "الإيقاع", 0),
    ("motion_mean", "متوسط الحركة", "وحدة", "الصورة", 2),
    ("motion_p95", "الحركة العالية 95%", "وحدة", "الصورة", 2),
    ("active_pct", "فريمات فيها حركة", "%", "الصورة", 1),
    ("static_pct", "فريمات ثابتة", "%", "الصورة", 1),
    ("static_longest_s", "أطول ثبات", "ث", "الصورة", 2),
    ("cuts", "عدد القطعات", "قطعة", "المونتاج", 0),
    ("cuts_per_min", "قطعات في الدقيقة", "قطعة/د", "المونتاج", 1),
    ("mean_shot_s", "متوسط طول المشهد", "ث", "المونتاج", 2),
]

BY_KEY = {row[0]: row for row in CATALOGUE}
GROUPS = []
for row in CATALOGUE:
    if row[3] not in GROUPS:
        GROUPS.append(row[3])


def _round(value, digits):
    if value is None:
        return None
    if digits == 0:
        return int(round(value))
    return round(float(value), digits)


def _motion_metrics(diffs, duration, cuts):
    if not diffs:
        return {}
    ordered = sorted(diffs)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    active = sum(1 for d in diffs if d >= ACTIVE_FRAME)
    static = sum(1 for d in diffs if d <= STATIC_FRAME)
    frame_s = (duration / len(diffs)) if diffs and duration else 0.0
    longest = run = 0.0
    for d in diffs:
        if d <= STATIC_FRAME:
            run += frame_s
            longest = max(longest, run)
        else:
            run = 0.0
    return {
        "motion_mean": round(sum(diffs) / len(diffs), 2),
        "motion_p95": round(p95, 2),
        "active_pct": round(100.0 * active / len(diffs), 1),
        "static_pct": round(100.0 * static / len(diffs), 1),
        "static_longest_s": round(longest if longest >= STATIC_RUN_S else 0.0, 2),
        "cuts": cuts,
        "cuts_per_min": round(cuts / (duration / 60.0), 1) if duration else 0.0,
        "mean_shot_s": round(duration / (cuts + 1), 2) if duration else 0.0,
    }


def _count_words(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if path.lower().endswith((".srt", ".vtt")):
        lines = []
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith(("WEBVTT", "NOTE")) or "-->" in s or s.isdigit():
                continue
            lines.append(s)
        text = " ".join(lines)
    return len([w for w in text.split() if any(ch.isalnum() for ch in w)])


def find_transcript(video_path):
    """A sidecar transcript next to the video, if there is one."""
    base = os.path.splitext(video_path)[0]
    for ext in (".srt", ".vtt", ".txt"):
        candidate = base + ext
        if os.path.isfile(candidate):
            return candidate
    return None


def measure(video_path, transcript=None, words=None, verbose=False):
    """Measure one video end to end. Returns a flat dict of numbers."""
    info = mizan_media.probe(video_path)
    result = dict(info)
    result["file"] = os.path.basename(video_path)
    result["path"] = os.path.abspath(video_path)
    result["size_mb"] = round(os.path.getsize(video_path) / (1024.0 * 1024.0), 1)
    result["orientation"] = (
        "طولي" if info["height"] > info["width"]
        else "عرضي" if info["width"] > info["height"] else "مربع"
    )

    if info["has_audio"]:
        result.update(mizan_media.loudness(video_path))

    workdir = tempfile.mkdtemp(prefix="mizan-")
    try:
        diffs = mizan_media.motion(video_path, workdir)
        scores = mizan_media.scene_scores(video_path, workdir)
        cuts = sum(1 for s in scores if s >= CUT_THRESHOLD)
        result.update(_motion_metrics(diffs, info["duration_s"], cuts))
        result["scene_peak"] = round(max(scores), 3) if scores else 0.0

        if info["has_audio"]:
            wav = mizan_media.decode_pcm(video_path)
            try:
                result.update(mizan_audio.analyse(wav))
            finally:
                if os.path.exists(wav):
                    os.unlink(wav)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    transcript = transcript or find_transcript(video_path)
    count = words
    if count is None and transcript:
        count = _count_words(transcript)
    result["words"] = count
    if count:
        speech_min = (result.get("speech_s") or 0) / 60.0
        total_min = (info["duration_s"] or 0) / 60.0
        result["wpm_speech"] = round(count / speech_min) if speech_min else None
        result["wpm_total"] = round(count / total_min) if total_min else None
    result["transcript"] = transcript
    return result


def missing(metrics):
    """What this video could not tell us, in plain Arabic."""
    gaps = []
    if metrics.get("words") is None:
        gaps.append("عدد الكلمات: محتاج نص (srt/vtt/txt جانب الفيديو، أو --transcript، أو --words).")
    if not metrics.get("has_audio"):
        gaps.append("الملف من غير صوت، فكل أرقام الكلام والوقفات مش موجودة.")
    return gaps


def value(metrics, key):
    raw = metrics.get(key)
    row = BY_KEY.get(key)
    if raw is None or row is None:
        return None
    return _round(raw, row[4])
