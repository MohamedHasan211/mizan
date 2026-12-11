"""mizan -- قياس الفيديو ومقارنته بفيديوهات مرجعية.

كل حاجة على الجهاز: ffmpeg بيفك الملف، والباقي حساب بكود عادي. مفيش موديل،
مفيش نت، ومفيش أي حاجة بتطلع من الجهاز.

    python mizan.py analyze  <video...>
    python mizan.py refs add <folder|file...> [--name اسم]
    python mizan.py refs list
    python mizan.py refs clear
    python mizan.py compare  <video>
    python mizan.py report   <video> [--out file.html] [--open]
    python mizan.py selftest
    python mizan.py doctor
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import mizan_metrics
import mizan_media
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


def cmd_analyze(args):
    targets = []
    for item in args.videos:
        if os.path.isdir(item):
            found = mizan_refs.videos_in(item)
            if not found:
                print("مفيش فيديوهات في الفولدر: %s" % item)
            targets.extend(found)
        else:
            targets.append(item)
    rows = []
    for path in targets:
        if not os.path.isfile(path):
            print("مفيش ملف بالمسار ده: %s" % path)
            continue
        metrics = mizan_metrics.measure(path, transcript=args.transcript, words=args.words)
        if args.csv:
            rows.append(metrics)
            continue
        if args.json:
            print(json.dumps(metrics, ensure_ascii=False, indent=1))
            continue
        print("=" * 60)
        print("%s  (%s × %s، %s، %s)" % (
            os.path.basename(path), metrics["width"], metrics["height"],
            metrics["orientation"], _num(metrics["duration_s"], 2, "ث")))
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
        writer.writerow(["file"] + keys)
        for metrics in rows:
            writer.writerow([metrics.get("file")] + [metrics.get(k) for k in keys])
    print("الجدول: %s  (%d فيديو)" % (os.path.abspath(path), len(rows)))
    return 0


def cmd_refs(args):
    if args.action == "add":
        if not args.targets:
            print("قولي فولدر أو ملفات المراجع: mizan refs add <folder>")
            return 2
        added, skipped = mizan_refs.add(args.targets, label=args.name)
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
        print("مفيش مراجع. حط فيديوهات في فولدر وشغّل: mizan refs add <folder> --name @اسم")
        return 0
    print("المراجع: %d فيديو من %d حساب" % (len(refs), len(per)))
    for name in sorted(per):
        print("\n[%s]  %d فيديو" % (name, per[name]))
        for ref in refs:
            if ref["name"] != name:
                continue
            m = ref["metrics"]
            print("  %s  %s ث  %sx%s  مقاطع/ث %s" % (
                ref["file"], _num(m.get("duration_s"), 1), m.get("width"), m.get("height"),
                _num(m.get("syllables_per_s"), 2)))
    return 0


def cmd_compare(args):
    metrics = mizan_metrics.measure(args.video, transcript=args.transcript, words=args.words)
    rows = mizan_refs.compare(metrics)
    refs, per = mizan_refs.summary()
    mode = mizan_refs.verdict_mode(len(refs))
    print("=" * 60)
    if mode == "none":
        print("%s — مفيش فيديوهات مرجعية لسه" % os.path.basename(args.video))
        print("=" * 60)
        print("\nالمقارنة محتاجة فيديوهات من الحسابات اللي بتقارن نفسك بيهم،")
        print("فولدر لكل حساب، جوّه فيديوهين أو تلاتة:")
        print('  mizan refs add "D:\\refs\\@account" --name @account')
        print("\nوتحت أرقامك لوحدها. مفيش عمود مراجع، ومفيش حكم أعلى/أقل،")
        print("لأن الحكم من غير مراجع بيبقى تخمين.")
    else:
        print("%s  مقابل %d فيديو مرجعي من %d حساب" % (
            os.path.basename(args.video), len(refs), len(per)))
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
    gaps = mizan_metrics.missing(metrics)
    if gaps:
        print("\nناقص:")
        for gap in gaps:
            print("  - %s" % gap)
    return 0


def cmd_report(args):
    metrics = mizan_metrics.measure(args.video, transcript=args.transcript, words=args.words)
    rows = mizan_refs.compare(metrics)
    refs, per = mizan_refs.summary()
    page = mizan_report.build(metrics, rows, len(refs), sorted(per))
    out = args.out or (os.path.splitext(os.path.basename(args.video))[0] + "-mizan.html")
    mizan_report.write(out, page)
    print("التقرير: %s" % os.path.abspath(out))
    if args.open:
        if os.name == "nt":
            os.startfile(out)                                  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", out])                # noqa: S603,S607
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
    print("  بيانات المراجع: %s" % mizan_refs.store_path())
    refs, per = mizan_refs.summary()
    print("  المراجع: %d فيديو من %d حساب" % (len(refs), len(per)))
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

    made["silent"] = os.path.join(folder, "silent.mp4")
    _ff(["-f", "lavfi", "-i", "color=c=black:%s:d=2" % size,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", made["silent"]])
    return made


def cmd_selftest(args):
    folder = tempfile.mkdtemp(prefix="mizan-selftest-")
    checks = []

    def check(name, condition, detail=""):
        checks.append((name, bool(condition), detail))

    try:
        made = _build_fixtures(folder)

        static = mizan_metrics.measure(made["static"])
        check("فيديو ثابت: مفيش قطعات", static["cuts"] == 0, "cuts=%s" % static["cuts"])
        check("فيديو ثابت: الحركة صفر", static["motion_mean"] < 0.2, "motion=%s" % static["motion_mean"])
        check("فيديو ثابت: فريمات ثابتة ١٠٠٪", static["static_pct"] > 99, "static=%s" % static["static_pct"])
        check("فيديو من غير صوت: مفيش أرقام كلام", "speech_s" not in static or not static.get("has_audio"),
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

        bare = mizan_report.build(static, mizan_refs.compare(static, {"refs": []}), 0, [])
        check("تقرير من غير مراجع: عمودين بس", "وسيط المراجع" not in bare and "فيديوك" in bare,
              "len=%d" % len(bare))
        page = mizan_report.build(static, rows, 2, ["t"])
        check("تقرير: HTML مكتمل", page.startswith("<!doctype html>") and "</html>" in page
              and "الصورة" in page, "len=%d" % len(page))
    except Exception as exc:                                  # noqa: BLE001
        check("تشغيل الفحوص", False, str(exc))

    passed = sum(1 for _n, ok, _d in checks if ok)
    for name, ok, detail in checks:
        print("%s %s%s" % ("✓" if ok else "✗", name, ("  — " + detail) if detail and not ok else ""))
    print("\n%d من %d" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


def main(argv):
    parser = argparse.ArgumentParser(prog="mizan", add_help=True)
    subs = parser.add_subparsers(dest="command")

    p = subs.add_parser("analyze")
    p.add_argument("videos", nargs="+")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.add_argument("--json", action="store_true")
    p.add_argument("--csv")
    p.set_defaults(func=cmd_analyze)

    p = subs.add_parser("refs")
    p.add_argument("action", choices=["add", "list", "clear"])
    p.add_argument("targets", nargs="*")
    p.add_argument("--name")
    p.set_defaults(func=cmd_refs)

    p = subs.add_parser("compare")
    p.add_argument("video")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.set_defaults(func=cmd_compare)

    p = subs.add_parser("report")
    p.add_argument("video")
    p.add_argument("--out")
    p.add_argument("--open", action="store_true")
    p.add_argument("--transcript")
    p.add_argument("--words", type=int)
    p.set_defaults(func=cmd_report)

    p = subs.add_parser("selftest")
    p.set_defaults(func=cmd_selftest)

    p = subs.add_parser("doctor")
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
