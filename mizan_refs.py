"""mizan_refs -- the reference set: other people's videos, measured the same way.

The reference videos are just files in a folder. Adding a folder measures every
video in it once and keeps the numbers; the videos themselves are not copied.
"""
import json
import os
import statistics

import mizan_metrics

VERSION = 1


def data_dir():
    override = os.environ.get("MIZAN_DATA")
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    here = os.path.dirname(os.path.abspath(__file__))
    preferred = os.path.join(here, "data")
    try:
        os.makedirs(preferred, exist_ok=True)
        probe = os.path.join(preferred, ".write-test")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.unlink(probe)
        return preferred
    except OSError:
        fallback = os.path.join(
            os.environ.get("APPDATA") or os.path.expanduser("~"), "Mizan")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def store_path():
    return os.path.join(data_dir(), "refs.json")


def load():
    path = store_path()
    if not os.path.isfile(path):
        return {"version": VERSION, "refs": []}
    with open(path, "r", encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except ValueError:
            return {"version": VERSION, "refs": []}
    data.setdefault("refs", [])
    return data


def save(data):
    path = store_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi")


def videos_in(target):
    if os.path.isfile(target):
        return [target]
    found = []
    for root, _dirs, files in os.walk(target):
        for name in sorted(files):
            if name.lower().endswith(VIDEO_EXT):
                found.append(os.path.join(root, name))
    return sorted(found)


def add(targets, label=None, log=print):
    data = load()
    known = {(r["path"], r["size"], r["mtime"]) for r in data["refs"]}
    added, skipped = 0, 0
    for target in targets:
        files = videos_in(target)
        if not files:
            log("  مفيش فيديوهات في: %s" % target)
            continue
        for video in files:
            stat = os.stat(video)
            key = (os.path.abspath(video), stat.st_size, int(stat.st_mtime))
            if key in known:
                skipped += 1
                continue
            name = label or os.path.basename(os.path.dirname(os.path.abspath(video))) or "مرجع"
            log("  بيقيس: %s" % os.path.basename(video))
            try:
                metrics = mizan_metrics.measure(video)
            except Exception as exc:                      # noqa: BLE001
                log("  فشل: %s (%s)" % (os.path.basename(video), exc))
                continue
            data["refs"].append({
                "name": name,
                "path": os.path.abspath(video),
                "file": os.path.basename(video),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
                "metrics": metrics,
            })
            added += 1
            known.add(key)
    save(data)
    return added, skipped


def add_metrics(metrics, name):
    """Store one already-measured video. Returns False when it was already there."""
    data = load()
    key = metrics.get("source_url") or metrics.get("path")
    for ref in data["refs"]:
        if (ref.get("source_url") or ref.get("path")) == key:
            return False
    data["refs"].append({
        "name": name,
        "path": metrics.get("path", ""),
        "source_url": metrics.get("source_url"),
        "file": metrics.get("file", ""),
        "size": metrics.get("size_mb", 0),
        "mtime": 0,
        "metrics": metrics,
    })
    save(data)
    return True


def clear():
    save({"version": VERSION, "refs": []})


def summary(data=None):
    data = data or load()
    per = {}
    for ref in data["refs"]:
        per.setdefault(ref["name"], 0)
        per[ref["name"]] += 1
    return data["refs"], per


def band(metrics_list, key):
    """Median and range of one metric across the reference set."""
    values = []
    for metrics in metrics_list:
        raw = metrics.get(key)
        if raw is None:
            continue
        try:
            values.append(float(raw))
        except (TypeError, ValueError):
            continue
    if not values:
        return None
    values.sort()
    return {
        "n": len(values),
        "median": statistics.median(values),
        "min": values[0],
        "max": values[-1],
    }


def verdict_mode(count):
    """How much the reference set can actually support.

    none   -- nothing to compare against
    single -- one video: a number, not a range
    thin   -- two videos: a range exists but it is the gap between two clips
    full   -- three or more: the range means something
    """
    if count <= 0:
        return "none"
    if count == 1:
        return "single"
    if count == 2:
        return "thin"
    return "full"


def compare(metrics, data=None):
    """One row per catalogue metric: his number, the reference band, the verdict."""
    data = data or load()
    refs = [ref["metrics"] for ref in data["refs"]]
    mode = verdict_mode(len(refs))
    rows = []
    for key, label, unit, group, digits in mizan_metrics.CATALOGUE:
        mine = metrics.get(key)
        if mine is None:
            continue
        stats = band(refs, key) if refs else None
        if stats is None:
            rows.append({"key": key, "label": label, "unit": unit, "group": group,
                         "digits": digits, "mine": mine, "band": None, "status": "n/a"})
            continue
        if mode == "single":
            status = "مرجع واحد"
        elif float(mine) < stats["min"]:
            status = "أقل"
        elif float(mine) > stats["max"]:
            status = "أعلى"
        else:
            status = "في المدى"
        rows.append({"key": key, "label": label, "unit": unit, "group": group,
                     "digits": digits, "mine": mine, "band": stats, "status": status,
                     "mode": mode})
    return rows
