"""mizan_history -- سجل فيديوهاتك انت، عشان التقرير الجاي يبقى أعرف من اللي قبله.

ده مش موديل ومش تدريب: دي ليستة بأرقام فيديوهاتك المحسوبة. منها التقرير يقدر
يقول "ده أعلى من متوسطك انت" أو "الفرق ده ظهر في ٣ من آخر ٥ فيديوهات"، بدل ما
يقول كلام رأي. اللي بيتحسن مع الوقت هو المعرفة بيك، مش قواعد القياس.
"""
import datetime
import json
import os
import statistics

import mizan_metrics
import mizan_refs

VERSION = 1
WINDOW = 30          # آخر ٣٠ فيديو ليه، الأقدم بيتنسي


def path():
    return os.path.join(mizan_refs.data_dir(), "mine.json")


def load():
    path_ = path()
    if not os.path.isfile(path_):
        return {"version": VERSION, "videos": []}
    try:
        with open(path_, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {"version": VERSION, "videos": []}
    data.setdefault("videos", [])
    return data


def save(data):
    path_ = path()
    tmp = path_ + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path_)


def add(metrics, rows, advice_lines, file_id=None, when=None):
    """Record one of his videos: the numbers, and which of them were out of range."""
    data = load()
    keys = [item[0] for item in mizan_metrics.CATALOGUE]
    entry = {
        "id": file_id or metrics.get("file") or "",
        "file": metrics.get("file") or "",
        "at": (when or datetime.date.today()).isoformat(),
        "duration_s": metrics.get("duration_s"),
        "metrics": {key: metrics.get(key) for key in keys if metrics.get(key) is not None},
        "outside": {line["key"]: line["direction"] for line in (advice_lines or [])},
    }
    videos = [item for item in data["videos"] if item.get("id") != entry["id"]]
    videos.append(entry)
    data["videos"] = videos[-WINDOW:]
    save(data)
    return entry


def medians(videos=None):
    """His own median for every number he has more than one sample of."""
    videos = videos if videos is not None else load()["videos"]
    values = {}
    for video in videos:
        for key, value in (video.get("metrics") or {}).items():
            try:
                values.setdefault(key, []).append(float(value))
            except (TypeError, ValueError):
                continue
    out = {}
    for key, items in values.items():
        if len(items) >= 2:
            out[key] = {"median": statistics.median(items), "n": len(items)}
    return out


def own_rows(metrics, videos=None, limit=8):
    """His number today next to his own median, biggest difference first."""
    videos = videos if videos is not None else load()["videos"]
    mine = medians(videos)
    rows = []
    for key, label, unit, group, digits in mizan_metrics.CATALOGUE:
        value = metrics.get(key)
        if value is None or key not in mine:
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        base = mine[key]
        width = abs(base["median"]) or 1.0
        rows.append({
            "key": key, "label": label, "unit": unit, "digits": digits,
            "mine": value, "median": base["median"], "n": base["n"],
            "delta": value - base["median"],
            "share": abs(value - base["median"]) / width,
        })
    rows.sort(key=lambda item: item["share"], reverse=True)
    return rows[:limit]


def recurring(window=5):
    """How many of his last videos had a number out of range, per number+direction."""
    videos = load()["videos"][-window:]
    counts = {}
    for video in videos:
        for key, direction in (video.get("outside") or {}).items():
            counts[(key, direction)] = counts.get((key, direction), 0) + 1
    return counts, len(videos)
