"""mizan -- قياس الفيديو ومقارنته بفيديوهات مرجعية.

كل حاجة على الجهاز: ffmpeg بيفك الملف، والباقي حساب بكود عادي. مفيش موديل،
مفيش تدريب، ومفيش أي حاجة من فيديوهاتك بتطلع من الجهاز. الروابط بتتحمّل،
بتتقاس، وبتتمسح.

    python mizan.py discover [--force] [--dry-run]   يبني مكتبة المراجع بنفسه
    python mizan.py autoupdate enable|disable|status التحديث الأسبوعي لوحده
    python mizan.py autostart enable|disable|status التشغيل الدايم (مراقب الفولدر)
    python mizan.py watch [--once]                 بيراقب فولدر الفيديوهات
    python mizan.py library                          المكتبة ومصدر كل مرجع
    python mizan.py analyze  <ملف أو رابط أو فولدر...>
    python mizan.py refs add <فولدر أو ملف أو رابط...> [--name @اسم]
    python mizan.py refs list
    python mizan.py refs clear
    python mizan.py compare  <ملف أو رابط>
    python mizan.py report   <ملف أو رابط> [--out file.html] [--open]
    python mizan.py selftest
    python mizan.py doctor
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

import mizan_advice
import mizan_asr
import mizan_autoupdate
import mizan_books
import mizan_discover
import mizan_handoff
import mizan_history
import mizan_launcher
import mizan_metrics
import mizan_media
import mizan_net
import mizan_refs
import mizan_report
import mizan_watch

VERSION = "2.8"
FILL = "·"

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _dotted(label, value, width=34):
    pad = max(3, width - len(label))
    return "  %s %s %s" % (label, FILL * pad, value)


def _num(value, digits, unit=""):
    if value is None:
        return "—"
    if digits == 0:
        text = "%d" % round(float(value))
    else:
        text = ("%." + str(digits) + "f") % float(value)
    if unit == "%":
        return text + "%"
    return ("%s %s" % (text, unit)).strip()


def show_metrics(metrics, only_groups=None):
    for group in mizan_metrics.GROUPS:
        if only_groups and group not in only_groups:
            continue
        rows = [r for r in mizan_metrics.CATALOGUE if r[3] == group and metrics.get(r[0]) is not None]
        if not rows:
            continue
        print("\n[%s]" % group)
        for key, label, unit, _g, digits in rows:
            print(_dotted(label, _num(metrics.get(key), digits, unit)))


def show_trace(metrics):
    """Where the aggregates come from: every pause, every cut, every second."""
    trace = metrics.get("trace") or {}
    if not trace:
        return
    print("\n[فين بالظبط]")
    pauses = trace.get("pauses") or []
    if pauses:
        print("  الوقفات (%d):" % len(pauses))
        for item in pauses:
            print("    من %s لـ %s ث  ·  %s ث" % (
                _num(item["start"], 2), _num(item["end"], 2), _num(item["dur"], 2)))
    else:
        print("  الوقفات: مفيش وقفة ٠.٣ ث أو أكتر")
    cuts = trace.get("cuts_at") or []
    if cuts:
        print("  القطعات في: %s" % " · ".join(_num(c, 2) for c in cuts))
    else:
        print("  القطعات: مفيش قطعة")
    segments = metrics.get("transcript_segments") or []
    if segments:
        print("  الكلام المتفرّغ (%d سطر، من %s):" % (len(segments),
                                                     metrics.get("asr_engine") or "نص"))
        for item in segments[:12]:
            print("    %s–%s ث  %s" % (_num(item[0], 2), _num(item[1], 2), item[2]))
        if len(segments) > 12:
            print("    ... و%d سطر كمان في التقرير" % (len(segments) - 12))
    shots = trace.get("scenes") or []
    if len(shots) > 1:
        print("  المشاهد (%d):" % len(shots))
        for shot in shots:
            print("    #%d  %s–%s ث · %s ث · حركة %s · ثابت %s%% · كلام %s%%%s" % (
                shot["index"], _num(shot["start"], 2), _num(shot["end"], 2),
                _num(shot["duration_s"], 2), _num(shot["motion_mean"], 2),
                _num(shot["static_pct"], 1), _num(shot["speech_pct"], 1),
                (" · %d كلمة" % shot["words"]) if shot.get("words") else ""))
    series = trace.get("motion_per_s") or []
    if series:
        low = min(series, key=lambda b: b["mean"])
        high = max(series, key=lambda b: b["mean"])
        print("  أهدأ ثانية: %s ث (حركة %s) · أحرك ثانية: %s ث (حركة %s)" % (
            _num(low["t"], 1), _num(low["mean"], 2),
            _num(high["t"], 1), _num(high["mean"], 2)))
        if len(series) <= 30:
            print("  الحركة كل ثانية: %s" % " · ".join(
                "%s:%s" % (_num(b["t"], 0), _num(b["mean"], 1)) for b in series))
        else:
            print("  الحركة كل ثانية: %d ثانية، التفصيل في التقرير" % len(series))


# ------------------------------------------------------------------ sources

def _measure_url(url, cookies=None, limit=10, want=1, log=print, trace=True, asr=True):
    """Download, measure, delete. Returns a list of {title, site, url, metrics}."""
    items = mizan_net.expand(url, limit=limit, cookies=cookies)
    if want and len(items) > want:
        log("  الرابط فيه %d فيديو، هياخد أول %d." % (len(items), want))
        items = items[:want]
    out = []
    for item in items:
        work = mizan_media.work_dir("mizan-dl-")
        try:
            log("  بينزّل: %s" % (item["title"] or item["id"]))
            path = mizan_net.fetch(item["url"], work, cookies=cookies)
            metrics = mizan_metrics.measure(path, trace=trace, asr=asr, log=log)
            metrics["file"] = item["title"] or os.path.basename(path)
            metrics["source_url"] = item["url"]
            metrics["site"] = item["site"]
            metrics["downloaded"] = True
            out.append(metrics)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return out


def _measure_any(target, cookies=None, limit=10, want=1, log=print, trace=True, asr=True):
    """One target in, a list of measurements out. Files, folders and links."""
    if mizan_net.is_url(target):
        return _measure_url(target, cookies=cookies, limit=limit, want=want, log=log,
                            trace=trace, asr=asr)
    if os.path.isdir(target):
        found = mizan_refs.videos_in(target)
        if not found:
            print("مفيش فيديوهات في الفولدر: %s" % target)
        return [mizan_metrics.measure(path, trace=trace, asr=asr) for path in found]
    if not os.path.isfile(target):
        print("مفيش ملف بالمسار ده: %s" % target)
        return []
    return [mizan_metrics.measure(target, trace=trace, asr=asr)]


def cmd_analyze(args):
    rows = []
    for target in args.videos:
        try:
            measured = _measure_any(target, cookies=args.cookies, limit=args.limit,
                                    want=0 if args.all_items else 1)
        except mizan_net.NetError as exc:
            print("مش قادر أقرا الرابط: %s" % exc)
            continue
        for metrics in measured:
            if args.csv:
                rows.append(metrics)
                continue
            if args.json:
                print(json.dumps(metrics, ensure_ascii=False, indent=1))
                continue
            print("=" * 60)
            print("%s  (%s × %s، %s، %s)" % (
                metrics.get("file"), metrics["width"], metrics["height"],
                metrics["orientation"], _num(metrics["duration_s"], 2, "ث")))
            if metrics.get("source_url"):
                print(metrics["source_url"])
            print("=" * 60)
            show_metrics(metrics)
            show_trace(metrics)
            gaps = mizan_metrics.missing(metrics)
            if gaps:
                print("\nناقص:")
                for gap in gaps:
                    print("  - %s" % gap)
    if args.csv:
        return _write_csv(args.csv, rows)
    return 0


def _write_csv(path, rows):
    import csv
    keys = [row[0] for row in mizan_metrics.CATALOGUE]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["file", "source_url"] + keys)
        for metrics in rows:
            writer.writerow([metrics.get("file"), metrics.get("source_url", "")]
                            + [metrics.get(k) for k in keys])
    print("الجدول: %s  (%d فيديو)" % (os.path.abspath(path), len(rows)))
    return 0


def cmd_refs(args):
    if args.action == "add":
        if not args.targets:
            print("قولي فولدر أو ملفات أو روابط المراجع: mizan refs add <folder|url>")
            return 2
        added = skipped = 0
        for target in args.targets:
            if mizan_net.is_url(target):
                name = args.name or mizan_net.handle_from(target) or mizan_net.site_of(target)
                try:
                    measured = _measure_url(target, cookies=args.cookies,
                                            limit=args.limit, want=0)
                except mizan_net.NetError as exc:
                    print("  فشل: %s" % exc)
                    continue
                for metrics in measured:
                    if mizan_refs.add_metrics(metrics, name):
                        added += 1
                    else:
                        skipped += 1
            else:
                got, dup = mizan_refs.add([target], label=args.name)
                added += got
                skipped += dup
        refs, per = mizan_refs.summary()
        print("\nاتضاف %d فيديو مرجعي، واتخطى %d كان مضاف قبل كده." % (added, skipped))
        print("المراجع دلوقتي: %d فيديو من %d حساب." % (len(refs), len(per)))
        for name, count in sorted(per.items()):
            print("  %s: %d" % (name, count))
        return 0
    if args.action == "clear":
        mizan_refs.clear()
        print("المراجع اتشالت. الفيديوهات نفسها مش بتتلمس، الأرقام بس.")
        return 0
    refs, per = mizan_refs.summary()
    if not refs:
        print("مفيش مراجع. حط فيديوهات في فولدر أو روابط، وشغّل:")
        print("  mizan refs add <folder|url> --name @اسم")
        return 0
    print("المراجع: %d فيديو من %d حساب" % (len(refs), len(per)))
    for name in sorted(per):
        print("\n[%s]  %d فيديو" % (name, per[name]))
        for ref in refs:
            if ref["name"] != name:
                continue
            m = ref["metrics"]
            origin = ref.get("source_url") or ref.get("path", "")
            print("  %s  %s ث  %sx%s  مقاطع/ث %s" % (
                ref["file"][:48], _num(m.get("duration_s"), 1), m.get("width"),
                m.get("height"), _num(m.get("syllables_per_s"), 2)))
            if ref.get("source_url"):
                print("      %s" % origin)
    return 0


def _one_measurement(args, target):
    measured = _measure_any(target, cookies=args.cookies, limit=args.limit, want=1)
    if not measured:
        return None
    return measured[0]


def cmd_compare(args):
    try:
        metrics = _one_measurement(args, args.video)
    except mizan_net.NetError as exc:
        print("مش قادر أقرا الرابط: %s" % exc)
        return 1
    if metrics is None:
        return 1
    rows = mizan_refs.compare(metrics)
    refs, per = mizan_refs.summary()
    mode = mizan_refs.verdict_mode(len(refs))
    print("=" * 60)
    if mode == "none":
        print("%s — مفيش فيديوهات مرجعية لسه" % metrics.get("file"))
        print("=" * 60)
        print("\nالمقارنة محتاجة فيديوهات من الحسابات اللي بتقارن نفسك بيهم،")
        print("فولدر لكل حساب أو رابط حساب، جوّه فيديوهين أو تلاتة:")
        print('  mizan refs add "D:\\\\refs\\\\@account" --name @account')
        print('  mizan refs add "https://www.tiktok.com/@account" --name @account')
        print("\nوتحت أرقامك لوحدها. مفيش عمود مراجع، ومفيش حكم أعلى/أقل،")
        print("لأن الحكم من غير مراجع بيبقى تخمين.")
    else:
        print("%s  مقابل %d فيديو مرجعي من %d حساب" % (
            metrics.get("file"), len(refs), len(per)))
        print("=" * 60)
        if mode == "single":
            print("\nمرجع واحد بس: تحت كل قياس رقم الفيديو المرجعي، مش مدى.")
            print("رقم واحد مش مدى، فمفيش حكم أعلى/أقل. ضيف فيديو تاني على الأقل.")
        elif mode == "thin":
            print("\nمرجعين بس: المدى اللي تحت هو الفرق بين الفيديوين دول، مش مدى الحساب.")
            print("تلاتة أو أكتر هو اللي يخلي المدى معناه حاجة.")
    for group in mizan_metrics.GROUPS:
        group_rows = [r for r in rows if r["group"] == group]
        if not group_rows:
            continue
        print("\n[%s]" % group)
        for row in group_rows:
            mine = _num(row["mine"], row["digits"], row["unit"])
            if row["band"] is None:
                print("  %s\n      فيديوك %s · مفيش مرجع للقياس ده" % (row["label"], mine))
            elif mode == "single":
                print("  %s\n      فيديوك %s · المرجع %s" % (
                    row["label"], mine, _num(row["band"]["median"], row["digits"])))
            else:
                band = row["band"]
                print("  %s\n      فيديوك %s · مراجع: وسيط %s (من %s لـ %s) · %s" % (
                    row["label"], mine,
                    _num(band["median"], row["digits"]),
                    _num(band["min"], row["digits"]),
                    _num(band["max"], row["digits"]),
                    row["status"]))
    lines, note = mizan_advice.build(metrics, rows, mode)
    print("\n[التوصية]")
    print("  " + mizan_advice.header())
    if note:
        print("  " + note)
    for line in lines:
        print("  - %s" % mizan_advice.render(line))
    gaps = mizan_metrics.missing(metrics)
    if gaps:
        print("\nناقص:")
        for gap in gaps:
            print("  - %s" % gap)
    return 0


def cmd_report(args):
    """فيديو واحد داخل، ملف أرقام واحد خارج — يتسلّم للي بيعمل المونتاج."""
    try:
        metrics = _one_measurement(args, args.video)
    except mizan_net.NetError as exc:
        print("مش قادر أقرا الرابط: %s" % exc)
        return 1
    if metrics is None:
        return 1
    rows = mizan_refs.compare(metrics)
    refs, per = mizan_refs.summary()
    mode = mizan_refs.verdict_mode(len(refs))
    lines, note = mizan_advice.build(metrics, rows, mode)
    mizan_history.add(metrics, rows, lines,
                      file_id=os.path.abspath(args.video) if os.path.isfile(args.video)
                      else metrics.get("file"))

    if args.html:
        good, good_note = mizan_advice.strengths(rows, mode)
        past = mizan_history.load()["videos"]
        own = mizan_history.own_rows(metrics, past)
        counts, total = mizan_history.recurring()
        repeat = mizan_advice.recurring(lines, counts, total)
        page = mizan_report.build(metrics, rows, len(refs), sorted(per), lines, note,
                                  strengths=good, strengths_note=good_note, own_rows=own,
                                  recurring=repeat, history_count=len(past))
        out = args.out or (os.path.splitext(os.path.basename(args.video))[0] + "-mizan.html")
        mizan_report.write(out, page)
        print("التقرير: %s" % os.path.abspath(out))
        if args.open:
            if os.name == "nt":
                os.startfile(out)                              # noqa: S606
            else:
                subprocess.Popen(["xdg-open", out])            # noqa: S603,S607
        return 0

    command = mizan_handoff.command_line(sys.argv[1:] or ["report", args.video])
    text, payload = mizan_handoff.build(metrics, rows, refs, per, lines, note,
                                        command, VERSION)
    md_path, json_path = mizan_handoff.paths_for(args.video, args.out)
    mizan_handoff.write(md_path, json_path, text, payload)
    print("التقرير: %s" % os.path.abspath(md_path))
    print("الأرقام: %s" % os.path.abspath(json_path))
    if args.open:
        print("  (--open بيشتغل مع --html؛ الملفين اللي فوق مفتوحين من أي برنامج)")
    return 0


def cmd_books(args):
    """قايمة الكتب: هو اللي بيجيب النسخة، والأداة مابتشتريش ولا بتدوّر عليها."""
    action = args.action
    if action == "path":
        print(mizan_books.store_path())
        return 0
    if action == "add":
        if not args.title:
            print("محتاج --title. مثال: mizan books add --title \"اسم الكتاب\" --author \"...\"")
            return 2
        book, created = mizan_books.add(args.title, author=args.author or "",
                                        edition=args.edition or "", why=args.why or "",
                                        priority=args.priority)
        print("%s: %s" % ("اتضاف" if created else "اتحدّث", book["title"]))
        if book.get("why"):
            print("  ليه: %s" % book["why"])
        print("  الأولوية: %s" % mizan_books.PRIORITIES.get(int(book["priority"]), ""))
        print("  القايمة كلها: mizan books list")
        return 0
    if action == "remove":
        if not (args.title or args.index):
            print("محتاج --title أو --index.")
            return 2
        gone = mizan_books.remove(args.title or args.index)
        if not gone:
            print("مش لاقي الكتاب ده في القايمة.")
            return 1
        print("اتشال: %s" % gone["title"])
        return 0
    print("كتب محتاجها — النسخة بتاعتك إنت:")
    print("")
    print(mizan_books.as_markdown())
    print("")
    print("  الملف: %s" % mizan_books.store_path())
    print("  زوّد: mizan books add --title \"...\" --author \"...\" --edition \"...\" "
          "--why \"...\" --priority 1")
    print("  الأداة مابتشتريش كتاب، ومبتدوّرش على نسخة من كتاب مدفوع، ومبتعدّيش أي حجب.")
    return 0


def cmd_version(args):
    print("mizan %s" % VERSION)
    return 0


def cmd_watch(args):
    folder = args.folder or mizan_watch.inbox_dir()
    if not args.once:
        print("mizan watch — بيلف كل %d ثانية" % args.interval)
    return mizan_watch.run(once=args.once, folder=folder, interval=args.interval,
                           open_report=not args.no_open)


def cmd_autostart(args):
    if args.action == "enable":
        out = mizan_autoupdate.enable(kind="watch", dry_run=args.dry_run)
        if out.get("dry_run"):
            print(out["xml"])
            print(out["message"])
            return 0
        print(out["message"])
        if not out["ok"]:
            return 1
        print("  الفولدر: %s" % mizan_watch.inbox_dir())
        print("  حط أي فيديو فيه، والتقرير بيفتح لوحده.")
        return 0
    if args.action == "disable":
        out = mizan_autoupdate.disable(kind="watch")
        print(out["message"])
        return 0 if out["ok"] else 1
    state = mizan_autoupdate.status(kind="watch")
    print("mizan autostart")
    print("  المهمة: %s" % state["task"])
    if not state["scheduler"]:
        print("  الحالة: مفيش جدولة على الجهاز (التشغيل الدايم على ويندوز بس)")
    elif state["registered"]:
        print("  الحالة: متسجلة — بتبدأ مع الدخول")
    else:
        print("  الحالة: مش متسجلة — شغّل: mizan autostart enable")
    print("  المراقب شغال دلوقتي: %s" % ("أيوه" if mizan_watch.running() else "لأ"))
    print("  الفولدر: %s" % mizan_watch.inbox_dir())
    last = mizan_watch.last_report()
    if last:
        print("  آخر فيديو: %s" % os.path.basename(last["path"]))
        if last.get("error"):
            print("    فشل: %s" % last["error"])
        elif last.get("report"):
            print("    التقرير: %s" % last["report"])
    else:
        print("  آخر فيديو: مفيش — الفولدر لسه فاضي")
    print("  فيديوهاتك المتسجلة: %d" % len(mizan_history.load()["videos"]))
    return 0


AUTO_AR = {
    "busy": "فيه بناء شغال",
    "not_due": "المكتبة لسه جديدة",
    "nothing": "مفيش جديد",
    "added": "اتضاف جديد",
    "failed": "فشل",
}


def _file_logger(path):
    def log(message):
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write("%s  %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                                        message))
        except OSError:
            pass
    return log


def cmd_autoupdate(args):
    if args.action == "enable":
        times = tuple(t.strip() for t in str(args.times).split(",") if t.strip())
        out = mizan_autoupdate.enable(times=times, dry_run=args.dry_run)
        if out.get("dry_run"):
            print(out["xml"])
            print("الأمر: %s" % " ".join(out["command"]))
            print(out["message"])
            return 0
        print(out["message"])
        if not out["ok"]:
            return 1
        print("  المهمة: %s" % mizan_autoupdate.TASK_NAME)
        if out.get("times"):
            print("  المواعيد: %s كل يوم" % " و".join(out["times"]))
        if out.get("start"):
            print("  أول تشغيل: %s" % out["start"])
        print("  بتشغّل: %s discover --auto" % os.path.join(mizan_autoupdate.tool_dir(), "mizan.py"))
        print("  آخر محاولة: mizan autoupdate status   |   توقف: mizan autoupdate disable")
        return 0
    if args.action == "disable":
        out = mizan_autoupdate.disable()
        print(out["message"])
        return 0 if out["ok"] else 1
    state = mizan_autoupdate.status()
    print("mizan autoupdate")
    print("  المهمة: %s" % state["task"])
    if not state["scheduler"]:
        print("  الحالة: مفيش جدولة على الجهاز (التحديث التلقائي على ويندوز بس)")
    elif state["registered"]:
        print("  الحالة: متسجلة")
    else:
        print("  الحالة: مش متسجلة — شغّل: mizan autoupdate enable")
    if state.get("account"):
        print("  الحساب: %s (LeastPrivilege، من غير كلمة سر محفوظة)" % state["account"])
    if state.get("times"):
        print("  المواعيد: %s كل يوم · StartWhenAvailable: %s"
              % (" و".join(state["times"]), "مفعّل" if state["start_when_available"] else "مقفول"))
    print("  المكتبة: %d مرجع" % state["library"])
    if state["last_attempt"]:
        print("  آخر محاولة: %s — %s" % (state["last_attempt"],
                                         AUTO_AR.get(state["last_result"], state["last_result"] or "")))
        if state["last_added"]:
            print("    اتضاف فيها: %d" % state["last_added"])
        if state["days_since"] is not None and state["days_since"] >= 8:
            print("    تحذير: آخر محاولة بقالها %d يوم — المهمة ممكن تكون مش بتشتغل."
                  % state["days_since"])
    else:
        print("  آخر محاولة: مفيش — مفيش تشغيل تلقائي حصل لسه")
    tail = state["log"]
    if tail:
        print("  آخر السجل:")
        for line in tail:
            print("    %s" % line)
    return 0


def cmd_discover(args):
    config = mizan_discover.load_config(args.config)
    if args.queries:
        config["queries"] = [q.strip() for q in args.queries.split(",") if q.strip()]
    if args.limit:
        config["per_query"] = args.limit
    if args.max:
        config["max_total"] = args.max
    if args.min_views is not None:
        config["min_views"] = args.min_views

    if args.auto:
        if args.dry_run:
            print("--auto مش بينفع مع --dry-run.")
            return 2
        logfile = args.log or mizan_autoupdate.log_path()
        folder = os.path.dirname(logfile)
        if folder:
            os.makedirs(folder, exist_ok=True)
        log = _file_logger(logfile)
        log("--- تشغيل تلقائي %s ---" % datetime.date.today().isoformat())
        out = mizan_discover.auto_refresh(config, log=log, force=args.force)
        log("--- خلص %s: %s ---"
            % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), out["state"]))
        print("تحديث تلقائي: %s — %s (المكتبة: %d)"
              % (AUTO_AR.get(out["state"], out["state"]), out["note"], out["after"]))
        return 0

    print("mizan discover — المجال: %s" % config["niche"])
    print("  الحد الأدنى: %d مشاهدة، مدة %d-%d ثانية، أقدم من %d يوم يتخطى"
          % (config["min_views"], config["min_duration"], config["max_duration"],
             config["max_age_days"]))
    if not args.force:
        due, message = mizan_discover.due_for_refresh(config["refresh_days"])
        print("  %s" % message)
        if not due:
            print("  المكتبة لسه جديدة. عايز تحديث دلوقتي؟ زوّد --force")
            return 0
    if args.dry_run:
        data = mizan_refs.load()
        known = {ref.get("video_id") for ref in data["refs"] if ref.get("video_id")}
        pool, rejected = [], []
        for query in config["queries"]:
            try:
                found = mizan_discover.search(query, config["per_query"])
            except mizan_net.NetError as exc:
                print("  بحث فشل (%s): %s" % (query, exc))
                continue
            pool.extend(found)
        seen, unique = set(), []
        for candidate in pool:
            if candidate["id"] in seen:
                continue
            seen.add(candidate["id"])
            unique.append(candidate)
        kept, screened = mizan_discover.screen(unique, config, known)
        print("\n  اتلاقى %d، عدّى الفلتر %d:" % (len(unique), len(kept)))
        for candidate in kept[:config["max_total"]]:
            print("    %s · %s مشاهدة · %s · %s" % (
                (candidate["title"] or candidate["id"])[:50],
                candidate["views"], candidate["query"], candidate["score"]))
        if screened:
            print("\n  اتخطى %d:" % len(screened))
            for candidate, reason in screened:
                print("    %s — %s" % ((candidate["title"] or candidate["id"])[:44],
                                       mizan_discover.REJECT_TEXT.get(reason, reason)))
        print("\n  ده تشغيل تجريبي: مفيش تحميل ومفيش إضافة.")
        return 0

    result = mizan_discover.run(config)
    if result.get("busy"):
        print("\n  فيه بناء مكتبة شغال دلوقتي. استنى يخلص وشغّل تاني.")
        return 0
    refs, per = mizan_refs.summary()
    print("\n  اتشاف %d، عدّى الفلتر %d، اتضاف %d، اتخطى %d"
          % (result["found"], result["kept"], len(result["added"]), len(result["rejected"])))
    if result["rejected"]:
        counts = {}
        for _candidate, reason in result["rejected"]:
            counts[reason] = counts.get(reason, 0) + 1
        for reason, count in sorted(counts.items(), key=lambda item: -item[1]):
            print("    %s: %d" % (mizan_discover.REJECT_TEXT.get(reason, reason), count))
    print("  المكتبة: %d فيديو من %d حساب" % (len(refs), len(per)))
    print("  التحديث الجاي: كل %d يوم (mizan discover)" % config["refresh_days"])
    return 0


def cmd_library(args):
    status = mizan_discover.library_status()
    if not status["count"]:
        print("المكتبة فاضية. شغّل: mizan discover")
        return 0
    print("المكتبة: %d فيديو، منهم %d اتلاقوا بالبحث و%d اتضافوا بإيد"
          % (status["count"], status["discovered"], status["count"] - status["discovered"]))
    print("  آخر تشغيل: %s" % (status["last_run"] or "مفيش"))
    if status["niche"]:
        print("  المجال: %s" % status["niche"])
    if status["stale"]:
        print("  في %d فيديو أقدم من ١٨٠ يوم — الأرقام بتتغير، يستاهلوا تحديث." % status["stale"])
    print("")
    for row in status["rows"]:
        bits = ["  %s" % (row["file"] or "")[:44]]
        if row["query"]:
            bits.append("بحث: %s" % row["query"])
        if row["discovered_at"]:
            bits.append("يوم %s" % row["discovered_at"])
        if row["views"]:
            bits.append("%s مشاهدة" % row["views"])
        if row["score"]:
            bits.append("%s/يوم" % row["score"])
        if row["stale"]:
            bits.append("قديم")
        print(" · ".join(bits))
    return 0


def cmd_launcher(args):
    """Write (or check) the `mizan` command that sits on PATH."""
    folder = os.path.abspath(args.path or os.path.dirname(os.path.abspath(__file__)))
    python = args.python or sys.executable
    script = os.path.join(folder, "mizan.py")
    if args.check:
        ok, reason = mizan_launcher.verify(os.path.join(folder, mizan_launcher.NAME),
                                           python, script)
        if ok:
            print("mizan.cmd: تمام — ASCII، CRLF، وبينادي المحرك بمسارات كاملة.")
            return 0
        print("mizan.cmd: فيه مشكلة — %s" % reason)
        print("  المسار: %s" % os.path.join(folder, mizan_launcher.NAME))
        return 1
    got = mizan_launcher.install(folder, python, script)
    if got["ok"]:
        print("mizan.cmd: اتكتب واتقرا صح — %s" % got["path"])
        return 0
    print("mizan.cmd: اتكتب بس مش سليم — %s" % got["reason"])
    print("  المسار: %s" % got["path"])
    return 1


def cmd_doctor(args):
    ok = True
    print("mizan doctor")
    print("  النسخة: %s" % VERSION)
    print("  python: %s" % sys.version.split()[0])
    for name in (mizan_media.EXE, mizan_media.PEXE):
        try:
            path = mizan_media.find_tool(name)
            print("  %s: %s" % (name, path))
        except mizan_media.MediaError as exc:
            ok = False
            print("  %s: مش موجود (%s)" % (name, exc))
    ytdlp = mizan_net.version()
    if ytdlp:
        print("  yt-dlp: %s — قراءة الروابط شغالة" % ytdlp)
    else:
        print("  yt-dlp: مش موجود — الملفات شغالة، الروابط لأ")
    said = mizan_asr.status()
    if said["ok"]:
        print("  whisper: %s — عدد الكلمات شغال" % said["cli"])
        print("    الموديل: %s" % said["model"])
    else:
        print("  whisper: مش موجود — عدد الكلمات مش مقاس")
        print("    دورت في:")
        for place in (said.get("places") or [said["fix"]]):
            print("      %s" % place)
        print("    وعلى PATH.")
        print("    حط whisper-cli.exe والموديل (ggml-*.bin) في: %s" % said["fix"])
        print("    أو حدّد المسار: set MIZAN_WHISPER=<مسار whisper-cli.exe>")
    here = os.path.dirname(os.path.abspath(__file__))
    shim = os.path.join(here, mizan_launcher.NAME)
    if os.path.isfile(shim):
        lok, lwhy = mizan_launcher.verify(shim, sys.executable, os.path.join(here, "mizan.py"))
        if lok:
            print("  الأمر mizan: تمام (%s)" % shim)
        else:
            ok = False
            print("  الأمر mizan: فيه مشكلة — %s" % lwhy)
            print("    صلّحه بالأمر: mizan launcher")
    else:
        print("  الأمر mizan: مش متسجل (شغّل install.ps1 تاني، أو mizan launcher)")
    print("  بيانات المراجع: %s" % mizan_refs.store_path())
    refs, per = mizan_refs.summary()
    print("  المراجع: %d فيديو من %d حساب" % (len(refs), len(per)))
    if args.url:
        print("\n  بيجرّب رابط: %s" % args.url)
        try:
            items = mizan_net.expand(args.url, limit=1, cookies=args.cookies)
            print("  تمام: %s" % (items[0]["title"] or items[0]["id"]))
        except mizan_net.NetError as exc:
            ok = False
            print("  فشل: %s" % exc)
    return 0 if ok else 1


# ---------------------------------------------------------------- selftest

def _ff(args):
    exe = mizan_media.find_tool(mizan_media.EXE)
    proc = subprocess.run([exe, "-nostdin", "-v", "error", "-y"] + args,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise mizan_media.MediaError(proc.stderr.decode("utf-8", "replace")[-400:])
    return proc


def _build_fixtures(folder):
    size = "s=240x426:r=30"
    made = {}
    made["static"] = os.path.join(folder, "static.mp4")
    _ff(["-f", "lavfi", "-i", "color=c=black:%s:d=3" % size, "-c:v", "libx264",
         "-pix_fmt", "yuv420p", made["static"]])

    made["cut"] = os.path.join(folder, "cut.mp4")
    _ff(["-f", "lavfi", "-i", "color=c=red:%s:d=1.5" % size,
         "-f", "lavfi", "-i", "color=c=blue:%s:d=1.5" % size,
         "-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", made["cut"]])

    made["move"] = os.path.join(folder, "move.mp4")
    _ff(["-f", "lavfi", "-i", "testsrc2=s=240x426:r=30:d=3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", made["move"]])

    made["speech"] = os.path.join(folder, "speech.mp4")
    _ff(["-f", "lavfi", "-i", "sine=frequency=220:duration=4",
         "-f", "lavfi", "-i", "color=c=black:%s:d=4" % size,
         "-af", "volume='if(lt(mod(t,1),0.5),1,0)':eval=frame",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-shortest", made["speech"]])

    made["syll"] = os.path.join(folder, "syll.mp4")
    _ff(["-f", "lavfi", "-i", "sine=frequency=300:duration=2",
         "-f", "lavfi", "-i", "color=c=black:%s:d=2" % size,
         "-af", "volume='0.5+0.5*sin(2*PI*5*t)':eval=frame",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-shortest", made["syll"]])

    made["wide"] = os.path.join(folder, "wide.mp4")
    _ff(["-f", "lavfi", "-i", "testsrc2=s=426x240:r=30:d=3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", made["wide"]])

    made["silent"] = os.path.join(folder, "silent.mp4")
    _ff(["-f", "lavfi", "-i", "color=c=black:%s:d=2" % size,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", made["silent"]])
    return made


def _advice_fixture():
    """A metrics dict and a row set where one number is far outside the range."""
    metrics = {"duration_s": 18.0, "dead_air_pct": 43.0, "lufs_i": -27.5}
    rows = [
        {"key": "dead_air_pct", "label": "نسبة الهوا الميت", "unit": "%", "digits": 1,
         "mine": 43.0, "band": {"n": 3, "min": 10.0, "max": 15.0, "median": 12.0},
         "status": "أعلى"},
        {"key": "lufs_i", "label": "الصوت المدمج", "unit": "LUFS", "digits": 1,
         "mine": -27.5, "band": {"n": 3, "min": -27.6, "max": -27.0, "median": -27.3},
         "status": "في المدى"},
    ]
    return metrics, rows


def cmd_selftest(args):
    folder = tempfile.mkdtemp(prefix="mizan-selftest-")
    checks = []

    def check(name, condition, detail="", skipped=False):
        checks.append((name, None if skipped else bool(condition), detail))

    try:
        made = _build_fixtures(folder)

        static = mizan_metrics.measure(made["static"])
        check("فيديو ثابت: مفيش قطعات", static["cuts"] == 0, "cuts=%s" % static["cuts"])
        check("فيديو ثابت: الحركة صفر", static["motion_mean"] < 0.2, "motion=%s" % static["motion_mean"])
        check("فيديو ثابت: فريمات ثابتة ١٠٠٪", static["static_pct"] > 99, "static=%s" % static["static_pct"])
        check("فيديو من غير صوت: مفيش أرقام كلام", not static.get("has_audio"),
              "has_audio=%s" % static.get("has_audio"))

        cut = mizan_metrics.measure(made["cut"])
        check("قطعة واحدة: بتتحسب واحدة", cut["cuts"] == 1, "cuts=%s" % cut["cuts"])
        check("قطعة واحدة: متوسط المشهد نص المدة", abs(cut["mean_shot_s"] - 1.5) < 0.2,
              "mean_shot=%s" % cut["mean_shot_s"])

        move = mizan_metrics.measure(made["move"])
        check("حركة: أعلى من الثابت", move["motion_mean"] > static["motion_mean"] + 0.5,
              "move=%s static=%s" % (move["motion_mean"], static["motion_mean"]))
        check("حركة: فريمات ثابتة قليلة", move["static_pct"] < 30, "static=%s" % move["static_pct"])

        speech = mizan_metrics.measure(made["speech"])
        check("كلام: ٤ مقاطع", speech["segments"] == 4, "segments=%s" % speech["segments"])
        check("كلام: زمن الكلام ثانيتين", abs(speech["speech_s"] - 2.0) < 0.35,
              "speech=%s" % speech["speech_s"])
        check("كلام: ٣ وقفات", speech["pause_count"] == 3, "pauses=%s" % speech["pause_count"])
        check("كلام: نص الفيديو هوا ميت", abs(speech["dead_air_pct"] - 50) < 8,
              "dead=%s" % speech["dead_air_pct"])

        syll = mizan_metrics.measure(made["syll"])
        check("مقاطع: ١٠ في ثانيتين ±٣٠٪", abs(syll["syllables"] - 10) <= 3,
              "syllables=%s" % syll["syllables"])

        transcript = os.path.join(folder, "speech.txt")
        with open(transcript, "w", encoding="utf-8") as fh:
            fh.write(" ".join(["كلمة"] * 10))
        with_words = mizan_metrics.measure(made["speech"], transcript=transcript)
        expected = round(10 / (with_words["speech_s"] / 60.0))
        check("كلمات/دقيقة: من النص", with_words["wpm_speech"] == expected,
              "wpm=%s expected=%s" % (with_words["wpm_speech"], expected))

        silent = mizan_metrics.measure(made["silent"])
        check("من غير صوت: التقرير بيقول ناقص", bool(mizan_metrics.missing(silent)),
              "missing=%s" % mizan_metrics.missing(silent))

        rows = mizan_refs.compare(static, {"version": 1, "refs": [
            {"name": "t", "file": "a", "path": "a", "size": 1, "mtime": 1, "metrics": static},
            {"name": "t", "file": "b", "path": "b", "size": 1, "mtime": 1, "metrics": move},
        ]})
        in_band = [r for r in rows if r["key"] == "motion_mean"]
        check("مقارنة: القيمة داخل المدى", in_band and in_band[0]["status"] == "في المدى",
              "row=%s" % (in_band[0] if in_band else None))

        bare = mizan_report.build(static, mizan_refs.compare(static, {"refs": []}), 0, [], [], None)
        check("تقرير من غير مراجع: عمودين بس", "وسيط المراجع" not in bare and "فيديوك" in bare,
              "len=%d" % len(bare))
        page = mizan_report.build(static, rows, 2, ["t"], [], None)
        check("تقرير: HTML مكتمل", page.startswith("<!doctype html>") and "</html>" in page
              and "الصورة" in page, "len=%d" % len(page))

        # advice
        metrics, adv_rows = _advice_fixture()
        lines, note = mizan_advice.build(metrics, adv_rows, "full")
        check("توصية: الرقم اللي بره المدى بيطلع", len(lines) == 1 and lines[0]["key"] == "dead_air_pct",
              "lines=%s" % [l["key"] for l in lines])
        check("توصية: الرقم اللي جوه المدى مبيطلعش",
              all(l["key"] != "lufs_i" for l in lines), "lines=%s" % [l["key"] for l in lines])
        check("توصية: مفيش حكم بكلمة وحش", "وحش" not in mizan_advice.render(lines[0])
              and "سيء" not in mizan_advice.render(lines[0]), "")
        thin_lines, thin_note = mizan_advice.build(metrics, adv_rows, "thin")
        check("توصية: مرجعين بس مفيش توصية", thin_lines == [] and thin_note, "note=%s" % thin_note)
        none_lines, none_note = mizan_advice.build(metrics, adv_rows, "none")
        check("توصية: مفيش مراجع مفيش توصية", none_lines == [] and none_note, "note=%s" % none_note)

        # discovery, with the network replaced by fixtures
        import datetime
        saved_search = mizan_discover.search
        saved_fetch = mizan_net.fetch
        saved_data = os.environ.get("MIZAN_DATA")
        try:
            os.environ["MIZAN_DATA"] = os.path.join(folder, "lib")
            mizan_refs.clear()
            today = datetime.date.today()

            def fake_search(query, limit):
                return [
                    {"id": "v1", "title": "شغال", "url": "https://x/watch?v=v1",
                     "duration": 60, "views": 250000,
                     "upload_date": today - datetime.timedelta(days=30),
                     "channel": "قناة", "query": query},
                    {"id": "h1", "title": "افقي", "url": "https://x/watch?v=h1",
                     "duration": 60, "views": 90000,
                     "upload_date": today - datetime.timedelta(days=20),
                     "channel": "قناة", "query": query},
                    {"id": "v2", "title": "قليل", "url": "https://x/watch?v=v2",
                     "duration": 60, "views": 100,
                     "upload_date": today - datetime.timedelta(days=20),
                     "channel": "قناة", "query": query},
                    {"id": "v1", "title": "شغال", "url": "https://x/watch?v=v1",
                     "duration": 60, "views": 250000,
                     "upload_date": today - datetime.timedelta(days=30),
                     "channel": "قناة", "query": query},
                ]

            def fake_fetch(url, workdir, cookies=None, max_height=1080, manual=True):
                target = os.path.join(workdir, url.rsplit("=", 1)[-1] + ".mp4")
                shutil.copyfile(made["wide"] if url.endswith("=h1") else made["speech"], target)
                return target

            mizan_discover.search = fake_search
            mizan_net.fetch = fake_fetch
            config = dict(mizan_discover.DEFAULT_CONFIG)
            config["queries"] = ["استراتيجيات البيع"]
            result = mizan_discover.run(config, log=lambda *a, **k: None)
            reasons = {reason for _c, reason in result["rejected"]}
            check("اكتشاف: الفيديو اللي بيشتغل بس هو اللي بيتضاف",
                  len(result["added"]) == 1, "added=%d" % len(result["added"]))
            check("اكتشاف: الافقي والمشاهدات القليلة بيتخطوا",
                  "horizontal" in reasons and "views" in reasons, "reasons=%s" % sorted(reasons))
            prov = (result["added"][0].get("provenance") or {}) if result["added"] else {}
            check("اكتشاف: كل مرجع معاه بحثه وتاريخه",
                  prov.get("query") == "استراتيجيات البيع" and prov.get("discovered_at"),
                  "prov=%s" % prov)
            status = mizan_discover.library_status()
            check("اكتشاف: المكتبة بتعد اللي اتلاقى بالبحث",
                  status["count"] == 1 and status["discovered"] == 1,
                  "count=%s discovered=%s" % (status["count"], status["discovered"]))
            fresh, _msg = mizan_discover.due_for_refresh(7)
            check("اكتشاف: مفيش تحديث قبل أسبوع", fresh is False, "due=%s" % fresh)

            # السجل: قبول برقمه، رفض بسببه، وتشغيل ملقاش حاجة
            os.environ["MIZAN_DATA"] = os.path.join(folder, "lib-log")
            mizan_refs.clear()
            collected = []
            mizan_discover.run(config, log=lambda line, *a: collected.append(str(line)))
            accepted_lines = [l for l in collected if "اتضاف ·" in l]
            rejected_lines = [l for l in collected if "اتخطى الفلتر" in l and "السبب:" in l]
            closing = [l for l in collected if "خلص:" in l]
            check("سجل: التشغيل بيكتب اللي اتضاف بمساره",
                  bool(accepted_lines) and "https://x/watch?v=v1" in accepted_lines[0],
                  accepted_lines[0][:60] if accepted_lines else "مفيش")
            measured_out = [l for l in collected if "اتخطى: مش طولي" in l]
            check("سجل: التشغيل بيكتب اللي اترفض وسببه",
                  bool(rejected_lines) and any("قليل" in l for l in rejected_lines)
                  and bool(measured_out),
                  rejected_lines[0][:60] if rejected_lines else "مفيش")
            check("سجل: التشغيل بيسيب سطر ختامي",
                  bool(closing) and "اتضاف" in closing[-1], closing[-1][:60] if closing else "مفيش")

            mizan_discover.search = lambda q, l: []
            mizan_refs.clear()
            empty = []
            mizan_discover.run(config, log=lambda line, *a: empty.append(str(line)))
            check("سجل: تشغيل ملقاش حاجة بيقولها بالصراحة",
                  any("مفيش حاجة جديدة اتضافت" in l for l in empty)
                  and any("خلص:" in l for l in empty), "")
        finally:
            mizan_discover.search = saved_search
            mizan_net.fetch = saved_fetch
            if saved_data is None:
                os.environ.pop("MIZAN_DATA", None)
            else:
                os.environ["MIZAN_DATA"] = saved_data

        # autoupdate: the weekly task, against a stand-in scheduler
        import builtins
        import contextlib
        import io
        fake_schtasks = os.path.join(folder, "fake_schtasks.py")
        fake_src = chr(10).join([
            "import json, os, sys",
            "state = os.environ['FAKE_STATE']",
            "log = os.environ['FAKE_LOG']",
            "args = sys.argv[1:]",
            "open(log, 'a', encoding='utf-8').write(json.dumps(args) + chr(10))",
            "action = args[0].lower() if args else ''",
            "registered = os.path.isfile(state)",
            "if action == '/create':",
            "    open(state, 'w').write('1'); print('SUCCESS'); sys.exit(0)",
            "if action == '/query':",
            "    sys.exit(0 if registered else 1)",
            "if action == '/delete':",
            "    if registered:",
            "        os.unlink(state); print('SUCCESS'); sys.exit(0)",
            "    print('ERROR: not found'); sys.exit(1)",
            "sys.exit(2)",
            "",
        ])
        with open(fake_schtasks, "w", encoding="utf-8") as fh:
            fh.write(fake_src)

        auto_env = {key: os.environ.get(key) for key in
                    ("MIZAN_SCHTASKS", "FAKE_STATE", "FAKE_LOG", "MIZAN_DATA")}
        state_file = os.path.join(folder, "task.state")
        call_log = os.path.join(folder, "schtasks.log")
        saved_search = mizan_discover.search
        saved_input = builtins.input
        try:
            os.environ["MIZAN_DATA"] = os.path.join(folder, "auto")
            os.environ["MIZAN_SCHTASKS"] = fake_schtasks
            os.environ["FAKE_STATE"] = state_file
            os.environ["FAKE_LOG"] = call_log

            os.environ["USERNAME"] = "Fantastic"
            os.environ["USERDOMAIN"] = "LAPTOP"
            try:
                xml = mizan_autoupdate.task_xml(
                    starts=["2026-12-14T09:00:00", "2026-12-14T15:00:00",
                            "2026-12-14T21:00:00"])
            finally:
                os.environ.pop("USERNAME", None)
                os.environ.pop("USERDOMAIN", None)
            check("تحديث تلقائي: تلات مرات في اليوم، كل واحدة يومية",
                  xml.count("<CalendarTrigger>") == 3
                  and xml.count("<ScheduleByDay>") == 3
                  and xml.count("<DaysInterval>1</DaysInterval>") == 3
                  and "2026-12-14T09:00:00" in xml and "2026-12-14T15:00:00" in xml
                  and "2026-12-14T21:00:00" in xml,
                  "triggers=%d" % xml.count("<CalendarTrigger>"))
            check("تحديث تلقائي: بيلحق الفايت ومش بيتوقف على البطارية",
                  "<StartWhenAvailable>true</StartWhenAvailable>" in xml
                  and "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>" in xml
                  and "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>" in xml
                  and "discover --auto" in xml, "")
            check("تحديث تلقائي: مفيش تشغيل عند الدخول في المهمة دي",
                  "<LogonTrigger>" not in xml, "")
            check("تحديث تلقائي: الحساب مكتوب في المهمة بأقل صلاحية",
                  "<UserId>LAPTOP\\Fantastic</UserId>" in xml
                  and "<RunLevel>LeastPrivilege</RunLevel>" in xml
                  and "<LogonType>InteractiveToken</LogonType>" in xml, "")
            fires = [mizan_autoupdate.next_fire(at) for at in mizan_autoupdate.FIRE_TIMES]
            now_stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:00")
            check("تحديث تلقائي: المواعيد كلها جاية وثلاثتهم مختلفين",
                  len(set(fires)) == 3 and all(f > now_stamp for f in fires),
                  ",".join(fires))

            def sched_calls():
                if not os.path.isfile(call_log):
                    return []
                with open(call_log, encoding="utf-8") as fh:
                    return [json.loads(line) for line in fh if line.strip()]

            first = mizan_autoupdate.enable()
            check("تحديث تلقائي: enable بيسجّل المهمة",
                  first["ok"] and any(c[:2] == ["/Create", "/TN"] for c in sched_calls()),
                  first.get("message", ""))
            body = ""
            if os.path.isfile(mizan_autoupdate.xml_path()):
                with open(mizan_autoupdate.xml_path(), encoding="utf-16") as fh:
                    body = fh.read()
            check("تحديث تلقائي: المهمة بتشغّل الأداة بمسار كامل",
                  os.path.join(mizan_autoupdate.tool_dir(), "mizan.py") in body
                  and sys.executable in body, "")
            check("تحديث تلقائي: status بيشوفها متسجلة",
                  mizan_autoupdate.status()["registered"] is True, "")
            again = mizan_autoupdate.enable()
            creates = [c for c in sched_calls() if c[:2] == ["/Create", "/TN"]]
            check("تحديث تلقائي: enable تاني بيستبدل مش بيضيف",
                  again["ok"] and len(creates) == 2 and all("/F" in c for c in creates), "")
            off = mizan_autoupdate.disable()
            check("تحديث تلقائي: disable بيشيلها",
                  off["ok"] and mizan_autoupdate.status()["registered"] is False,
                  off.get("message", ""))
            off2 = mizan_autoupdate.disable()
            check("تحديث تلقائي: disable تاني مبيكسرش حاجة",
                  off2["ok"] and off2.get("already") is True, off2.get("message", ""))
            os.environ["MIZAN_SCHTASKS"] = "none"
            none_out = mizan_autoupdate.enable()
            check("تحديث تلقائي: من غير جدولة بيقول لأ بهدوء",
                  none_out["ok"] is False and none_out["reason"] == "no-scheduler",
                  none_out.get("message", ""))
            os.environ["MIZAN_SCHTASKS"] = fake_schtasks

            base = {"version": 1, "refs": [
                {"name": "@a", "path": "", "source_url": "https://x/watch?v=old1",
                 "video_id": "old1", "file": "old1", "size": 1, "mtime": 0,
                 "metrics": speech},
                {"name": "@b", "path": "", "source_url": "https://x/watch?v=old2",
                 "video_id": "old2", "file": "old2", "size": 1, "mtime": 0,
                 "metrics": move}]}
            mizan_refs.save(base)
            quiet_cfg = dict(mizan_discover.DEFAULT_CONFIG)
            quiet_cfg["queries"] = ["استراتيجيات البيع"]
            builtins.input = lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("سأل وهو المفروض ميسألش"))

            mizan_discover.search = lambda q, l: []
            quiet = mizan_discover.auto_refresh(quiet_cfg, log=lambda *a, **k: None, force=True)
            ids = sorted(ref["video_id"] for ref in mizan_refs.load()["refs"])
            check("تحديث تلقائي: مفيش جديد = المكتبة زي ما هي",
                  quiet["state"] == "nothing" and ids == ["old1", "old2"],
                  "state=%s ids=%s" % (quiet["state"], ids))
            check("تحديث تلقائي: المحاولة بتتسجل حتى لو مفيش جديد",
                  (mizan_autoupdate.read_record() or {}).get("result") == "nothing", "")

            def trap(q, l):
                raise AssertionError("بحث وهو المفروض ميبحثش")

            mizan_discover.search = trap
            still = mizan_discover.auto_refresh(quiet_cfg, log=lambda *a, **k: None)
            check("تحديث تلقائي: جوه السبعة أيام مبيدوّرش ولا بيسأل",
                  still["state"] == "not_due", "state=%s" % still["state"])

            mizan_refs.save(base)
            before_bytes = open(mizan_refs.store_path(), "rb").read()

            def boom(q, l):
                raise mizan_net.NetError("الشبكة واقفة")

            mizan_discover.search = boom
            bad = mizan_discover.auto_refresh(quiet_cfg, log=lambda *a, **k: None, force=True)
            after_bytes = open(mizan_refs.store_path(), "rb").read()
            check("تحديث تلقائي: بحث فشل كله = مفيش كتابة خالص",
                  bad["state"] == "failed" and after_bytes == before_bytes,
                  "state=%s same=%s" % (bad["state"], after_bytes == before_bytes))
            check("تحديث تلقائي: الفشل بيتسجل",
                  (mizan_autoupdate.read_record() or {}).get("result") == "failed", "")

            # a candidate that passes the gates and is then filtered out is
            # "nothing", not a failure
            def horizontal_only(q, l):
                return [{"id": "hz1", "title": "افقي", "url": "https://x/watch?v=hz1",
                         "duration": 60, "views": 90000,
                         "upload_date": datetime.date.today(),
                         "channel": "قناة", "query": q}]

            mizan_discover.search = horizontal_only
            saved_fetch = mizan_net.fetch
            mizan_net.fetch = lambda url, workdir, cookies=None, max_height=1080, manual=True: shutil.copyfile(
                made["wide"], os.path.join(workdir, "hz1.mp4"))
            try:
                hz = mizan_discover.auto_refresh(quiet_cfg, log=lambda *a, **k: None, force=True)
            finally:
                mizan_net.fetch = saved_fetch
            check("تحديث تلقائي: اللي بيتخطى بفلتر مش فشل",
                  hz["state"] == "nothing", "state=%s" % hz["state"])

            os.environ["MIZAN_DATA"] = os.path.join(folder, "auto2")
            mizan_refs.save(base)
            logfile = os.path.join(folder, "auto.log")
            mizan_discover.search = lambda q, l: []
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = main(["discover", "--auto", "--log", logfile])
            text = ""
            if os.path.isfile(logfile):
                with open(logfile, encoding="utf-8") as fh:
                    text = fh.read()
            check("تحديث تلقائي: الأمر بيكتب سجل لوحده من غير ما يسأل",
                  code == 0 and "تشغيل تلقائي" in text and "النتيجة" in text,
                  "code=%s" % code)

            # a second build cannot start while one is running
            mizan_refs.save(base)
            lock = os.path.join(os.environ["MIZAN_DATA"], "discover.lock")
            with open(lock, "w", encoding="utf-8") as fh:
                fh.write("999")
            busy = mizan_discover.run(quiet_cfg, log=lambda *a, **k: None)
            os.unlink(lock)
            check("اكتشاف: بناءين في نفس الوقت مبيحصلوش",
                  busy.get("busy") is True and len(mizan_refs.load()["refs"]) == 2,
                  "busy=%s" % busy.get("busy"))
        finally:
            mizan_discover.search = saved_search
            builtins.input = saved_input
            for key, value in auto_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        # always-on: the folder watcher, the strengths, and his own history
        import mizan_history
        import mizan_watch
        watch_env = {key: os.environ.get(key) for key in
                     ("MIZAN_DATA", "MIZAN_INBOX", "MIZAN_REPORTS", "MIZAN_SCHTASKS",
                      "FAKE_STATE", "FAKE_LOG")}
        try:
            os.environ["MIZAN_DATA"] = os.path.join(folder, "watch-data")
            inbox = os.path.join(folder, "inbox")
            reports = os.path.join(folder, "reports")
            os.makedirs(inbox, exist_ok=True)
            os.environ["MIZAN_INBOX"] = inbox
            os.environ["MIZAN_REPORTS"] = reports

            # strengths and the noise floor, on rows built from real references
            refs3 = {"version": 1, "refs": [
                {"name": "@a", "file": "a", "path": "a", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=3.0)},
                {"name": "@b", "file": "b", "path": "b", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=5.0)},
                {"name": "@c", "file": "c", "path": "c", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=7.0)}]}
            inside = dict(static, motion_mean=4.0)
            rows3 = mizan_refs.compare(inside, refs3)
            good, good_note = mizan_advice.strengths(rows3, "full")
            keys = [item["key"] for item in good]
            check("مميزات: الرقم اللي جوه المدى بيتقال", "motion_mean" in keys,
                  "keys=%s" % keys[:4])
            words = ("وحش", "سيء", "ممتاز", "ضعيف")
            check("مميزات: مفيش حكم بكلمة",
                  good and not any(w in mizan_advice.render_strength(good[0]) for w in words),
                  "")
            thin_good, thin_note = mizan_advice.strengths(rows3, "thin")
            check("مميزات: أقل من تلات مراجع بتقول كده",
                  thin_good == [] and thin_note, "note=%s" % thin_note)

            # a one-percent difference is noise, not a change to make
            noise_refs = {"version": 1, "refs": [
                {"name": "@a", "file": "a", "path": "a", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=4.60)},
                {"name": "@b", "file": "b", "path": "b", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=4.62)},
                {"name": "@c", "file": "c", "path": "c", "size": 1, "mtime": 1,
                 "metrics": dict(static, motion_mean=4.64)}]}
            noise_rows = mizan_refs.compare(dict(static, motion_mean=4.65), noise_refs)
            noise_lines, _n = mizan_advice.build(dict(static, motion_mean=4.65),
                                                 noise_rows, "full")
            check("توصية: فرق ١٪ بيتحسب ضجة مش توصية",
                  all(line["key"] != "motion_mean" for line in noise_lines),
                  "lines=%s" % [line["key"] for line in noise_lines])

            # his own history
            mizan_history.add(dict(static, file="واحد.mp4"), rows3, [],
                              file_id="one", when=datetime.date(2026, 1, 1))
            mizan_history.add(dict(static, file="اتنين.mp4", motion_mean=6.0), rows3, [],
                              file_id="two", when=datetime.date(2026, 1, 2))
            med = mizan_history.medians()
            check("سجل: متوسطك انت بيتحسب من فيديوهاتك",
                  "motion_mean" in med and med["motion_mean"]["n"] == 2,
                  "med=%s" % (med.get("motion_mean"),))
            own = mizan_history.own_rows(dict(static, motion_mean=8.0))
            check("سجل: الفرق عن متوسطك بيطلع", any(r["key"] == "motion_mean" for r in own),
                  "keys=%s" % [r["key"] for r in own][:4])
            counts, total = mizan_history.recurring()
            check("سجل: التكرار عبر فيديوهاتك بيتحسب", total == 2, "total=%s" % total)

            # the watcher: a video lands, the report appears
            mizan_refs.save(refs3)
            landed = os.path.join(inbox, "وصل.mp4")
            shutil.copyfile(made["speech"], landed)
            state = mizan_watch.load_state()
            first = mizan_watch.tick(inbox, state, open_report=False, log=lambda *a, **k: None)
            second = mizan_watch.tick(inbox, state, open_report=False, log=lambda *a, **k: None)
            made_report = os.path.join(reports, "وصل-mizan.html")
            check("مراقب: الفيديو اللي نزل اتقاس والتقرير اتكتب",
                  not first and len(second) == 1 and os.path.isfile(made_report),
                  "first=%s second=%s" % (len(first), len(second)))
            page = ""
            if os.path.isfile(made_report):
                with open(made_report, encoding="utf-8") as fh:
                    page = fh.read()
            check("تقرير: فيه المميزات والفروق مع بعض",
                  "المميزات" in page and "اللي يتغير" in page and "جوه مدى المراجع" in page,
                  "len=%d" % len(page))
            third = mizan_watch.tick(inbox, state, open_report=False, log=lambda *a, **k: None)
            check("مراقب: نفس الفيديو مبينقاسش مرتين", third == [], "done=%d" % len(third))

            growing = os.path.join(inbox, "بيتنقل.mp4")
            with open(growing, "wb") as fh:
                fh.write(b"\x00" * 2048)
            mizan_watch.tick(inbox, state, open_report=False, log=lambda *a, **k: None)
            with open(growing, "ab") as fh:
                fh.write(b"\x00" * 2048)
            waiting = mizan_watch.tick(inbox, state, open_report=False, log=lambda *a, **k: None)
            check("مراقب: الملف اللي لسه بيتنقل بيستنى",
                  all("بيتنقل" not in path for path, _r in waiting),
                  "done=%s" % [os.path.basename(p) for p, _r in waiting])

            check("مراقب: نسخة واحدة بس في نفس الوقت",
                  mizan_watch.acquire_lock() is True
                  and mizan_watch.acquire_lock() is False, "")
            mizan_watch.release_lock()

            # the always-on task itself
            wx = mizan_autoupdate.watch_xml()
            check("تشغيل دايم: بيقوم مع الدخول وبيعيد لو وقع ومفيش حد زمني",
                  "<LogonTrigger>" in wx and "<RestartOnFailure>" in wx
                  and "PT0S" in wx and "<CalendarTrigger>" not in wx, "")
            os.environ["MIZAN_SCHTASKS"] = os.path.join(folder, "fake_schtasks.py")
            os.environ["FAKE_STATE"] = os.path.join(folder, "watch.state")
            os.environ["FAKE_LOG"] = os.path.join(folder, "watch.log")
            watch_on = mizan_autoupdate.enable(kind="watch")
            watch_off = mizan_autoupdate.disable(kind="watch")
            check("تشغيل دايم: enable و disable على مهمة المراقب",
                  watch_on["ok"] and watch_off["ok"]
                  and mizan_autoupdate.status(kind="watch")["registered"] is False, "")
        finally:
            for key, value in watch_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        # the Windows failure: a drive colon inside an ffmpeg filter option
        if os.name == "nt":
            check("معايرة: مسار فيه نقطتين (زي C: على ويندوز) مبيقطعش الفلتر",
                  None, "بيتجرب على لينكس بس", skipped=True)
        else:
            colon_dir = os.path.join(folder, "a:b")
            os.makedirs(colon_dir, exist_ok=True)
            colon_values = mizan_media.motion(made["move"], colon_dir)
            check("معايرة: مسار فيه نقطتين (زي C: على ويندوز) مبيقطعش الفلتر",
                  len(colon_values) > 10, "values=%d" % len(colon_values))

        # calibration: a signal whose pauses we know exactly
        tone = os.path.join(folder, "calib.mp4")
        _ff(["-f", "lavfi", "-i", "sine=frequency=300:duration=3",
             "-f", "lavfi", "-i", "color=c=black:s=240x426:d=3",
             "-af", "volume='if(between(t,1,2),0,1)':eval=frame",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", tone])
        calib = mizan_metrics.measure(tone, trace=True)
        cal_pauses = (calib.get("trace") or {}).get("pauses") or []
        check("معايرة: الوقفة اللي حطيناها في الثانية ١–٢ بتتلقى بنفس التوقيت",
              len(cal_pauses) == 1
              and abs(cal_pauses[0]["start"] - 1.0) <= 0.12
              and abs(cal_pauses[0]["end"] - 2.0) <= 0.12,
              "pauses=%s" % cal_pauses)

        # calibration 2: a cut we placed ourselves, and a still stretch we placed ourselves
        cut_trace = (mizan_metrics.measure(made["cut"], trace=True).get("trace") or {})
        cut_at = (cut_trace.get("cuts_at") or [None])[0]
        check("معايرة: القطعة اللي حطيناها في ١.٥ ث بتتلقى في مكانها",
              cut_at is not None and abs(cut_at - 1.5) <= 0.15, "cut_at=%s" % cut_at)

        still_then_move = os.path.join(folder, "still-then-move.mp4")
        _ff(["-f", "lavfi", "-i", "color=c=black:s=240x426:r=30:d=2",
             "-f", "lavfi", "-i", "testsrc2=s=240x426:r=30:d=2",
             "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264",
             "-pix_fmt", "yuv420p", still_then_move])
        sm = mizan_metrics.measure(still_then_move, trace=True)
        buckets = (sm.get("trace") or {}).get("motion_per_s") or []
        first_half = [b["static_pct"] for b in buckets if b["t"] < 2.0]
        second_half = [b["static_pct"] for b in buckets if b["t"] >= 2.0]
        check("معايرة: الثبات في أول ثانيتين والحركة بعده بيتقاسوا صح",
              first_half and second_half
              and min(first_half) >= 90 and max(second_half) <= 10
              and abs(sm["static_longest_s"] - 2.0) <= 0.2,
              "static_first=%s static_second=%s longest=%s"
              % (first_half, second_half, sm["static_longest_s"]))

        loud = os.path.join(folder, "loud.mp4")
        _ff(["-f", "lavfi", "-i", "sine=frequency=300:duration=3",
             "-f", "lavfi", "-i", "color=c=black:s=240x426:d=3",
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=7",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", loud])
        loudness = mizan_metrics.measure(loud)
        check("معايرة: مستوى الصوت المقصود -16 LUFS بيتقاس في نفس المكان",
              loudness.get("lufs_i") is not None
              and abs(float(loudness["lufs_i"]) + 16) <= 1.5,
              "lufs=%s" % loudness.get("lufs_i"))

        # scenes: every shot with its own length, motion and speech
        shot_rows = (sm.get("trace") or {}).get("scenes") or []
        check("مشاهد: القطعة بتقسم الفيديو مشهدين بالمدد الصح",
              len(shot_rows) == 2
              and abs(shot_rows[0]["duration_s"] - 2.0) <= 0.15
              and abs(shot_rows[1]["duration_s"] - 2.0) <= 0.15,
              "scenes=%s" % [s["duration_s"] for s in shot_rows])
        check("مشاهد: الثابت والمتحرك بيتفصلوا في المشهد الصح",
              len(shot_rows) == 2 and shot_rows[0]["static_pct"] >= 90
              and shot_rows[1]["static_pct"] <= 10,
              "static=%s" % [s["static_pct"] for s in shot_rows])
        synthetic = {
            "duration_s": 10.0,
            "trace": {"cuts_at": [4.0],
                      "speech_spans": [[0.0, 4.0], [4.0, 10.0]],
                      "motion_per_s": [{"t": float(i), "mean": 1.0, "p95": 1.0,
                                        "static_pct": 0.0} for i in range(10)]},
            "transcript_segments": [[0.0, 3.0, "كلمة كلمة"],
                                    [3.5, 5.0, "كلمة كلمة كلمة"]],
        }
        split = mizan_metrics.scenes(synthetic)
        check("مشاهد: السطر اللي بيقطع مشهدين مبيتحسبش مرتين",
              [row["words"] for row in split] == [2, 3]
              and sum(row["words"] for row in split) == 5,
              "words=%s" % [row["words"] for row in split])
        one_shot = (mizan_metrics.measure(made["speech"], trace=True).get("trace") or {}).get("scenes") or []
        check("مشاهد: فيديو من غير قطعات = مشهد واحد فيه الكلام كله",
              len(one_shot) == 1 and one_shot[0]["speech_pct"] > 40,
              "scenes=%s" % one_shot)

        # traceability: every aggregate number has a place inside the video
        trace_env = os.environ.get("MIZAN_DATA")
        try:
            os.environ["MIZAN_DATA"] = os.path.join(folder, "trace-store")
            traced = mizan_metrics.measure(made["speech"], trace=True)
            tr = traced.get("trace") or {}
            cut_trace = (mizan_metrics.measure(made["cut"], trace=True).get("trace") or {})
            check("تتبع: كل وقفة لها بداية ونهاية",
                  len(tr.get("pauses") or []) == traced["pause_count"]
                  and all("start" in p and "end" in p for p in tr.get("pauses") or []),
                  "pauses=%s count=%s" % (len(tr.get("pauses") or []), traced["pause_count"]))
            check("تتبع: القطعات بتوقيتاتها",
                  len(cut_trace.get("cuts_at") or []) == 1,
                  "cuts_at=%s" % (cut_trace.get("cuts_at"),))
            check("تتبع: الحركة بالثانية",
                  abs(len(tr.get("motion_per_s") or []) - traced["duration_s"]) <= 1,
                  "buckets=%s dur=%s" % (len(tr.get("motion_per_s") or []), traced["duration_s"]))
            page = mizan_report.build(traced, mizan_refs.compare(traced, {"refs": []}), 0, [],
                                      [], None, strengths=[], strengths_note="نص")
            check("تتبع: التقرير بيقول كل رقم فين",
                  "فين بالظبط" in page and "الوقفة" in page
                  and ("القطعات في" in page or "مفيش قطعة" in page),
                  "len=%d" % len(page))
            mizan_refs.add([made["cut"]], label="@t", log=lambda *a, **k: None)
            kept = mizan_refs.load()["refs"]
            check("تتبع: المراجع مش بتخزن سيريال الثانية",
                  bool(kept) and all("trace" not in (r.get("metrics") or {}) for r in kept),
                  "refs=%d" % len(kept))
        finally:
            if trace_env is None:
                os.environ.pop("MIZAN_DATA", None)
            else:
                os.environ["MIZAN_DATA"] = trace_env

        # words: the local engine, or an honest "not measured"
        import mizan_asr
        asr_env = {key: os.environ.get(key) for key in
                   ("MIZAN_DATA", "MIZAN_WHISPER", "MIZAN_WHISPER_MODEL")}
        try:
            os.environ["MIZAN_DATA"] = os.path.join(folder, "asr")
            fake_whisper = os.path.join(folder, "fake-whisper.py")
            with open(fake_whisper, "w", encoding="utf-8") as fh:
                fh.write(chr(10).join([
                    "import sys",
                    "args = sys.argv[1:]",
                    "base = None",
                    "for i, a in enumerate(args):",
                    "    if a == '-of':",
                    "        base = args[i + 1]",
                    "lines = [('00:00:00,000', '00:00:02,500', 'كلمة كلمة كلمة'),",
                    "         ('00:00:03,300', '00:00:05,100', 'كلمة كلمة'),",
                    "         ('00:00:05,900', '00:00:07,400', 'كلمة')]",
                    "out = []",
                    "for n, (a, b, t) in enumerate(lines, 1):",
                    "    out.append('%d' % n + chr(10) + a + ' --> ' + b + chr(10) + t + chr(10))",
                    "open(base + '.srt', 'w', encoding='utf-8').write(chr(10).join(out))",
                    "",
                ]))
            fake_model = os.path.join(folder, "ggml-base.bin")
            with open(fake_model, "wb") as fh:
                fh.write(b"\x00" * 16)
            os.environ["MIZAN_WHISPER"] = fake_whisper
            os.environ["MIZAN_WHISPER_MODEL"] = fake_model

            said = mizan_metrics.measure(made["syll"], asr=True, trace=True)
            check("كلمات: بتتجاب من المحرك المحلي وتتوقّت",
                  said.get("words") == 6 and said.get("words_source") == "whisper"
                  and len(said.get("transcript_segments") or []) == 3,
                  "words=%s source=%s" % (said.get("words"), said.get("words_source")))
            check("كلمات: كلمة/ثانية بتتحسب من الكلام",
                  said.get("words_per_s") == round(6 / said["speech_s"], 2)
                  and said.get("wpm_speech"),
                  "per_s=%s wpm=%s" % (said.get("words_per_s"), said.get("wpm_speech")))
            again = mizan_asr.transcribe(made["syll"])
            check("كلمات: التفريغ بيتخزن ومبيتعادش", again.get("cached") is True, "")

            os.environ["MIZAN_DATA"] = os.path.join(folder, "asr-bare")
            saved_find = mizan_asr.find_cli
            mizan_asr.find_cli = lambda: (None, ["/nope/whisper-cli.exe"])
            try:
                bare = mizan_metrics.measure(made["syll"], asr=True)
                gaps = mizan_metrics.missing(bare)
            finally:
                mizan_asr.find_cli = saved_find
            check("كلمات: من غير محرك بتقول مش مقاس مش رقم مخترع",
                  bare.get("words") is None and bare.get("words_per_s") is None
                  and any("مش مقاس" in gap for gap in gaps),
                  "words=%s" % bare.get("words"))
            # a whisper build with different flags: one retry, then it lands
            picky = os.path.join(folder, "picky-whisper.py")
            counter = os.path.join(folder, "picky-count.txt")
            with open(picky, "w", encoding="utf-8") as fh:
                fh.write(chr(10).join([
                    "import sys, os",
                    "args = sys.argv[1:]",
                    "path = " + repr(counter),
                    "count = int(open(path).read()) if os.path.isfile(path) else 0",
                    "open(path, 'w').write(str(count + 1))",
                    "base = args[args.index('-of') + 1]",
                    "lang = args[args.index('-l') + 1] if '-l' in args else ''",
                    "if lang != 'auto':",
                    "    sys.stderr.write('unknown argument: -l ar')",
                    "    sys.exit(1)",
                    "open(base + '.srt', 'w', encoding='utf-8').write(",
                    "    '1' + chr(10) + '00:00:00,000 --> 00:00:01,000' + chr(10) + 'كلمة' + chr(10))",
                    "",
                ]))
            os.environ["MIZAN_WHISPER"] = picky
            os.environ["MIZAN_DATA"] = os.path.join(folder, "asr-retry")
            retried = mizan_asr.transcribe(made["syll"])
            tries = 0
            if os.path.isfile(counter):
                with open(counter, encoding="utf-8") as fh:
                    tries = int(fh.read().strip() or 0)
            check("كلمات: إصدار مختلف بيتعاد مرة تانية وينجح",
                  retried.get("words") == 1 and tries == 2, "tries=%s" % tries)

            broken = os.path.join(folder, "broken-whisper.py")
            with open(broken, "w", encoding="utf-8") as fh:
                fh.write(chr(10).join([
                    "import sys",
                    "sys.stderr.write('error: failed to load model')",
                    "sys.exit(2)",
                    "",
                ]))
            os.environ["MIZAN_WHISPER"] = broken
            os.environ["MIZAN_DATA"] = os.path.join(folder, "asr-broken")
            message = ""
            try:
                mizan_asr.transcribe(made["syll"])
            except RuntimeError as exc:
                message = str(exc)
            check("كلمات: لو المحرك فشل الرسالة فيها كلامه هو",
                  "failed to load model" in message, message[:70])

            # a Rakza install next door: the engine is shared, not copied
            rakza_base = os.path.join(folder, "rakza-side")
            rakza_tool = os.path.join(rakza_base, "mizan")
            rakza_cli_dir = os.path.join(rakza_base, "Rakza", "resources", "app",
                                         "vendor", "whisper")
            os.makedirs(rakza_tool, exist_ok=True)
            os.makedirs(os.path.join(rakza_cli_dir, "models"), exist_ok=True)
            rakza_cli = os.path.join(rakza_cli_dir, "whisper-cli.exe")
            with open(rakza_cli, "wb") as fh:
                fh.write(b"\x00" * 8)
            rakza_model = os.path.join(rakza_cli_dir, "models", "ggml-small.bin")
            with open(rakza_model, "wb") as fh:
                fh.write(b"\x00" * 8)
            os.environ.pop("MIZAN_WHISPER", None)
            os.environ.pop("MIZAN_WHISPER_MODEL", None)
            saved_tool_dir = mizan_asr.tool_dir
            mizan_asr.tool_dir = lambda: rakza_tool
            try:
                found_cli, _tried = mizan_asr.find_cli()
                found_model = mizan_asr.find_model(found_cli)
            finally:
                mizan_asr.tool_dir = saved_tool_dir
            check("كلمات: بيلاقي محرك Rakza اللي جنبه بدل ما ياخد نسخة",
                  found_cli == rakza_cli and found_model == rakza_model,
                  "cli=%s" % (found_cli,))

            # Windows semantics, tested where they can be tested
            import re as _re
            shaped = mizan_media.filter_path("C:/Users/Fantastic/AppData/Local/Temp/x/m.txt")
            body = shaped[1:-1]
            check("معايرة: مسار ويندوز بيتكتب في الفلتر بالشكل الصح",
                  shaped.startswith("'") and shaped.endswith("'")
                  and "\\" not in body.replace("\\:", "")
                  and _re.findall(r"(?<!\\):", body) == [],
                  shaped)

            captured = []
            saved_run = mizan_media.run
            mizan_media.run = lambda args, timeout=900: (captured.append(list(args)), "")[1]
            try:
                mizan_media.motion(made["move"], folder)
                mizan_media.loudness(made["speech"])
            finally:
                mizan_media.run = saved_run
            clean = all(("null" in argv and argv[-1] == "-" and os.devnull not in argv)
                        for argv in captured)
            check("معايرة: مفيش كتابة على nul — المخرج -f null -", bool(captured) and clean,
                  "calls=%d" % len(captured))

            cpl = os.path.join(folder, "main.cpl")
            with open(cpl, "w", encoding="utf-8") as fh:
                fh.write("x")
            os.environ["MIZAN_WHISPER"] = cpl
            cpl_found, cpl_tried = mizan_asr.find_cli()
            real_engine = os.path.join(folder, "whisper-cli.exe")
            with open(real_engine, "wb") as fh:
                fh.write(b"\x00")
            os.environ["MIZAN_WHISPER"] = real_engine
            real_found = mizan_asr.find_cli()[0]
            # على جهاز فيه محرك حقيقي، رفض الـoverride معناه إن البحث بيكمّل
            # ويلاقي المحرك بتاع الجهاز — فمينفعش نشترط إن مفيش حاجة اتلاقت.
            # الشرط الصح: الـcpl نفسه مايترجعش أبداً، واسم المحرك الصح يعدي.
            check("كلمات: main.cpl مبيتحسبش محرك، والاسم الصح بيعدي",
                  cpl_found != cpl and cpl in cpl_tried
                  and not mizan_asr.looks_like_engine(cpl)
                  and real_found == real_engine,
                  "cpl=%s real=%s" % (cpl_found, real_found))

            page = mizan_report.build(said, mizan_refs.compare(said, {"refs": []}), 0, [],
                                      [], None, strengths=[], strengths_note="نص")
            check("تقرير: الكلام المتفرّغ بتوقيتاته",
                  "الكلام المتفرّغ" in page and "كلمة كلمة كلمة" in page
                  and "2.50" in page, "len=%d" % len(page))

            # تقرير الملف: ماركداون + JSON، والاتنين بيتقروا بعد الكتابة
            hand_rows = mizan_refs.compare(said)
            h_text, h_payload = mizan_handoff.build(
                said, hand_rows, [], {}, [], "مفيش مراجع", 'mizan report "v.mp4"', VERSION)
            check("تقرير ملف: محور لكل قياس في الكاتالوج",
                  len(h_payload["axes"]) == len(mizan_metrics.CATALOGUE)
                  and h_payload["measured_count"] + h_payload["not_measured_count"]
                  == len(mizan_metrics.CATALOGUE),
                  "axes=%d" % len(h_payload["axes"]))
            check("تقرير ملف: مفيش رقم مخترع مكان رقم مش موجود",
                  "None" not in h_text and "nan" not in h_text
                  and all(axis["value"] is not None
                          for axis in h_payload["axes"] if axis["measured"]),
                  "")
            check("تقرير ملف: من غير مراجع بيقول مفيش مراجع",
                  "مفيش فيديوهات مرجعية مسجلة" in h_text
                  and "مفيش مراجع" in h_text, "")
            bare_text, bare_payload = mizan_handoff.build(
                {"file": "x.mp4", "has_audio": False}, [], [], {}, [], "مفيش مراجع",
                "mizan report x.mp4", VERSION)
            gaps = [a for a in bare_payload["axes"] if not a["measured"]]
            check("تقرير ملف: المحور اللي مش مقاس بيقول السبب",
                  len(gaps) == len(mizan_metrics.CATALOGUE)
                  and all(a["reason"].strip() for a in gaps)
                  and "مش مقاس" in bare_text,
                  "gaps=%d" % len(gaps))
            md_path, json_path = mizan_handoff.paths_for(made["syll"])
            mizan_handoff.write(md_path, json_path, h_text, h_payload)
            with open(json_path, encoding="utf-8") as fh:
                back = json.load(fh)
            with open(md_path, encoding="utf-8") as fh:
                first_line = fh.readline().strip()
            check("تقرير ملف: الملفين بيتكتبوا وبيتقرروا صح",
                  os.path.isfile(md_path) and os.path.isfile(json_path)
                  and md_path.endswith("syll-mizan.md")
                  and json_path.endswith("syll-mizan.json")
                  and first_line.startswith("# ميزان: syll.mp4")
                  and back["measured_count"] == h_payload["measured_count"]
                  and back["axes"][0]["value"] == h_payload["axes"][0]["value"],
                  first_line[:40])
        finally:
            for key, value in asr_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        # الكوكيز: مش موجودة في مسار الجمع، وموجودة في الأوامر اليدوية
        discover_help = ""
        analyze_help = ""
        for argv, which in ((["discover", "--help"], "discover"), (["analyze", "--help"], "analyze")):
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    main(argv)
            except SystemExit:
                pass
            if which == "discover":
                discover_help = buf.getvalue()
            else:
                analyze_help = buf.getvalue()
        collector_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "mizan_discover.py"), encoding="utf-8").read()
        check("كوكيز: مش موجودة في discover ولا في مسار الجمع",
              "--cookies" not in discover_help and "cookies" not in collector_src, "")
        check("كوكيز: لسه موجودة في الأوامر اليدوية",
              "--cookies" in analyze_help, "")
        auto_msg = mizan_net._explain("Sign in to confirm you are not a bot",
                                      "https://www.youtube.com/watch?v=x", manual=False)
        hand_msg = mizan_net._explain("Sign in to confirm you are not a bot",
                                      "https://www.youtube.com/watch?v=x", manual=True)
        check("كوكيز: رسالة التشغيل التلقائي بتقول الحل اليدوي مش فلاج مش موجود",
              "mizan refs add" in auto_msg and auto_msg != hand_msg
              and "mizan refs add" not in hand_msg, "")

        # كتب: قايمة منفصلة، مفيش شبكة ولا شراء
        saved_books_data = os.environ.get("MIZAN_DATA")
        os.environ["MIZAN_DATA"] = os.path.join(folder, "books")
        try:
            _one, created = mizan_books.add("كتاب تجريبي", author="مؤلف", edition="٢",
                                            why="محتاجه في المرجع", priority=1)
            mizan_books.add("كتاب تاني", priority=3)
            _again, created_again = mizan_books.add("كتاب تجريبي", priority=2)
            table = mizan_books.as_markdown()
            check("كتب: بتتضاف وبتتحدّث مش بتتكرر",
                  created and not created_again and table.count("كتاب تجريبي") == 1, "")
            check("كتب: كل كتاب ليه عنوان وطبعة ومؤلف وليه وأولوية",
                  "مؤلف" in table and "٢" in table and "محتاجه في المرجع" in table
                  and "مهم" in table and "| 1 |" in table, "")
            check("كتب: بتترتب بالأولوية",
                  table.index("كتاب تجريبي") < table.index("كتاب تاني"), "")
            gone = mizan_books.remove(1)
            check("كتب: بيتشال بالرقم", gone is not None and len(mizan_books.rows()) == 1, "")
            books_src = open(mizan_books.__file__, encoding="utf-8").read()
            check("كتب: الملف جوه data ومفيش فيه شبكة ولا شراء",
                  mizan_books.store_path().endswith("books.json")
                  and "urllib" not in books_src and "subprocess" not in books_src
                  and "requests" not in books_src, "")
        finally:
            if saved_books_data is None:
                os.environ.pop("MIZAN_DATA", None)
            else:
                os.environ["MIZAN_DATA"] = saved_books_data

        # links
        check("رابط: بيتميز عن المسار", mizan_net.is_url("https://x.com/a")
              and not mizan_net.is_url("C:\\a.mp4"), "")
        check("رابط: اسم الحساب من اللينك",
              mizan_net.handle_from("https://www.tiktok.com/@someone/video/1") == "@someone", "")

        # download -> measure -> delete, against a local server, no internet
        import functools
        import http.server
        import socketserver
        import threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        handler = functools.partial(Quiet, directory=folder)
        httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            if not mizan_net.find_ytdlp():
                check("رابط: تحميل وقياس ومسح", None, "yt-dlp مش موجود", skipped=True)
            else:
                work = tempfile.mkdtemp(prefix="mizan-net-")
                try:
                    url = "http://127.0.0.1:%d/speech.mp4" % port
                    path = mizan_net.fetch(url, work)
                    got = mizan_metrics.measure(path)
                    check("رابط: تحميل وقياس ومسح",
                          abs(got["duration_s"] - 4.0) < 0.4 and got["segments"] == 4,
                          "dur=%s seg=%s" % (got["duration_s"], got["segments"]))
                finally:
                    shutil.rmtree(work, ignore_errors=True)
        finally:
            httpd.shutdown()
            httpd.server_close()
        # الأمر mizan: الملف اللي على PATH بيتكتب بايت صح وبيتقرا وبيتحقق منه
        launch_dir = tempfile.mkdtemp(prefix="mizan-launch-")
        fake_py = "C:\\Users\\Fantastic\\AppData\\Local\\Programs\\Python\\Python312\\python.exe"
        made_shim = mizan_launcher.install(launch_dir, fake_py,
                                           os.path.join(launch_dir, "mizan.py"))
        check("أمر mizan: بيتكتب سليم", made_shim["ok"], made_shim["reason"])
        raw = open(made_shim["path"], "rb").read()
        check("أمر mizan: ASCII بس", all(b < 128 for b in raw), "%d بايت" % len(raw))
        check("أمر mizan: CRLF في كل سطر", raw.count(b"\r\n") == raw.count(b"\n")
              and b"\n" in raw, "CRLF=%d" % raw.count(b"\r\n"))
        check("أمر mizan: مسار بايثون كامل ومقتبس",
              ('"%s"' % fake_py) in raw.decode("ascii"), "")
        shim_lines = raw.decode("ascii").rstrip().splitlines()
        check("أمر mizan: بينادي mizan.py بالمعاملات",
              any(line.endswith("%*") for line in shim_lines), "")
        check("أمر mizan: بيرجّع كود الخروج",
              shim_lines[-1].lower().startswith("exit /b"), shim_lines[-1][:40])
        check("أمر mizan: بيحوّل الكونسول UTF-8 ويرجّعه",
              any("chcp 65001" in line for line in shim_lines)
              and any("chcp %MIZAN_OLDCP%" in line for line in shim_lines), "")
        check("أمر mizan: مفيش كود بايثون جوه الملف",
              "import " not in raw.decode("ascii") and "def " not in raw.decode("ascii"), "")
        broken = os.path.join(launch_dir, "broken.cmd")
        open(broken, "wb").write(b"@echo off\nset PYTHONIOENCODING=utf-8\n")
        bad_ok, _bad_why = mizan_launcher.verify(broken)
        check("أمر mizan: السطر اللي بـLF لوحده بيترفض", not bad_ok, "")
        arabic = os.path.join(launch_dir, "arabic.cmd")
        open(arabic, "wb").write("@echo off\r\nrem مش\r\n".encode("utf-8"))
        arab_ok, _arab_why = mizan_launcher.verify(arabic)
        check("أمر mizan: العربي جوه cmd بيترفض", not arab_ok, "")

        # Rakza اللي فكّت في فولدر Rakza جوّه فولدر Rakza: الشكل اللي على جهازه
        nested = tempfile.mkdtemp(prefix="mizan-rakza-")
        deep = os.path.join(nested, "Rakza", "Rakza", "resources", "app", "vendor", "whisper")
        os.makedirs(deep)
        open(os.path.join(deep, "whisper-cli.exe"), "wb").close()
        open(os.path.join(deep, "ggml-medium.bin"), "wb").close()
        keys = ("LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "MIZAN_WHISPER",
                "MIZAN_WHISPER_MODEL")
        saved = dict((key, os.environ.get(key)) for key in keys)
        try:
            os.environ["LOCALAPPDATA"] = nested
            for key in ("MIZAN_WHISPER", "MIZAN_WHISPER_MODEL"):
                os.environ.pop(key, None)
            got_cli, _tried = mizan_asr.find_cli()
            want_cli = os.path.join(deep, "whisper-cli.exe")
            check("rakza: بيدوّر جوّه Rakza\\Rakza", got_cli == want_cli,
                  "cli=%s" % got_cli)
            got_model = mizan_asr.find_model(got_cli) if got_cli else None
            check("rakza: الموديل اللي جانب المحرك بيتلاقى",
                  got_model == os.path.join(deep, "ggml-medium.bin"), "model=%s" % got_model)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            shutil.rmtree(nested, ignore_errors=True)
    except Exception as exc:                                  # noqa: BLE001
        check("تشغيل الفحوص", False, str(exc))

    passed = sum(1 for _n, ok, _d in checks if ok is True)
    skipped = sum(1 for _n, ok, _d in checks if ok is None)
    for name, ok, detail in checks:
        mark = "~" if ok is None else ("✓" if ok else "✗")
        extra = ("  — %s" % detail) if detail and ok is not True else ""
        print("%s %s%s" % (mark, name, extra))
    tail = "\n%d من %d" % (passed, len(checks) - skipped)
    if skipped:
        tail += "، و%d متخطي" % skipped
    print(tail)
    return 0 if passed == len(checks) - skipped else 1


def main(argv):
    parser = argparse.ArgumentParser(prog="mizan", add_help=True)
    subs = parser.add_subparsers(dest="command")

    p = subs.add_parser("analyze")
    p.add_argument("videos", nargs="+")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.add_argument("--json", action="store_true")
    p.add_argument("--csv")
    p.add_argument("--cookies")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--all-items", action="store_true")
    p.add_argument("--no-asr", action="store_true")
    p.add_argument("--lang", default="ar")
    p.set_defaults(func=cmd_analyze)

    p = subs.add_parser("refs")
    p.add_argument("action", choices=["add", "list", "clear"])
    p.add_argument("targets", nargs="*")
    p.add_argument("--name")
    p.add_argument("--cookies")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_refs)

    p = subs.add_parser("compare")
    p.add_argument("video")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.add_argument("--cookies")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_compare)

    p = subs.add_parser("report")
    p.add_argument("video")
    p.add_argument("--out")
    p.add_argument("--html", action="store_true")
    p.add_argument("--open", action="store_true")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.add_argument("--cookies")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_report)

    p = subs.add_parser("discover")
    p.add_argument("--config")
    p.add_argument("--queries")
    p.add_argument("--limit", type=int)
    p.add_argument("--max", type=int)
    p.add_argument("--min-views", type=int)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--auto", action="store_true")
    p.add_argument("--log")
    p.set_defaults(func=cmd_discover)

    p = subs.add_parser("autoupdate")
    p.add_argument("action", choices=["enable", "disable", "status"])
    p.add_argument("--times", default=",".join(mizan_autoupdate.FIRE_TIMES),
                   help="مواعيد التشغيل كل يوم، مفصولة بفاصلة (افتراضي 09:00,15:00,21:00)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_autoupdate)

    p = subs.add_parser("autostart")
    p.add_argument("action", choices=["enable", "disable", "status"])
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_autostart)

    p = subs.add_parser("watch")
    p.add_argument("--once", action="store_true")
    p.add_argument("--folder")
    p.add_argument("--interval", type=int, default=5)
    p.add_argument("--no-open", action="store_true")
    p.set_defaults(func=cmd_watch)

    p = subs.add_parser("library")
    p.set_defaults(func=cmd_library)

    p = subs.add_parser("books")
    p.add_argument("action", nargs="?", default="list",
                   choices=["list", "add", "remove", "path"])
    p.add_argument("--title")
    p.add_argument("--author")
    p.add_argument("--edition")
    p.add_argument("--why")
    p.add_argument("--priority", type=int, default=2)
    p.add_argument("--index", type=int)
    p.set_defaults(func=cmd_books)

    p = subs.add_parser("version")
    p.set_defaults(func=cmd_version)

    p = subs.add_parser("selftest")
    p.set_defaults(func=cmd_selftest)

    p = subs.add_parser("launcher")
    p.add_argument("--path")
    p.add_argument("--python")
    p.add_argument("--check", action="store_true")
    p.set_defaults(func=cmd_launcher)

    p = subs.add_parser("doctor")
    p.add_argument("--url")
    p.add_argument("--cookies")
    p.set_defaults(func=cmd_doctor)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        print(__doc__)
        refs, per = mizan_refs.summary()
        print("المراجع: %d فيديو من %d حساب" % (len(refs), len(per)))
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
