"""mizan_watch -- الفولدر اللي بيحط فيه الفيديو، والتقرير اللي بيرجع له.

مفيش أمر يتكتب: الفيديو يظهر، بيتقاس، والتقرير بيفتح لوحده. الحلقة دي بتلف كل
٥ ثواني (مش مراقبة أحداث النظام) عشان تشتغل على أي درايف، والفيديو مش بيتلمس
غير لما حجمه يثبت بين لفتين، فملف لسه بيتنقل مش هيتقاس نصّه.

المهمة في ويندوز بتشغّلها عند الدخول، وبتعيد تشغيلها لو وقعت، فبعد أي restart
هي شغالة تاني من غير ما يفتح حاجة.
"""
import json
import os
import subprocess
import sys
import time

import mizan_advice
import mizan_history
import mizan_metrics
import mizan_refs
import mizan_report

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".mpg",
             ".mpeg", ".3gp", ".wmv", ".flv")


def tool_dir():
    return os.path.dirname(os.path.abspath(__file__))


def inbox_dir():
    override = os.environ.get("MIZAN_INBOX")
    path = override or os.path.join(tool_dir(), "inbox")
    os.makedirs(path, exist_ok=True)
    return path


def reports_dir():
    path = os.environ.get("MIZAN_REPORTS") or os.path.join(tool_dir(), "reports")
    os.makedirs(path, exist_ok=True)
    return path


def state_path():
    return os.path.join(mizan_refs.data_dir(), "watched.json")


def lock_path():
    return os.path.join(mizan_refs.data_dir(), "watch.lock")


def log_path():
    return os.path.join(mizan_refs.data_dir(), "watch.log")


def file_logger(stream=True):
    """Every line goes to data/watch.log too: a task with no console has no other trace."""
    def log(message):
        line = "%s  %s" % (time.strftime("%Y-%m-%d %H:%M"), message)
        try:
            os.makedirs(os.path.dirname(log_path()), exist_ok=True)
            with open(log_path(), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        if stream:
            print(line)
    return log


def load_state():
    path = state_path()
    if not os.path.isfile(path):
        return {"seen": {}, "pending": {}}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {"seen": {}, "pending": {}}
    data.setdefault("seen", {})
    data.setdefault("pending", {})
    return data


def save_state(state):
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def scan(folder):
    """Video files sitting in the inbox, newest name order, no subfolders."""
    found = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for name in names:
        if name.startswith("."):
            continue
        full = os.path.join(folder, name)
        if not os.path.isfile(full) or not name.lower().endswith(VIDEO_EXT):
            continue
        try:
            stat = os.stat(full)
        except OSError:
            continue
        found.append((full, stat.st_size, int(stat.st_mtime)))
    return found


def _open(path):
    try:
        if os.name == "nt":
            os.startfile(path)                                  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)          # noqa: S603,S607
    except OSError:
        pass


def process(path, open_report=True, log=print):
    """Measure one video, write the report, add it to his own history."""
    metrics = mizan_metrics.measure(path, trace=True)
    metrics["file"] = os.path.basename(path)
    data = mizan_refs.load()
    ref_count = len(data["refs"])
    rows = mizan_refs.compare(metrics, data)
    mode = mizan_refs.verdict_mode(ref_count)
    lines, note = mizan_advice.build(metrics, rows, mode)
    good, good_note = mizan_advice.strengths(rows, mode)
    past = mizan_history.load()["videos"]
    own_rows = mizan_history.own_rows(metrics, past)
    counts, total = mizan_history.recurring()
    repeat = mizan_advice.recurring(lines, counts, total)
    per = {}
    for ref in data["refs"]:
        name = ref.get("name") or "مرجع"
        per[name] = per.get(name, 0) + 1
    page = mizan_report.build(metrics, rows, ref_count, sorted(per), lines, note,
                              strengths=good, strengths_note=good_note,
                              own_rows=own_rows, recurring=repeat,
                              history_count=len(past))
    stem = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(reports_dir(), "%s-mizan.html" % stem)
    mizan_report.write(out, page)
    mizan_history.add(metrics, rows, lines, file_id=os.path.abspath(path))
    log("  خلص: %s" % os.path.basename(path))
    log("    التقرير: %s" % out)
    if open_report:
        _open(out)
    return out


def tick(folder, state, open_report=True, log=print):
    """Process the files whose size has stopped changing since the last look."""
    done = []
    for path, size, mtime in scan(folder):
        key = os.path.abspath(path)
        seen = state["seen"].get(key)
        if seen and seen.get("size") == size and seen.get("mtime") == mtime:
            continue
        pending = state["pending"].get(key)
        if not pending or pending.get("size") != size:
            state["pending"][key] = {"size": size, "mtime": mtime}
            log("  مستني: %s (لسه بيتنقل)" % os.path.basename(path))
            continue
        touch_lock()
        try:
            report = process(path, open_report=open_report, log=log)
            error = ""
        except Exception as exc:                                # noqa: BLE001
            report, error = "", str(exc)
            log("  فشل: %s (%s)" % (os.path.basename(path), error))
        state["seen"][key] = {"size": size, "mtime": mtime, "report": report,
                              "error": error, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        state["pending"].pop(key, None)
        touch_lock()
        done.append((path, report))
    save_state(state)
    return done


def acquire_lock(stale_after=180):
    """One watcher per machine. A lock older than that is a crashed one."""
    path = lock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path):
        try:
            age = time.time() - os.path.getmtime(path)
        except OSError:
            age = stale_after + 1
        if age < stale_after:
            return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    return True


def touch_lock():
    try:
        os.utime(lock_path(), None)
    except OSError:
        pass


def release_lock():
    try:
        os.unlink(lock_path())
    except OSError:
        pass


def running(stale_after=180):
    """True when a watcher process looks alive right now."""
    path = lock_path()
    if not os.path.isfile(path):
        return False
    try:
        return (time.time() - os.path.getmtime(path)) < stale_after
    except OSError:
        return False


def last_report():
    """The most recent video this watcher processed, if any."""
    seen = load_state()["seen"]
    if not seen:
        return None
    key, value = max(seen.items(), key=lambda item: item[1].get("at") or "")
    return {"path": key, "report": value.get("report"), "at": value.get("at"),
            "error": value.get("error")}


def run(once=False, folder=None, interval=5, open_report=True, log=None):
    log = log or file_logger()
    folder = folder or inbox_dir()
    if not acquire_lock():
        if once:
            log("فيه نسخة تانية من المراقب شغالة بالفعل. مفيش حاجة اتعملت.")
            return 3
        # ويندوز بيعيد تشغيل المهمة بعد وقوع، والقفل القديم ممكن يكون لسه طازة.
        # بدل ما العملية تموت وتفضل ميتة لحد الدخول الجاي، بنستنى القفل يفك.
        log("فيه نسخة تانية شغالة — مستني القفل يفك...")
        while not acquire_lock():
            time.sleep(15)
    state = load_state()
    try:
        log("mizan watch — بيراقب: %s" % folder)
        log("  حط أي فيديو في الفولدر ده. التقرير بيفتح لوحده.")
        while True:
            touch_lock()
            tick(folder, state, open_report=open_report, log=log)
            if once:
                return 0
            time.sleep(max(1, interval))
    finally:
        release_lock()
