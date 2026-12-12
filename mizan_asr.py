"""mizan_asr -- الكلمات من الصوت بمحرّك محلي على الجهاز.

whisper-cli هو اللي بيحوّل الكلام لنص: محلي، من غير نت، ومن غير أي رفع. الموديول
ده بيدوّر عليه بالترتيب (متغير بيئة، ثم جوّه فولدر الأداة، ثم PATH، ثم أماكن
التثبيت المعتادة)، بيشغّله على الصوت المفكوك، وبيقرا اللي طلعه.

لو مش موجود: بيقول "مش مقاس" وبيقول الأماكن اللي دوّر فيها والمكان اللي المفروض
يتحط فيه. مبيخمّنش عدد كلمات من عدد المقاطع — رقم مش مقاس أنضف من رقم مخترع.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import mizan_media
import mizan_refs

CLI_NAMES = ("whisper-cli.exe", "whisper-cli", "whisper.exe", "whisper",
             "main.exe", "main")
# exactly these, nothing else: on Windows shutil.which("main") happily returns
# C:\Windows\System32\main.CPL, which is a Control Panel applet, not whisper.
ALLOWED_NAMES = frozenset(name.lower() for name in CLI_NAMES)


def looks_like_engine(path):
    """A real executable with exactly one of the names we know."""
    if not path or not os.path.isfile(path):
        return False
    name = os.path.basename(path).lower()
    if name not in ALLOWED_NAMES:
        return False
    extension = os.path.splitext(name)[1]
    return extension in ("", ".exe")
MODEL_PREFERENCE = ("base", "small", "medium", "large", "tiny")


def tool_dir():
    return os.path.dirname(os.path.abspath(__file__))


def rakza_roots():
    """A Rakza install sitting next to this tool, and the usual install places.

    Two tools on one machine should share one 165 MB engine, not carry two.
    """
    roots = []
    here = tool_dir()
    parent = os.path.dirname(here)
    if parent:
        # أي فولدر جانبنا اسمه فيه Rakza، مش أسماء محفوظة
        try:
            for name in sorted(os.listdir(parent)):
                if "rakza" in name.lower():
                    roots.append(os.path.join(parent, name))
        except OSError:
            pass
        for name in ("Rakza", "rakza", "Rakza-Windows", "rakza-tashkhees"):
            roots.append(os.path.join(parent, name))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots += [os.path.join(local, "Programs", "Rakza"),
                  os.path.join(local, "Rakza")]
    program = os.environ.get("PROGRAMFILES")
    if program:
        roots.append(os.path.join(program, "Rakza"))
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(os.path.join(appdata, "Rakza"))
    seen, out = set(), []
    for root in roots:
        if root and root not in seen and os.path.isdir(root):
            seen.add(root)
            out.append(root)
    return out


def rakza_homes():
    """كل فولدر Rakza، وكمان اللي جوّاه فولدر Rakza تاني.

    زيب الإصدار بيفك في فولدر Rakza، فأمر التنصيب بسطر واحد بيخلّي الشكل:
    %USERPROFILE%\\Rakza\\Rakza\\resources\\app\\vendor\\whisper. الشكلين
    تثبيت حقيقي، فبندوّر في الاتنين من غير ما نفترض مسار حد.
    """
    out = []
    for root in rakza_roots():
        out.append(root)
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if "rakza" in name.lower():
                deep = os.path.join(root, name)
                if os.path.isdir(deep):
                    out.append(deep)
    seen, uniq = set(), []
    for home in out:
        key = os.path.normcase(home)
        if key not in seen:
            seen.add(key)
            uniq.append(home)
    return uniq


def _cli_candidates():
    here = tool_dir()
    for sub in (("vendor", "whisper"), ("whisper",), ()):
        for name in CLI_NAMES:
            yield os.path.join(here, *(sub + (name,)))
    for root in rakza_homes():
        for sub in (("resources", "app", "vendor", "whisper"), ("vendor", "whisper"),
                    ("whisper",)):
            for name in CLI_NAMES:
                yield os.path.join(root, *(sub + (name,)))
    for name in CLI_NAMES:
        found = shutil.which(name)
        if found:
            yield found
    bases = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        bases += [os.path.join(local, "Programs", "whisper.cpp"),
                  os.path.join(local, "Programs", "Rakza", "resources", "app",
                               "vendor", "whisper")]
    program = os.environ.get("PROGRAMFILES")
    if program:
        bases.append(os.path.join(program, "Rakza", "resources", "app", "vendor", "whisper"))
    bases += [r"C:\whisper.cpp", "/usr/local/bin", "/opt/whisper.cpp"]
    for base in bases:
        for name in CLI_NAMES:
            yield os.path.join(base, name)


def find_cli():
    """(path or None, everything we looked at)."""
    tried = []
    override = os.environ.get("MIZAN_WHISPER")
    if override:
        tried.append(override)
        # an explicit path from the user is trusted further: a .py is allowed
        # there so the whole chain can be tested without the real engine.
        if os.path.isfile(override) and (looks_like_engine(override)
                                         or override.lower().endswith(".py")):
            return override, tried
    for candidate in _cli_candidates():
        if not candidate:
            continue
        tried.append(candidate)
        if looks_like_engine(candidate):
            return candidate, tried
    return None, tried


def _model_candidates(cli):
    override = os.environ.get("MIZAN_WHISPER_MODEL")
    if override:
        yield override
    dirs = []
    if cli:
        here = os.path.dirname(os.path.abspath(cli))
        dirs += [os.path.join(here, "models"), here,
                 os.path.join(os.path.dirname(here), "models")]
    dirs += [os.path.join(tool_dir(), "vendor", "whisper", "models"),
             os.path.join(tool_dir(), "models")]
    for root in rakza_homes():
        dirs += [os.path.join(root, "models"),
                 os.path.join(root, "data", "models"),
                 os.path.join(root, "resources", "app", "vendor", "whisper", "models")]
    for folder in dirs:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.endswith(".bin") and "ggml" in name:
                yield os.path.join(folder, name)


def _models_under(root, max_depth=4, limit=250):
    """A bounded walk: Rakza keeps its model in a data folder we cannot guess."""
    base = root.rstrip("\\/").count(os.sep)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        seen += 1
        if seen > limit:
            break
        if dirpath.count(os.sep) - base >= max_depth:
            dirnames[:] = []
        for name in filenames:
            if name.endswith(".bin") and "ggml" in name:
                yield os.path.join(dirpath, name)


def find_model(cli):
    found = [path for path in _model_candidates(cli) if os.path.isfile(path)]
    if not found:
        for root in rakza_homes():
            found.extend(_models_under(root))
            if found:
                break
    if not found:
        return None

    def rank(path):
        name = os.path.basename(path).lower()
        for index, word in enumerate(MODEL_PREFERENCE):
            if word in name:
                return index
        return len(MODEL_PREFERENCE)

    return sorted(found, key=rank)[0]


def where_it_goes():
    return os.path.join(tool_dir(), "vendor", "whisper")


def rakza_places():
    """The exact Rakza paths this machine was checked for, real paths only."""
    out = []
    for root in rakza_homes():
        out.append(os.path.join(root, "resources", "app", "vendor", "whisper"))
    return out


def status():
    """Can we count words on this machine, and if not, why and where to put it."""
    cli, tried = find_cli()
    if not cli:
        places = [where_it_goes()] + rakza_places()
        return {"ok": False, "cli": None, "model": None, "tried": tried,
                "reason": "whisper-cli مش موجود على الجهاز.",
                "fix": where_it_goes(), "places": places}
    model = find_model(cli)
    if not model:
        return {"ok": False, "cli": cli, "model": None, "tried": tried,
                "reason": "whisper-cli موجود بس الموديل (ggml-*.bin) مش موجود جانبه.",
                "fix": os.path.join(os.path.dirname(os.path.abspath(cli)), "models")}
    return {"ok": True, "cli": cli, "model": model, "tried": tried, "reason": "", "fix": ""}


def _run(prefix, args, timeout):
    proc = subprocess.run(prefix + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout,
                          creationflags=0x08000000 if os.name == "nt" else 0)
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), \
        proc.stderr.decode("utf-8", "replace")


def _srt_seconds(stamp):
    stamp = stamp.replace(",", ".")
    hours, minutes, rest = stamp.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def parse_srt(text):
    """[[start, end, line], ...] out of an SRT file, nothing inferred."""
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.strip().split("\n") if line.strip()]
        if not lines:
            continue
        index = 0
        if lines[0].strip().isdigit():
            index = 1
        if index >= len(lines) or "-->" not in lines[index]:
            continue
        start_raw, end_raw = lines[index].split("-->")
        try:
            start = _srt_seconds(start_raw.strip())
            end = _srt_seconds(end_raw.strip().split()[0])
        except (ValueError, IndexError):
            continue
        body = " ".join(line.strip() for line in lines[index + 1:]).strip()
        if body:
            out.append([round(start, 2), round(end, 2), body])
    return out


def count_words(text):
    """Words as a person counts them: whitespace separated, nothing else."""
    return len([word for word in text.replace("\n", " ").split() if word.strip()])


def _cache_path(video_path):
    stat = os.stat(video_path)
    key = "%s|%d|%d" % (os.path.abspath(video_path), stat.st_size, int(stat.st_mtime))
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    folder = os.path.join(mizan_refs.data_dir(), "transcripts")
    return os.path.join(folder, digest + ".json")


def transcribe(video_path, language="ar", timeout=3600, log=None, use_cache=True):
    """Run the local engine and return {segments, words, engine, cached}."""
    cache = _cache_path(video_path)
    if use_cache and os.path.isfile(cache):
        try:
            with open(cache, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            data["cached"] = True
            return data
        except (OSError, ValueError):
            pass
    state = status()
    if not state["ok"]:
        raise RuntimeError(state["reason"])
    cli, model = state["cli"], state["model"]
    prefix = [sys.executable, cli] if cli.lower().endswith(".py") else [cli]
    work = mizan_media.work_dir("mizan-asr-")
    try:
        wav = os.path.join(work, "audio.wav")
        mizan_media.run([mizan_media.find_tool("ffmpeg"), "-v", "error", "-y",
                         "-i", video_path, "-vn", "-ac", "1", "-ar", "16000",
                         "-c:a", "pcm_s16le", wav])
        base = os.path.join(work, "out")
        srt = base + ".srt"
        if log:
            log("  بيفرّغ الصوت (whisper، محلي)...")
        # two attempts: what we think the flags are, then the smallest set that
        # any whisper.cpp build understands. A version difference must show up
        # as a readable failure, never as an empty transcript.
        attempts = [
            ["-m", model, "-f", wav, "-l", language, "-osrt", "-of", base],
            ["-m", model, "-f", wav, "-osrt", "-of", base, "-l", "auto"],
        ]
        segments, last = [], ""
        for argv in attempts:
            code, out, err = _run(prefix, argv, timeout)
            last = (err or out).strip()
            if code == 0 and os.path.isfile(srt):
                with open(srt, "r", encoding="utf-8", errors="replace") as fh:
                    segments = parse_srt(fh.read())
                if segments:
                    break
                last = "الملف اللي طلع مفيهوش ولا سطر بتوقيت."
            elif not last:
                last = "كود خروج %d" % code
        if not segments:
            tail = " | ".join(last.splitlines()[-4:]) if last else "مفيش مخرجات."
            raise RuntimeError("whisper-cli فشل: %s" % tail)
        words = sum(count_words(item[2]) for item in segments)
        data = {"segments": segments, "words": words,
                "engine": "whisper-cli", "language": language, "cached": False}
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
        except OSError:
            pass
        return data
    finally:
        shutil.rmtree(work, ignore_errors=True)


def word_series(segments):
    """Words per second, one entry per second that has words in it."""
    counts = {}
    for start, _end, text in segments:
        bucket = int(float(start))
        counts[bucket] = counts.get(bucket, 0) + count_words(text)
    return [{"t": second, "words": count} for second, count in sorted(counts.items())]
