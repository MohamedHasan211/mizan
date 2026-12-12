"""mizan_net -- reading a video straight from a link.

The download is done by yt-dlp, which knows how YouTube, TikTok, Instagram and
a few hundred other sites hand out a video. The file lands in a temp folder,
gets measured, and is deleted: the tool keeps numbers, never someone else's
video.
"""
import json
import os
import re
import shutil
import subprocess
import sys

URL_RE = re.compile(r"^https?://", re.I)

SITES = (
    ("youtube.com", "YouTube"), ("youtu.be", "YouTube"),
    ("tiktok.com", "TikTok"),
    ("instagram.com", "Instagram"),
    ("facebook.com", "Facebook"), ("fb.watch", "Facebook"),
    ("twitter.com", "X"), ("x.com", "X"),
    ("vimeo.com", "Vimeo"),
)


class NetError(Exception):
    """A download problem, already explained in Arabic."""


def is_url(text):
    return bool(URL_RE.match((text or "").strip()))


def handle_from(url):
    """@someone out of a profile link, for naming a reference set."""
    match = re.search(r"/(@[A-Za-z0-9_.\-]+)", url or "")
    return match.group(1) if match else None


def site_of(url):
    low = (url or "").lower()
    for needle, name in SITES:
        if needle in low:
            return name
    return "رابط"


def find_ytdlp():
    """Return the command prefix that runs yt-dlp, or None."""
    env = os.environ.get("MIZAN_YTDLP")
    here = os.path.dirname(os.path.abspath(__file__))
    names = ["yt-dlp.exe", "yt-dlp"] if os.name == "nt" else ["yt-dlp", "yt-dlp.exe"]
    candidates = []
    if env:
        candidates.append([env])
    for name in names:
        candidates.append([os.path.join(here, name)])
        candidates.append([os.path.join(here, "bin", name)])
    found = shutil.which("yt-dlp")
    if found:
        candidates.append([found])
    candidates.append([sys.executable, "-m", "yt_dlp"])
    for cmd in candidates:
        try:
            proc = subprocess.run(cmd + ["--version"], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0:
            return cmd
    return None


def version():
    cmd = find_ytdlp()
    if not cmd:
        return None
    proc = subprocess.run(cmd + ["--version"], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    return proc.stdout.decode("utf-8", "replace").strip() or None


def _explain(stderr, url, manual=True):
    """ليه التحميل فشل. في التشغيل التلقائي مفيش كوكيز، فالرسالة بتقول الحل اليدوي."""
    text = (stderr or "").lower()
    site = site_of(url)
    if "sign in to confirm" in text or "not a bot" in text:
        if manual:
            return ("%s طلب تأكيد إنك مش بوت. الحل: جرّب بـ --cookies chrome "
                    "(ياخد الكوكيز من كروم على جهازك)." % site)
        return ("%s طلب تأكيد إنك مش بوت. التشغيل التلقائي مش بياخد كوكيز عشان "
                "مايشغّلش الجلسة بتاعتك في الخلفية. ضيف المرجع بإيدك: "
                "mizan refs add \"%s\" --cookies chrome" % (site, url))
    if "login required" in text or "log in" in text or "sign in" in text:
        if manual:
            return "%s محتاج تسجيل دخول للفيديو ده. جرّب --cookies chrome." % site
        return ("%s محتاج تسجيل دخول للفيديو ده. التشغيل التلقائي مش بياخد كوكيز. "
                "ضيفه بإيدك: mizan refs add \"%s\" --cookies chrome" % (site, url))
    if "private" in text:
        return "الفيديو خاص مش عام."
    if "unavailable" in text or "not available" in text or "removed" in text:
        return "الفيديو مش متاح (متمسوح أو محجوب في المكان ده)."
    if "unsupported url" in text:
        return "الرابط ده مش فيديو بيعرفه yt-dlp."
    if "http error 429" in text or "too many requests" in text:
        return "%s رفض الطلبات الكتير. استنى شوية وجرّب تاني." % site
    if "unexpected response" in text:
        return ("%s رد بصفحة مش متوقعة. ده بيحصل لما الموقع يحجب الطلب أو يغيّر صفحته."
                % site)
    if "timed out" in text or "timeout" in text:
        return "التحميل خد وقت أطول من المسموح."
    first = [line for line in (stderr or "").splitlines() if line.strip().lower().startswith("error")]
    detail = first[0][:200] if first else "سبب مش معروف"
    return "التحميل فشل: %s" % detail


def _common(cookies=None):
    args = ["--no-warnings", "--no-playlist", "--no-progress"]
    if cookies:
        args += ["--cookies-from-browser", cookies]
    return args


def expand(url, limit=10, cookies=None):
    """One URL in, a list of videos out. Playlists and channels are cut to `limit`."""
    cmd = find_ytdlp()
    if not cmd:
        raise NetError("yt-dlp مش موجود. شغّل install.ps1 تاني، أو نزّل الفيديو وقيّسه كملف.")
    args = cmd + ["-J", "--flat-playlist", "--playlist-end", str(limit)] + _common(cookies) + [url]
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if proc.returncode != 0:
        raise NetError(_explain(proc.stderr.decode("utf-8", "replace"), url))
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except ValueError:
        raise NetError("رد غير مفهوم من الموقع.")
    entries = data.get("entries")
    if entries is None:
        entries = [data]
    out = []
    for entry in entries:
        if not entry:
            continue
        title = (entry.get("title") or "").strip()
        title = "".join(ch for ch in title if ch.isprintable())[:120]
        out.append({
            "id": entry.get("id") or "",
            "title": title,
            "url": entry.get("webpage_url") or entry.get("url") or url,
            "duration": entry.get("duration"),
            "site": site_of(url),
        })
    if not out:
        raise NetError("الرابط مفيهوش فيديوهات.")
    return out


def fetch(url, workdir, cookies=None, max_height=1080, manual=True):
    """Download one video into workdir and return the file path."""
    cmd = find_ytdlp()
    if not cmd:
        raise NetError("yt-dlp مش موجود. شغّل install.ps1 تاني، أو نزّل الفيديو وقيّسه كملف.")
    template = os.path.join(workdir, "%(id)s.%(ext)s")
    fmt = ("bv*[height<=%d][ext=mp4]+ba[ext=m4a]/b[height<=%d]/bv*[height<=%d]+ba/b"
           % (max_height, max_height, max_height))
    args = cmd + ["-f", fmt, "--merge-output-format", "mp4", "-o", template,
                  "--print", "after_move:filepath"] + _common(cookies) + [url]
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
    if proc.returncode != 0:
        raise NetError(_explain(proc.stderr.decode("utf-8", "replace"), url,
                                 manual=manual))
    lines = [line.strip() for line in proc.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
    for line in reversed(lines):
        if os.path.isfile(line):
            return line
    for name in sorted(os.listdir(workdir)):
        path = os.path.join(workdir, name)
        if os.path.isfile(path) and name.lower().endswith((".mp4", ".mkv", ".webm", ".mov")):
            return path
    raise NetError("التحميل خلص بس مفيش ملف في المكان المتوقع.")
