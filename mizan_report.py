"""mizan_report -- the numbers as one page he can open and read.

No script tags, no external files: one HTML file that works offline.
"""
import html
import os

import mizan_advice
import mizan_metrics

STATUS_COLOR = {"في المدى": "#1f7a4d", "أعلى": "#b45309", "أقل": "#1d4ed8", "n/a": "#6b7280"}

DEFINITIONS = [
    ("زمن الكلام والوقفات", "غلاف الطاقة على الصوت: الفريم يتحسب كلام لما يوصل ١٠٪ من مستوى "
     "أعلى ٢٪ من الفيديو، ويفضل كلام لحد ما ينزل تحت ٥٪ لمدة ١٥٠ مللي. أي فجوة ٠.٣ ثانية "
     "أو أكتر بين مقطعين بتتحسب وقفة."),
    ("مقاطع/ثانية", "تقدير مش عدّ كلمات: عدد قمم الغلاف الصوتي في وقت الكلام. نفس القاعدة "
     "بتتطبق على فيديوهاتك وعلى المراجع، فالمقارنة صحيحة حتى لو الرقم نفسه تقديري."),
    ("كلمات/دقيقة", "بيتحسب من نص حقيقي بس: ملف srt أو vtt أو txt جانب الفيديو، أو --transcript، "
     "أو --words بعدد الكلمات. من غير نص البرنامج مبيخمنش كلمات."),
    ("الحركة", "فرق الصورة عن اللي قبلها لكل فريم، على صورة رمادية مصغّرة. الحركة المتوسطة "
     "والعالية (٩٥٪) والفريمات الثابتة كلها من نفس السلسلة."),
    ("القطعات", "درجة تغيّر المشهد لكل فريم؛ أي فريم فوق ٠.٣ بيتحسب قطعة. متوسط طول المشهد = "
     "المدة ÷ (القطعات + ١)."),
    ("الصوت", "LUFS المدمج ومدى الصوت وأعلى قمة من قياس EBU R128. أهدأ ١٠٪ من الإشارة هو "
     "الحد العشري الأدنى لغلاف الطاقة، مش ميكروفون في غرفة هادية."),
]


def _fmt(value, digits):
    if value is None:
        return "—"
    if digits == 0:
        return "%d" % round(float(value))
    return ("%." + str(digits) + "f") % float(value)


def _range_bar(row):
    band = row.get("band")
    if not band or band["max"] <= band["min"]:
        return ""
    pad = (band["max"] - band["min"]) * 0.15 or 0.5
    lo = min(band["min"] - pad, float(row["mine"]))
    hi = max(band["max"] + pad, float(row["mine"]))
    span = hi - lo or 1.0

    def pct(v):
        return 100.0 * (float(v) - lo) / span

    left, right = pct(band["min"]), pct(band["max"])
    mark = pct(row["mine"])
    return (
        '<div class="track"><div class="band" style="left:%.1f%%;width:%.1f%%"></div>'
        '<div class="mark" style="left:%.1f%%"></div></div>' % (left, right - left, mark)
    )


def build(metrics, rows, ref_count, ref_names, advice_lines=None, advice_note=None,
          strengths=None, strengths_note=None, own_rows=None, recurring=None,
          history_count=0):
    title = "ميزان — %s" % metrics.get("file", "")
    parts = []
    add = parts.append
    add("<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\">")
    add("<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">")
    add("<title>%s</title>" % html.escape(title))
    add("""<style>
:root{--ink:#111827;--muted:#6b7280;--line:#e5e7eb;--bg:#f9fafb}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
 font:16px/1.7 "Segoe UI","Tahoma",system-ui,sans-serif}
.wrap{max-width:960px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:24px;margin:0 0 4px}
h1 .fname{direction:ltr;unicode-bidi:embed;display:inline-block}
h2{font-size:18px;margin:34px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.sub{color:var(--muted);font-size:14px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:16px 0}
table{width:100%;border-collapse:collapse;font-size:15px}
th,td{padding:9px 8px;text-align:right;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--muted);font-weight:600;font-size:13px}
td.num{font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;
 direction:ltr;unicode-bidi:isolate}
td.rng{color:var(--muted);font-size:13px;white-space:nowrap;font-variant-numeric:tabular-nums;
 direction:ltr;unicode-bidi:isolate}
.chip{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;color:#fff}
.track{position:relative;height:8px;background:#f3f4f6;border-radius:999px;min-width:120px}
.band{position:absolute;top:0;bottom:0;background:#d1fae5;border-radius:999px}
.mark{position:absolute;top:-3px;width:3px;height:14px;background:#111827;border-radius:2px}
.note{color:var(--muted);font-size:14px}
ul{margin:6px 0;padding-inline-start:20px}
li{margin:4px 0}
.kv{display:flex;gap:18px;flex-wrap:wrap;font-size:14px;color:var(--muted)}
.kv b{color:var(--ink);direction:ltr;unicode-bidi:isolate}
.strip{display:flex;align-items:flex-end;gap:2px;height:72px;margin:8px 0 4px}
.strip .mb{flex:1 1 auto;min-width:2px;display:block;border-radius:2px 2px 0 0}
.cells{display:flex;gap:1px;margin:8px 0 4px}
.cells span{flex:1 1 auto;height:18px;border-radius:2px;min-width:2px}
</style></head><body><div class="wrap">""")
    add('<h1><span class="fname">%s</span></h1>' % html.escape(metrics.get("file", "")))
    add('<div class="kv"><span>المدة <b>%s ث</b></span><span>الأبعاد <b>%d×%d</b></span>'
        '<span>%s</span><span><b>%s fps</b></span><span>المراجع <b>%d</b></span></div>'
        % (_fmt(metrics.get("duration_s"), 2), metrics.get("width", 0), metrics.get("height", 0),
           html.escape(metrics.get("orientation", "")), _fmt(metrics.get("fps"), 2), ref_count))
    if not ref_count:
        add('<div class="card note">مفيش مراجع لسه. الأرقام دي أرقام الفيديو لوحده. '
            'لما تحط فيديوهات حساب أو اتنين في فولدر وتضيفهم بأمر '
            '<b>mizan refs add</b>، الجدول هيبقى مقارنة كاملة.</div>')
    elif ref_count == 1:
        add('<div class="card note">مرجع واحد بس. تحت كل قياس رقم الفيديو المرجعي، '
            'وده رقم مش مدى، فمفيش حكم أعلى/أقل. ضيف فيديو تاني على الأقل.</div>')
    elif ref_count == 2:
        add('<div class="card note">مرجعين بس. المدى تحت هو الفرق بين الفيديوين دول، '
            'مش مدى الحساب. تلاتة أو أكتر هو اللي يخلي المدى معناه حاجة.</div>')

    if ref_count and ref_names:
        add('<div class="card note">المراجع دي فيديوهات بتعمل مشاهدات في نفس المجال، '
            'مش حكم إنها أحسن حاجة. مصدر كل واحد (بحث إيه ويوم كام) في <b>mizan library</b>.</div>')

    in_band = [row for row in rows if row.get("status") == "في المدى"]
    outside = [row for row in rows if row.get("status") in ("أعلى", "أقل")]
    if ref_count >= 2:
        add('<div class="card"><b>%d رقم جوه مدى المراجع، و%d بره المدى.</b> '
            '<span class="note">الجوه مش معناه إنه أحسن، معناه إنه قريب من اللي '
            'المراجع بتعمله. اللي بره مش معناه إنه غلط، معناه إنه مختلف عنهم في الرقم ده.</span></div>'
            % (len(in_band), len(outside)))

    for group in mizan_metrics.GROUPS:
        group_rows = [r for r in rows if r["group"] == group]
        if not group_rows:
            continue
        add("<h2>%s</h2>" % html.escape(group))
        if ref_count >= 2:
            add('<div class="card"><table><thead><tr><th>القياس</th><th>فيديوك</th>'
                '<th>وسيط المراجع</th><th>مدى المراجع</th><th>المكان</th></tr></thead><tbody>')
        elif ref_count == 1:
            add('<div class="card"><table><thead><tr><th>القياس</th><th>فيديوك</th>'
                '<th>المرجع</th></tr></thead><tbody>')
        else:
            add('<div class="card"><table><thead><tr><th>القياس</th><th>فيديوك</th>'
                '</tr></thead><tbody>')
        for row in group_rows:
            label = ("<td>%s <span class=\"note\">(%s)</span></td>"
                     % (html.escape(row["label"]), html.escape(row["unit"])))
            mine = '<td class="num">%s</td>' % _fmt(row["mine"], row["digits"])
            band = row.get("band")
            if not ref_count:
                add("<tr>%s%s</tr>" % (label, mine))
                continue
            if ref_count == 1:
                single = _fmt(band["median"], row["digits"]) if band else "—"
                add('<tr>%s%s<td class="num">%s</td></tr>' % (label, mine, single))
                continue
            median = _fmt(band["median"], row["digits"]) if band else "—"
            rng = ("%s – %s" % (_fmt(band["min"], row["digits"]), _fmt(band["max"], row["digits"]))
                   if band else "—")
            status = row["status"]
            chip = ('<span class="chip" style="background:%s">%s</span>'
                    % (STATUS_COLOR.get(status, "#6b7280"), html.escape(status)))
            add("<tr>%s%s<td class=\"num\">%s</td><td class=\"rng\">%s</td>"
                "<td>%s%s</td></tr>" % (label, mine, median, rng, chip, _range_bar(row)))
        add("</tbody></table></div>")

    add("<h2>اللي يتغير</h2><div class=\"card\">")
    add('<p class="note">%s</p>' % html.escape(mizan_advice.header()))
    if advice_lines:
        add("<ul>")
        for line in advice_lines:
            extra = ""
            if recurring and line["key"] in recurring:
                seen, total = recurring[line["key"]]
                extra = (' <span class="note">· الفرق ده ظهر في %d من آخر %d فيديو ليك</span>'
                         % (seen, total))
            add("<li>%s%s</li>" % (html.escape(mizan_advice.render(line)), extra))
        add("</ul>")
    elif advice_note:
        add('<p>%s</p>' % html.escape(advice_note))
    add("</div>")

    trace = metrics.get("trace") or {}
    if trace:
        add('<h2>فين بالظبط</h2><div class="card">')
        add('<p class="note">كل رقم فوق له مكان في الفيديو. ده المكان: كل وقفة ببدايتها ونهايتها، '
            'كل قطعة في أي ثانية، والحركة ثانية بثانية.</p>')
        spans = trace.get("speech_spans") or []
        duration = float(metrics.get("duration_s") or 0)
        if spans and duration:
            step = 0.5 if duration <= 120 else max(1.0, duration / 120.0)
            cells = []
            count = int(duration / step) + 1
            for i in range(count):
                t0 = i * step
                t1 = min(duration, t0 + step)
                talking = any(a < t1 and b > t0 for a, b in spans)
                cells.append('<span style="background:%s" title="%s–%s ث · %s"></span>'
                             % ("#1f7a4d" if talking else "#e5e7eb",
                                _fmt(t0, 1), _fmt(t1, 1), "كلام" if talking else "سكوت"))
            add('<div class="note">الكلام والسكوت: الأخضر كلام، الرمادي سكوت (كل مربع %s ث)</div>' % _fmt(step, 1))
            add('<div class="cells">%s</div>' % "".join(cells))
        series = trace.get("motion_per_s") or []
        if series:
            top = max(b["mean"] for b in series) or 1.0
            bars = []
            for b in series:
                height = max(3, int(round(100.0 * b["mean"] / top)))
                color = "#cbd5e1" if b["static_pct"] >= 50 else "#1f7a4d"
                bars.append('<span class="mb" style="height:%d%%;background:%s" '
                            'title="%s ث · حركة %s · فريمات ثابتة %s%%"></span>'
                            % (height, color, _fmt(b["t"], 1), _fmt(b["mean"], 2),
                               _fmt(b["static_pct"], 0)))
            add('<div class="note" style="margin-top:14px">الحركة كل ثانية '
                '(كل عمود = ثانية، الأعلى = حركة أكتر)</div>')
            add('<div class="strip">%s</div>' % "".join(bars))
        pauses = trace.get("pauses") or []
        if pauses:
            add('<table style="margin-top:14px"><thead><tr><th>الوقفة</th><th>من (ث)</th>'
                '<th>لـ (ث)</th><th>المدة (ث)</th></tr></thead><tbody>')
            for index, item in enumerate(pauses, 1):
                add('<tr><td>%d</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td></tr>'
                    % (index, _fmt(item["start"], 2), _fmt(item["end"], 2),
                       _fmt(item["dur"], 2)))
            add("</tbody></table>")
        else:
            add('<p>مفيش وقفة ٠.٣ ث أو أكتر.</p>')
        shots = trace.get("scenes") or []
        if len(shots) > 1:
            add('<p style="margin-top:14px"><b>المشاهد</b> <span class="note">'
                '(كل مشهد بين قطعتين)</span></p>')
            add('<table><thead><tr><th>#</th><th>من (ث)</th><th>لـ (ث)</th><th>المدة (ث)</th>'
                '<th>الحركة</th><th>فريمات ثابتة</th><th>كلام</th><th>كلمات</th>'
                '</tr></thead><tbody>')
            for shot in shots:
                add('<tr><td>%d</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td><td class="num">%s%%</td>'
                    '<td class="num">%s%%</td><td class="num">%s</td></tr>'
                    % (shot["index"], _fmt(shot["start"], 2), _fmt(shot["end"], 2),
                       _fmt(shot["duration_s"], 2), _fmt(shot["motion_mean"], 2),
                       _fmt(shot["static_pct"], 1), _fmt(shot["speech_pct"], 1),
                       shot.get("words") or 0))
            add("</tbody></table>")
        segments = metrics.get("transcript_segments") or []
        if segments:
            add('<p style="margin-top:14px"><b>الكلام المتفرّغ</b> <span class="note">'
                '(من %s، محلي)</span></p>' % html.escape(metrics.get("asr_engine") or "نص"))
            add('<table><thead><tr><th>من (ث)</th><th>لـ (ث)</th><th>الكلام</th></tr></thead><tbody>')
            for item in segments:
                add('<tr><td class="num">%s</td><td class="num">%s</td><td>%s</td></tr>'
                    % (_fmt(item[0], 2), _fmt(item[1], 2), html.escape(str(item[2]))))
            add("</tbody></table>")
        cuts = trace.get("cuts_at") or []
        if cuts:
            add('<p>القطعات في: <b class="note" style="direction:ltr;unicode-bidi:embed">%s</b> ثانية</p>'
                % " · ".join(_fmt(c, 2) for c in cuts))
        else:
            add('<p>مفيش قطعة في الفيديو كله.</p>')
        add("</div>")

    if strengths is not None:
        add('<h2>المميزات</h2><div class="card">')
        add('<p class="note">أرقامك اللي وقعت جوه مدى المراجع. ده مش حكم إنها أحسن، '
            'ده إنك مش بعيد عنهم في الرقم ده.</p>')
        if strengths:
            add("<ul>")
            for item in strengths:
                add("<li>%s</li>" % html.escape(mizan_advice.render_strength(item)))
            add("</ul>")
        elif strengths_note:
            add('<p>%s</p>' % html.escape(strengths_note))
        add("</div>")

    if own_rows:
        add('<h2>مقارنة بنفسك</h2><div class="card">')
        add('<p class="note">رقمك النهاردة جانب متوسطك انت في %d فيديو اتقاسوا قبل كده. '
            'الفرق هنا عليك انت، مش على المراجع.</p>' % history_count)
        add('<table><thead><tr><th>القياس</th><th>النهاردة</th><th>متوسطك انت</th>'
            '<th>الفرق</th></tr></thead><tbody>')
        for row in own_rows:
            delta = row["delta"]
            sign = "+" if delta > 0 else ("−" if delta < 0 else "")
            add('<tr><td>%s <span class="note">(%s)</span></td><td class="num">%s</td>'
                '<td class="num">%s</td><td class="rng">%s%s</td></tr>'
                % (html.escape(row["label"]), html.escape(row["unit"]),
                   _fmt(row["mine"], row["digits"]), _fmt(row["median"], row["digits"]),
                   sign, _fmt(abs(delta), row["digits"])))
        add("</tbody></table></div>")

    gaps = mizan_metrics.missing(metrics)
    add("<h2>اللي لسه ناقص</h2><div class=\"card\">")
    if gaps:
        add("<ul>" + "".join("<li>%s</li>" % html.escape(g) for g in gaps) + "</ul>")
    else:
        add('<p class="note">مفيش حاجة ناقصة في الفيديو ده: كل الأرقام اتحسبت.</p>')
    add("</div>")

    add("<h2>الأرقام دي معناها إيه</h2><div class=\"card\">")
    for name, text in DEFINITIONS:
        add("<p><b>%s</b><br><span class=\"note\">%s</span></p>" % (html.escape(name), html.escape(text)))
    add("</div>")
    add('<p class="note">ميزان — كل الحساب على الجهاز، من غير نت ومن غير أي رفع.</p>')
    add("</div></body></html>")
    return "\n".join(parts)


def write(path, content):
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path
