"""mizan_handoff -- الأرقام كملف واحد يتسلّم للي بيعمل المونتاج.

ملف ماركداون واحد يتقرا من غير ما حد يشرحه، وجانبه ملف JSON بنفس الأرقام
لأي برنامج يقراه بعدين. كل رقم فيه مقاس، وكل حاجة مش مقاسة مكتوب جنبها
«مش مقاس» والسبب. مفيش رقم بيتكتب وهو مش موجود.
"""
import datetime
import json
import os

import mizan_metrics

# القياس ده بيقيس إيه، بكلام واحد لكل محور
READINGS = {
    "duration_s": "طول الفيديو من أول فريم لآخر فريم.",
    "width": "عرض الفيديو بالبكسل.",
    "height": "طول الفيديو بالبكسل.",
    "fps": "كام فريم في الثانية الواحدة.",
    "bitrate_kbps": "معدل البيانات اللي الفيديو متسجل بيه.",
    "lufs_i": "جهارة الصوت ككل (EBU R128).",
    "lra": "المسافة بين أهدأ وأعلى حتة في الصوت.",
    "true_peak_dbtp": "أعلى قمة لحظية في الصوت.",
    "noise_floor_dbfs": "مستوى أهدأ ١٠٪ من الإشارة.",
    "speech_s": "قد إيه من الفيديو فيه كلام.",
    "speech_pct": "نسبة وقت الكلام من طول الفيديو.",
    "dead_air_s": "قد إيه من الفيديو مفيش فيه كلام.",
    "dead_air_pct": "نسبة الوقت اللي مفيش فيه كلام.",
    "onset_s": "الوقت اللي بيعدي قبل أول كلمة.",
    "tail_silence_s": "السكوت في آخر الفيديو.",
    "segments": "عدد مقاطع الكلام المتصلة.",
    "mean_segment_s": "متوسط طول مقطع الكلام.",
    "max_segment_s": "أطول مقطع كلام متصل.",
    "pause_count": "عدد الوقفات اللي ٠.٣ ثانية أو أكتر.",
    "pauses_per_min": "عدد الوقفات في الدقيقة.",
    "mean_pause_s": "متوسط طول الوقفة.",
    "median_pause_s": "الوقفة اللي نص الوقفات أقصر منها.",
    "max_pause_s": "أطول وقفة واحدة.",
    "syllables": "عدد قمم الغلاف الصوتي — تقدير من الصوت، مش عدّ كلمات.",
    "syllables_per_s": "سرعة الكلام مقدّرة من الصوت، من غير نص.",
    "words_per_s": "كلمات في الثانية من نص حقيقي.",
    "words": "عدد الكلمات في النص.",
    "wpm_speech": "كلمات في الدقيقة على وقت الكلام بس.",
    "wpm_total": "كلمات في الدقيقة على طول الفيديو كله.",
    "motion_mean": "متوسط حركة الصورة بين كل فريم واللي قبله.",
    "motion_p95": "الحركة في أعلى ٥٪ من الفريمات.",
    "active_pct": "نسبة الفريمات اللي فيها حركة واضحة.",
    "static_pct": "نسبة الفريمات اللي مفيش فيها تغيير.",
    "static_longest_s": "أطول فترة الصورة فيها ثابتة.",
    "cuts": "عدد القطعات (تغيير مشهد).",
    "cuts_per_min": "عدد القطعات في الدقيقة.",
    "mean_shot_s": "متوسط طول المشهد = المدة ÷ (القطعات + ١).",
}

WORD_KEYS = ("words", "words_per_s", "wpm_speech", "wpm_total")
SOUND_KEYS = ("speech_s", "speech_pct", "dead_air_s", "dead_air_pct", "onset_s",
              "tail_silence_s", "segments", "mean_segment_s", "max_segment_s",
              "pause_count", "pauses_per_min", "mean_pause_s", "median_pause_s",
              "max_pause_s", "syllables", "syllables_per_s")


def _num(value, digits):
    if digits == 0:
        return "%d" % round(float(value))
    return ("%." + str(digits) + "f") % float(value)


def _with_unit(value, unit, digits):
    text = _num(value, digits)
    if unit == "%":
        return text + "%"
    return ("%s %s" % (text, unit)) if unit else text


def reason_missing(key, metrics):
    """ليه المحور ده مش مقاس على الفيديو ده — بكلام صريح."""
    if key in WORD_KEYS:
        if metrics.get("asr_note"):
            return "مفيش نص ولا whisper شغال، فمفيش عدّ كلمات."
        return "مفيش نص (srt/vtt/txt) جانب الفيديو، ولا --transcript، ولا --words."
    if key in SOUND_KEYS and not metrics.get("has_audio"):
        return "الملف من غير صوت، فمفيش كلام ولا وقفات تتقاس."
    return "الملف مطلعش الرقم ده."


def command_line(argv):
    """الأمر اللي اتشغّل بالحرف، عشان اللي يقرا الملف يعرف الأرقام جت إزاي."""
    parts = ["mizan"]
    for item in argv:
        if item.startswith("-"):
            parts.append(item)
        elif any(ch.isspace() for ch in item):
            parts.append('"%s"' % item)
        else:
            parts.append(item)
    return " ".join(parts)


def _axes(metrics, rows):
    """كل محور في الكاتالوج بالترتيب اللي الكارت بيعرضه: مقاس أو مش مقاس."""
    by_key = {row["key"]: row for row in rows}
    out = []
    for key, label, unit, group, digits in mizan_metrics.CATALOGUE:
        row = by_key.get(key)
        if row is None:
            out.append({"key": key, "label": label, "unit": unit, "group": group,
                        "digits": digits, "measured": False, "value": None,
                        "reading": "", "reason": reason_missing(key, metrics)})
            continue
        out.append({"key": key, "label": label, "unit": unit, "group": group,
                    "digits": digits, "measured": True, "value": row["mine"],
                    "reading": READINGS.get(key, ""), "reason": "",
                    "status": row.get("status"),
                    "band": row.get("band")})
    return out


def build(metrics, rows, refs, per, advice_lines, advice_note, command, version):
    """(نص الماركداون، الحمولة اللي بتتحول JSON)."""
    axes = _axes(metrics, rows)
    measured = [axis for axis in axes if axis["measured"]]
    gaps = [axis for axis in axes if not axis["measured"]]
    stem = metrics.get("file") or os.path.basename(str(metrics.get("path") or "")) or "فيديو"
    duration = metrics.get("duration_s")
    duration_text = ("%s ث" % _num(duration, 2)) if duration is not None else "مش مقاس"

    lines = []
    add = lines.append
    add("# ميزان: %s" % stem)
    add("")
    add("| | |")
    add("|---|---|")
    add("| الملف | `%s` |" % stem)
    add("| المدة | %s |" % duration_text)
    add("| ميزان | %s |" % version)
    add("| الأمر | `%s` |" % command)
    add("")
    add("الأرقام دي مقاسة من الفيديو نفسه: %d رقم مقاس من %d. اللي مش مقاس "
        "مكتوب جنبه **مش مقاس** والسبب، ومفيش رقم بيظهر مكان رقم مش موجود."
        % (len(measured), len(axes)))
    add("")

    add("## الأرقام")
    add("")
    for group in mizan_metrics.GROUPS:
        group_axes = [axis for axis in axes if axis["group"] == group]
        if not group_axes:
            continue
        add("**%s**" % group)
        add("")
        for axis in group_axes:
            if axis["measured"]:
                value = _with_unit(axis["value"], axis["unit"], axis["digits"])
                reading = axis["reading"] or ""
                add("- **%s:** %s · %s" % (axis["label"], value, reading))
            else:
                add("- **%s:** مش مقاس · %s" % (axis["label"], axis["reason"]))
        add("")

    add("## اللي محتاج تعديل")
    add("")
    if advice_lines:
        add("مرتّبة من أكبر فرق لأصغر فرق، وكلها مقاسة ومقارنة بمدى مراجعك:")
        add("")
        for index, line in enumerate(advice_lines, 1):
            add("%d. %s" % (index, _advice_text(line)))
    elif advice_note:
        add(advice_note)
    else:
        add("مفيش حاجة برّه المدى.")
    add("")

    add("## مقارنة بالمراجع")
    add("")
    if not refs:
        add("مفيش فيديوهات مرجعية مسجلة لسه، فمفيش مقارنة. "
            "لما تسجل مراجع (ميزان discover أو ميزان refs add) المقارنة هتظهر هنا.")
        add("")
    else:
        accounts = "، ".join("%s (%d)" % (name, count) for name, count in sorted(per.items()))
        add("عدد المراجع: %d من %d حساب: %s" % (len(refs), len(per), accounts))
        add("")
        add("المراجع دي فيديوهات بتعمل مشاهدات في نفس المجال، مش حكم إنها أحسن حاجة.")
        add("")
        add("| القياس | عندك | وسيط المراجع | مدى المراجع | المكان |")
        add("|---|---|---|---|---|")
        for axis in measured:
            band = axis.get("band")
            if not band:
                add("| %s | %s | مش مقاس | مش مقاس | مفيش مراجع كفاية |"
                    % (axis["label"],
                       _with_unit(axis["value"], axis["unit"], axis["digits"])))
                continue
            add("| %s | %s | %s | %s – %s | %s |" % (
                axis["label"],
                _with_unit(axis["value"], axis["unit"], axis["digits"]),
                _num(band["median"], axis["digits"]),
                _num(band["min"], axis["digits"]), _num(band["max"], axis["digits"]),
                axis.get("status") or "—"))
        add("")

    add("---")
    add("")
    add("القياس من ميزان %s. الرقم مش حكم: القرار في المونتاج قرارك إنت." % version)
    add("")

    payload = {
        "tool": "mizan",
        "version": version,
        "file": stem,
        "command": command,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "duration_s": duration,
        "measured_count": len(measured),
        "not_measured_count": len(gaps),
        "axes": [
            {"key": axis["key"], "label": axis["label"], "unit": axis["unit"],
             "group": axis["group"], "digits": axis["digits"],
             "measured": axis["measured"], "value": axis["value"],
             "reading": axis["reading"], "reason": axis["reason"],
             "status": axis.get("status"), "band": axis.get("band")}
            for axis in axes
        ],
        "needs_change": [
            {"key": line["key"], "label": line["label"], "unit": line["unit"],
             "digits": line["digits"], "mine": line["mine"], "min": line["min"],
             "max": line["max"], "median": line["median"],
             "direction": line["direction"], "gap": round(line["gap"], 4),
             "change": line["change"]}
            for line in (advice_lines or [])
        ],
        "needs_change_note": advice_note or "",
        "references": {"count": len(refs),
                       "accounts": dict(sorted(per.items()))},
    }
    return "\n".join(lines), payload


def _advice_text(line):
    digits = line["digits"]
    return ("%s: عندك %s · المراجع %s لـ %s (وسيط %s) · %s بـ %s · اللي يتغير: %s"
            % (line["label"], _with_unit(line["mine"], line["unit"], digits),
               _num(line["min"], digits), _num(line["max"], digits),
               _num(line["median"], digits), line["direction"],
               _num(line["gap"], digits), line["change"]))


def paths_for(video_path, out=None):
    """(مسار الماركداون، مسار الـJSON) جانب الفيديو، أو زي ما اتحدد."""
    if out:
        md = out
    else:
        folder = os.path.dirname(os.path.abspath(video_path)) if os.path.isfile(video_path) else os.getcwd()
        stem = os.path.splitext(os.path.basename(video_path))[0]
        md = os.path.join(folder, "%s-mizan.md" % stem)
    return md, os.path.splitext(md)[0] + ".json"


def write(md_path, json_path, text, payload):
    folder = os.path.dirname(os.path.abspath(md_path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(md_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    with open(json_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return md_path, json_path
