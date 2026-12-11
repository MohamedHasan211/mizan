"""mizan_advice -- what to change, worked out from the numbers only.

Every line here is produced by one rule: a number of his is outside the range of
his own reference videos, and the line says by how much and in which direction.
Nothing is called good or bad, and nothing is compared with a target the program
made up. If the reference set cannot support a comparison, it says that instead.
"""
import mizan_metrics
import mizan_refs

# key: (what to change when his number is above the range,
#       what to change when it is below the range)
CHANGES = {
    "duration_s": ("اختصر الفيديو أو قسّمه", "طوّل الفيديو"),
    "lufs_i": ("نزّل مستوى الصوت", "ارفع مستوى الصوت"),
    "true_peak_dbtp": ("نزّل أعلى قمة (ليميتر أو كومبريسور)", None),
    "lra": ("قلّل الفرق بين الهادي والعالي", None),
    "dead_air_pct": ("قلّل السكوت", "سيب مساحة أكبر بين الجمل"),
    "pauses_per_min": ("قلّل عدد الوقفات", "زوّد وقفة بين الأفكار"),
    "max_pause_s": ("قصّر أطول وقفة", None),
    "mean_segment_s": ("اقسم الكلام لفقرات أقصر", "خلّي الجملة تكمل أطول"),
    "syllables_per_s": ("اتكلم أهدى", "اتكلم أسرع"),
    "wpm_speech": ("قلّل السرعة", "زوّد السرعة"),
    "motion_mean": ("قلّل حركة الكادر", "حرّك الكادر أكتر"),
    "static_pct": ("قلّل الفريمات الثابتة", None),
    "cuts_per_min": ("قلّل القطعات وخلّي المشهد يطول", "قطّع أكتر"),
}

MIN_OUTSIDE = 0.15     # how far outside the range, as a share of the range width
MIN_SHARE = 0.02       # and at least 2% of the number itself, or it is measurement noise


def _pair(metrics):
    """Pace is words per minute when a transcript exists, syllables otherwise."""
    if metrics.get("wpm_speech") is not None:
        return "wpm_speech"
    return "syllables_per_s"


def build(metrics, rows, mode, limit=5):
    """Return (lines, note). Lines are dicts with the number that produced them."""
    if mode == "none":
        return [], ("مفيش مراجع، فمفيش توصية. التوصية محتاجة فيديوهات مرجعية: "
                    "تلاتة على الأقل في فولدر واحد لكل حساب.")
    if mode == "single":
        return [], ("مرجع واحد بس: ده رقم مش مدى، فمفيش توصية مبنية عليه. "
                    "محتاج تلات فيديوهات مرجعية على الأقل.")
    if mode == "thin":
        return [], ("مرجعين بس: المدى بينهم مش مدى حساب، والتوصية عليه هتبقى تخمين. "
                    "محتاج فيديو تالت على الأقل.")

    by_key = {row["key"]: row for row in rows}
    pace_key = _pair(metrics)
    candidates = []
    for key, (above, below) in CHANGES.items():
        if key in ("syllables_per_s", "wpm_speech") and key != pace_key:
            continue
        row = by_key.get(key)
        if not row or row.get("band") is None:
            continue
        band = row["band"]
        if band["max"] == 0 and band["min"] == 0:
            continue          # the reference set says nothing about this number
        mine = float(row["mine"])
        width = band["max"] - band["min"]
        scale = max(width, abs(band["median"]) * 0.05, 1e-9)
        if mine > band["max"]:
            gap, direction, change = mine - band["max"], "أعلى", above
        elif mine < band["min"]:
            gap, direction, change = band["min"] - mine, "أقل", below
        else:
            continue
        if change is None:
            continue
        if gap / scale < MIN_OUTSIDE:
            continue
        if abs(band["median"]) and gap < MIN_SHARE * abs(band["median"]):
            continue
        candidates.append({
            "key": key,
            "label": row["label"],
            "unit": row["unit"],
            "digits": row["digits"],
            "mine": row["mine"],
            "min": band["min"],
            "max": band["max"],
            "median": band["median"],
            "gap": gap,
            "direction": direction,
            "change": change,
            "score": gap / scale,
        })
    candidates.sort(key=lambda item: item["score"], reverse=True)
    lines = candidates[:limit]
    if not lines:
        return [], ("كل الأرقام اللي بتتقارن جوه مدى المراجع: مفيش رقم واحد بره المدى "
                    "يستاهل تغيير محدد.")
    return lines, None


def _num(value, digits):
    if digits == 0:
        return "%d" % round(float(value))
    return ("%." + str(digits) + "f") % float(value)


def _with_unit(value, unit, digits):
    text = _num(value, digits)
    return ("%s%s" % (text, unit)) if unit == "%" else ("%s %s" % (text, unit))


def render(line):
    """One advice line as text, with the numbers that produced it."""
    d = line["digits"]
    return ("%s: عندك %s · المراجع %s لـ %s (وسيط %s) · %s بـ %s · اللي يتغير: %s" % (
        line["label"], _with_unit(line["mine"], line["unit"], d),
        _num(line["min"], d), _num(line["max"], d), _num(line["median"], d),
        line["direction"], _num(line["gap"], d), line["change"]))


def header():
    return ("التوصية دي محسوبة من فروقك عن مدى فيديوهات المرجع بتاعتك، "
            "من أكبر فرق لأصغر فرق. مش حكم على الفيديو، ومفيش فيها رقم مستهدف من عندنا. "
            "والفرق لازم يبقى ٢٪ من الرقم نفسه على الأقل، لأن أقل من كده ضجة قياس مش فرق.")

def strengths(rows, mode, limit=6):
    """Numbers of his that sit inside the reference range. Facts, not praise.

    Nothing here says a number is good. It says his number is inside the range
    his own reference videos produce, which is a statement about distance, not
    about quality. With fewer than three references there is no range to be
    inside of, and the function says so instead of inventing one.
    """
    if mode != "full":
        return [], ("مقارنة الأرقام بمدى المراجع محتاجة تلات مراجع على الأقل. "
                    "اللي تحت أرقامك انت، ومفيش حكم عليها من غير مراجع.")
    items = []
    for row in rows:
        band = row.get("band")
        if not band or band["max"] <= band["min"]:
            continue
        mine = float(row["mine"])
        if mine < band["min"] or mine > band["max"]:
            continue
        width = band["max"] - band["min"]
        items.append({
            "key": row["key"],
            "label": row["label"],
            "unit": row["unit"],
            "digits": row["digits"],
            "mine": row["mine"],
            "min": band["min"],
            "max": band["max"],
            "median": band["median"],
            "centrality": abs(mine - band["median"]) / width,
        })
    items.sort(key=lambda item: item["centrality"])
    return items[:limit], None


def render_strength(item):
    """One strength line as text: his number, the range, and that it sits inside."""
    d = item["digits"]
    return ("%s: عندك %s · المراجع من %s لـ %s · رقمك جوه المدى" % (
        item["label"], _with_unit(item["mine"], item["unit"], d),
        _num(item["min"], d), _num(item["max"], d)))


def recurring(lines, counts, total):
    """Which of today's gaps also showed up in his recent videos."""
    out = {}
    if not total:
        return out
    for line in lines:
        seen = counts.get((line["key"], line["direction"]), 0)
        if seen:
            out[line["key"]] = (seen, total)
    return out
