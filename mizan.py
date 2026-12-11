"""mizan -- قياس الفيديو ومقارنته بفيديوهات مرجعية.

كل حاجة على الجهاز: ffmpeg بيفك الملف، والباقي حساب بكود عادي. مفيش موديل،
مفيش تدريب، ومفيش أي حاجة من فيديوهاتك بتطلع من الجهاز. الروابط بتتحمّل،
بتتقاس، وبتتمسح.

    python mizan.py discover [--force] [--dry-run]   يبني مكتبة المراجع بنفسه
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
import json
import os
import shutil
import subprocess
import sys
import tempfile

import mizan_advice
import mizan_discover
import mizan_metrics
import mizan_media
import mizan_net
import mizan_refs
import mizan_report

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


# ------------------------------------------------------------------ sources

def _measure_url(url, cookies=None, limit=10, want=1, log=print):
    """Download, measure, delete. Returns a list of {title, site, url, metrics}."""
    items = mizan_net.expand(url, limit=limit, cookies=cookies)
    if want and len(items) > want:
        log("  الرابط فيه %d فيديو، هياخد أول %d." % (len(items), want))
        items = items[:want]
    out = []
    for item in items:
        work = tempfile.mkdtemp(prefix="mizan-dl-")
        try:
            log("  بينزّل: %s" % (item["title"] or item["id"]))
            path = mizan_net.fetch(item["url"], work, cookies=cookies)
            metrics = mizan_metrics.measure(path)
            metrics["file"] = item["title"] or os.path.basename(path)
            metrics["source_url"] = item["url"]
            metrics["site"] = item["site"]
            metrics["downloaded"] = True
            out.append(metrics)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return out


def _measure_any(target, cookies=None, limit=10, want=1, log=print):
    """One target in, a list of measurements out. Files, folders and links."""
    if mizan_net.is_url(target):
        return _measure_url(target, cookies=cookies, limit=limit, want=want, log=log)
    if os.path.isdir(target):
        found = mizan_refs.videos_in(target)
        if not found:
            print("مفيش فيديوهات في الفولدر: %s" % target)
        return [mizan_metrics.measure(path) for path in found]
    if not os.path.isfile(target):
        print("مفيش ملف بالمسار ده: %s" % target)
        return []
    return [mizan_metrics.measure(target)]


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
    page = mizan_report.build(metrics, rows, len(refs), sorted(per), lines, note)
    out = args.out or (os.path.splitext(os.path.basename(args.video))[0] + "-mizan.html")
    mizan_report.write(out, page)
    print("التقرير: %s" % os.path.abspath(out))
    if args.open:
        if os.name == "nt":
            os.startfile(out)                                  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", out])                # noqa: S603,S607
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
                found = mizan_discover.search(query, config["per_query"], cookies=args.cookies)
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

    result = mizan_discover.run(config, cookies=args.cookies)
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


def cmd_doctor(args):
    ok = True
    print("mizan doctor")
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

            def fake_search(query, limit, cookies=None):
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

            def fake_fetch(url, workdir, cookies=None, max_height=1080):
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
        finally:
            mizan_discover.search = saved_search
            mizan_net.fetch = saved_fetch
            if saved_data is None:
                os.environ.pop("MIZAN_DATA", None)
            else:
                os.environ["MIZAN_DATA"] = saved_data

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
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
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
    p.add_argument("--cookies")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_discover)

    p = subs.add_parser("library")
    p.set_defaults(func=cmd_library)

    p = subs.add_parser("selftest")
    p.set_defaults(func=cmd_selftest)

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
