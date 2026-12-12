"""mizan_discover -- building the reference library without him typing anything.

It searches the niche, keeps the videos that actually get watched, measures them,
and records where each one came from. "Performing" is a number here, not an
opinion: a video is kept when it clears the view and duration gates in the
config, and the library is ordered by views per day since upload.

A reference is a video that works in the niche. That is not the same as a video
that is well made, and nothing in the tool calls it best practice.
"""
import datetime
import json
import os
import tempfile
import shutil
import time

import mizan_autoupdate
import mizan_media
import mizan_metrics
import mizan_net
import mizan_refs

# The brief: he sells sales and business training to an Egyptian Arabic audience
# under the Rakza brand. These queries are the starting point; the file on disk
# can be edited without touching the code.
DEFAULT_CONFIG = {
    "niche": "تدريب مبيعات وبزنس لجمهور مصري",
    "queries": [
        "استراتيجيات البيع",
        "تدريب مبيعات",
        "فن البيع",
        "ازاي تبيع",
        "مهارات البيع",
        "كورس مبيعات",
        "تدريب بزنس",
        "ريادة أعمال مصر",
        "بيع بالاحتراف",
        "تطوير البيزنس",
        # نفس المجال، بس بالشكل اللي بيتقاس: فيديوهات قصيرة طولية.
        # من غير دول، البحث بيرجّع محاضرات ٢٠ دقيقة وكلها بتتخطى بفلتر المدة،
        # فالمكتبة تفضل فاضية للأبد.
        "شورت مبيعات",
        "مبيعات shorts",
        "نصيحة بيع قصيرة",
        "تدريب مبيعات قصير",
        "نصيحة بزنس قصيرة",
    ],
    "min_views": 20000,
    "min_duration": 10,
    "max_duration": 180,
    "per_query": 8,
    "max_total": 24,
    "max_age_days": 540,
    "vertical_only": True,
    "refresh_days": 7,
}

REJECT_TEXT = {
    "duration": "مدة مش في المدى",
    "views": "مشاهدات أقل من الحد",
    "age": "أقدم من المسموح",
    "duplicate": "متكرر",
    "fetch": "التحميل فشل",
    "measure": "القياس فشل",
    "horizontal": "مش طولي",
}


def config_path():
    return os.path.join(mizan_refs.data_dir(), "niche.json")


def load_config(path=None):
    path = path or config_path()
    config = dict(DEFAULT_CONFIG)
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            try:
                stored = json.load(fh)
            except ValueError:
                stored = {}
        config.update({k: v for k, v in stored.items() if v is not None})
    else:
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(config, fh, ensure_ascii=False, indent=1)
        except OSError:
            pass
    return config


def _upload_date(entry):
    stamp = entry.get("upload_date")
    if stamp and len(str(stamp)) == 8:
        try:
            return datetime.date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
        except ValueError:
            return None
    ts = entry.get("timestamp")
    if ts:
        try:
            return datetime.date.fromtimestamp(float(ts))
        except (ValueError, OSError, OverflowError):
            return None
    return None


def _views(entry):
    for key in ("view_count", "views"):
        value = entry.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
    return None


def search(query, limit):
    """One search, straight through yt-dlp's own search extractor."""
    cmd = mizan_net.find_ytdlp()
    if not cmd:
        raise mizan_net.NetError("yt-dlp مش موجود. شغّل install.ps1 تاني.")
    import subprocess
    args = cmd + ["-J", "--flat-playlist", "ytsearch%d:%s" % (limit, query)]
    args += mizan_net._common()
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if proc.returncode != 0:
        raise mizan_net.NetError(mizan_net._explain(proc.stderr.decode("utf-8", "replace"),
                                                    "https://www.youtube.com"))
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except ValueError:
        raise mizan_net.NetError("رد غير مفهوم من البحث.")
    out = []
    for entry in data.get("entries") or []:
        if not entry:
            continue
        title = "".join(ch for ch in (entry.get("title") or "") if ch.isprintable())[:120]
        out.append({
            "id": entry.get("id") or "",
            "title": title,
            "url": entry.get("url") or entry.get("webpage_url") or "",
            "duration": entry.get("duration"),
            "views": _views(entry),
            "upload_date": _upload_date(entry),
            "channel": "".join(ch for ch in (entry.get("channel") or entry.get("uploader") or "")
                               if ch.isprintable())[:80],
            "query": query,
        })
    return out


def score(candidate, today=None):
    """Views per day since upload. Higher means it keeps getting watched."""
    today = today or datetime.date.today()
    views = candidate.get("views") or 0
    uploaded = candidate.get("upload_date")
    if not uploaded:
        return float(views) / 365.0
    days = max(1, (today - uploaded).days)
    return float(views) / days


def screen(candidates, config, known_ids, today=None):
    """Split candidates into kept and rejected, with the reason written down."""
    today = today or datetime.date.today()
    kept, rejected = [], []
    for candidate in candidates:
        reason = None
        duration = candidate.get("duration")
        if duration is not None:
            if duration < config["min_duration"] or duration > config["max_duration"]:
                reason = "duration"
        if reason is None and (candidate.get("views") or 0) < config["min_views"]:
            reason = "views"
        if reason is None and candidate.get("upload_date"):
            if (today - candidate["upload_date"]).days > config["max_age_days"]:
                reason = "age"
        if reason is None and candidate["id"] and candidate["id"] in known_ids:
            reason = "duplicate"
        if reason:
            rejected.append((candidate, reason))
            continue
        candidate["score"] = round(score(candidate, today), 1)
        kept.append(candidate)
    kept.sort(key=lambda item: item["score"], reverse=True)
    return kept, rejected


LOCK_STALE = 1800      # a build that has not moved for half an hour is a dead one


def _lock_path():
    return os.path.join(mizan_refs.data_dir(), "discover.lock")


def _take_lock():
    """One build at a time: the install kicks one off, the logon task another."""
    path = _lock_path()
    if os.path.isfile(path):
        try:
            if time.time() - os.path.getmtime(path) < LOCK_STALE:
                return False
        except OSError:
            pass
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
    except OSError:
        return True
    return True


def _touch_lock():
    try:
        os.utime(_lock_path(), None)
    except OSError:
        pass


def _drop_lock():
    try:
        os.unlink(_lock_path())
    except OSError:
        pass


def _ref_key(ref):
    """What makes two stored references the same one."""
    return (ref.get("source_url") or ref.get("path")
            or "%s|%s" % (ref.get("name"), ref.get("file")))


def _save_merged(data):
    """Save without dropping a reference that appeared while this run was measuring."""
    current = mizan_refs.load()
    have = {_ref_key(ref) for ref in data["refs"]}
    for ref in current["refs"]:
        if _ref_key(ref) not in have:
            data["refs"].append(ref)
    mizan_refs.save(data)


def run(config, log=print, today=None, measure=mizan_metrics.measure):
    """Search every query, screen, measure what survives, store it with provenance."""
    if not _take_lock():
        log("  فيه بناء مكتبة شغال دلوقتي — مفيش حاجة اتعملت.")
        return {"busy": True, "added": [], "rejected": [], "found": 0, "kept": 0,
                "searches_ok": 0, "saved": False}
    try:
        return _run_locked(config, log, today, measure)
    finally:
        _drop_lock()


def _run_locked(config, log, today, measure):
    today = today or datetime.date.today()
    data = mizan_refs.load()
    known = {ref.get("video_id") for ref in data["refs"] if ref.get("video_id")}
    seen = set()
    pool, rejected = [], []
    failed_search, failed_fetch = [], []
    searches_ok = 0
    for query in config["queries"]:
        _touch_lock()
        try:
            found = search(query, config["per_query"])
        except mizan_net.NetError as exc:
            failed_search.append((query, str(exc)))
            log("  بحث فشل · المصدر: YouTube · الاستعلام: %s · السبب: %s" % (query, exc))
            continue
        searches_ok += 1
        log("  %s: %d نتيجة" % (query, len(found)))
        for candidate in found:
            if candidate["id"] in seen:
                continue
            seen.add(candidate["id"])
            pool.append(candidate)
    kept, screened_out = screen(pool, config, known, today)
    rejected.extend(screened_out)
    # كل اللي اتخطى بيتكتب بسببه: السجل لازم يوضح ليه الحاجة اترفضت
    for candidate, reason in screened_out[:40]:
        log("    اتخطى الفلتر · %s · السبب: %s"
            % ((candidate.get("title") or candidate.get("id"))[:60],
               REJECT_TEXT.get(reason, reason)))
    if len(screened_out) > 40:
        log("    و%d كمان اتخطوا الفلتر، بالسبب نفسه." % (len(screened_out) - 40))
    kept = kept[:config["max_total"]]

    added = []
    for candidate in kept:
        _touch_lock()
        work = mizan_media.work_dir("mizan-ref-")
        try:
            log("  بيقيس: %s" % (candidate["title"][:60] or candidate["id"]))
            try:
                path = mizan_net.fetch(candidate["url"], work, manual=False)
            except mizan_net.NetError as exc:
                rejected.append((candidate, "fetch"))
                failed_fetch.append((candidate["url"], str(exc)))
                log("    اتخطى التحميل · المصدر: %s · الرابط: %s · السبب: %s"
                    % (candidate.get("channel") or "YouTube", candidate["url"], exc))
                continue
            try:
                metrics = measure(path)
            except Exception as exc:                        # noqa: BLE001
                rejected.append((candidate, "measure"))
                log("    اتخطى: القياس فشل (%s)" % exc)
                continue
            if config.get("vertical_only") and metrics["height"] <= metrics["width"]:
                rejected.append((candidate, "horizontal"))
                log("    اتخطى: مش طولي (%dx%d)" % (metrics["width"], metrics["height"]))
                continue
            metrics["file"] = candidate["title"] or candidate["id"]
            metrics["source_url"] = candidate["url"]
            metrics["site"] = "YouTube"
            metrics["downloaded"] = True
            ref = {
                "name": "@%s" % (candidate["channel"] or "اكتشاف"),
                "path": "",
                "source_url": candidate["url"],
                "video_id": candidate["id"],
                "file": metrics["file"],
                "size": metrics.get("size_mb", 0),
                "mtime": 0,
                "metrics": metrics,
                "provenance": {
                    "query": candidate["query"],
                    "discovered_at": today.isoformat(),
                    "platform": "YouTube",
                    "channel": candidate["channel"],
                    "views": candidate["views"],
                    "upload_date": candidate["upload_date"].isoformat()
                    if candidate["upload_date"] else None,
                    "score_views_per_day": candidate["score"],
                },
            }
            data["refs"].append(ref)
            added.append(ref)
            known.add(candidate["id"])
            log("    اتضاف · %s · %s · %s"
                % (ref["file"][:50], ref["source_url"], ref["name"]))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    if failed_search or failed_fetch:
        log("  فشل: %d بحث و%d تحميل — كل واحد مذكور فوق بمصدره وسببه."
            % (len(failed_search), len(failed_fetch)))
    if not searches_ok and not added:
        # every search failed: this is not a refresh, so nothing on disk changes.
        log("  كل عمليات البحث فشلت — مفيش حاجة اتكتبت.")
        log("  خلص: مفيش حاجة اتضافت · %d بحث فشل · المكتبة زي ما هي." % len(failed_search))
        return {"added": [], "rejected": rejected, "found": len(pool), "kept": len(kept),
                "searches_ok": 0, "saved": False, "failed_search": failed_search,
                "failed_fetch": failed_fetch}
    if added:
        log("  خلص: اتضاف %d · اتخطى %d · اتشاف %d." % (len(added), len(rejected), len(pool)))
    else:
        log("  خلص: مفيش حاجة جديدة اتضافت · اتشاف %d · اتخطى %d. المكتبة زي ما هي."
            % (len(pool), len(rejected)))
    data["last_run"] = today.isoformat()
    data["config"] = {k: config[k] for k in ("niche", "min_views", "max_duration", "queries")}
    _save_merged(data)
    return {"added": added, "rejected": rejected, "found": len(pool), "kept": len(kept),
            "searches_ok": searches_ok, "saved": True, "failed_search": failed_search,
            "failed_fetch": failed_fetch}


def auto_refresh(config=None, log=print, today=None, force=False,
                 measure=mizan_metrics.measure):
    """The unattended entry point: never prompts, always leaves a record.

    Three outcomes and no others:
      not_due -- the library is younger than the refresh window, nothing was tried
      nothing -- it searched, nothing new passed the gates, the library is unchanged
      failed  -- every search failed, so nothing was written at all
    Adding is the only thing that changes the library. Nothing here removes a
    reference, ever.
    """
    config = config or load_config()
    today = today or datetime.date.today()
    before = len(mizan_refs.load()["refs"])
    due, message = due_for_refresh(config.get("refresh_days", 7), today=today)
    log("mizan discover --auto — %s" % message)
    if not due and not force:
        mizan_autoupdate.record("not_due", 0, before, message)
        return {"state": "not_due", "added": [], "before": before, "after": before,
                "note": message, "searches_ok": 0}
    result = run(config, log=log, today=today, measure=measure)
    if result.get("busy"):
        mizan_autoupdate.record("busy", 0, before, "بناء تاني شغال دلوقتي.")
        return {"state": "busy", "added": [], "before": before, "after": before,
                "note": "فيه بناء مكتبة شغال دلوقتي. المحاولة اتسجلت.", "searches_ok": 0}
    after = len(mizan_refs.load()["refs"])
    added = len(result["added"])
    problems = len(result.get("failed_search") or []) + len(result.get("failed_fetch") or [])
    if not result["searches_ok"]:
        state = "failed"
        note = "كل عمليات البحث فشلت (%d). المكتبة زي ما هي." % problems
    elif added:
        state, note = "added", "اتضاف %d مرجع جديد." % added
    elif [r for r in result["rejected"] if r[1] in ("fetch", "measure")]:
        state = "failed"
        note = ("%d فيديو عدّى الفلتر والتحميل أو القياس فشل. المكتبة زي ما هي. "
                "التفاصيل في السجل: كل مصدر وسببه."
                % len([r for r in result["rejected"] if r[1] in ("fetch", "measure")]))
    else:
        state, note = "nothing", "مفيش جديد عدّى الفلتر. المكتبة زي ما هي."
    mizan_autoupdate.record(state, added, after, note)
    log("  النتيجة: %s — %s" % (state, note))
    return {"state": state, "added": result["added"], "before": before, "after": after,
            "rejected": result["rejected"], "note": note, "searches_ok": result["searches_ok"]}


def due_for_refresh(days=7, today=None):
    """True when the library is older than the refresh window."""
    data = mizan_refs.load()
    last = data.get("last_run")
    if not last:
        return True, "عمر المكتبة: مفيش تشغيل قبل كده"
    today = today or datetime.date.today()
    try:
        ran = datetime.date.fromisoformat(last)
    except ValueError:
        return True, "تاريخ آخر تشغيل مش مفهوم"
    age = (today - ran).days
    return age >= days, "آخر تشغيل: %s (%d يوم)" % (last, age)


def library_status(today=None):
    data = mizan_refs.load()
    today = today or datetime.date.today()
    refs = data["refs"]
    rows = []
    for ref in refs:
        prov = ref.get("provenance") or {}
        discovered = prov.get("discovered_at")
        age = None
        if discovered:
            try:
                age = (today - datetime.date.fromisoformat(discovered)).days
            except ValueError:
                age = None
        rows.append({
            "file": ref.get("file"),
            "name": ref.get("name"),
            "url": ref.get("source_url"),
            "query": prov.get("query"),
            "discovered_at": discovered,
            "age_days": age,
            "views": prov.get("views"),
            "score": prov.get("score_views_per_day"),
            "stale": age is not None and age > 180,
        })
    return {
        "count": len(refs),
        "last_run": data.get("last_run"),
        "niche": (data.get("config") or {}).get("niche"),
        "rows": rows,
        "stale": sum(1 for row in rows if row["stale"]),
        "discovered": sum(1 for row in rows if row["query"]),
    }
