"""mizan_media -- everything that touches ffmpeg.

Only this module knows how the media is read. Every number comes from a
decoder pass; nothing here guesses.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

IS_WIN = os.name == "nt"
EXE = "ffmpeg.exe" if IS_WIN else "ffmpeg"
PEXE = "ffprobe.exe" if IS_WIN else "ffprobe"


class MediaError(Exception):
    pass


def _candidates(name):
    env = os.environ.get("MIZAN_" + name.split(".")[0].upper())
    if env:
        yield env
    here = os.path.dirname(os.path.abspath(__file__))
    names = [name] if name.lower().endswith(".exe") else [name, name + ".exe"]
    for sub in (os.path.join("ffmpeg", "bin"), "ffmpeg"):
        for candidate_name in names:
            yield os.path.join(here, sub, candidate_name)
    for candidate_name in names:
        yield os.path.join(here, candidate_name)
    found = shutil.which(name)
    if found:
        yield found


def data_dir():
    """Where this tool keeps its own files: the same rule as the reference store."""
    override = os.environ.get("MIZAN_DATA")
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    here = os.path.dirname(os.path.abspath(__file__))
    preferred = os.path.join(here, "data")
    try:
        os.makedirs(preferred, exist_ok=True)
        probe = os.path.join(preferred, ".write-test")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.unlink(probe)
        return preferred
    except OSError:
        fallback = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                                "Mizan")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def work_dir(prefix="mizan-"):
    """A scratch folder inside the tool, never the system temp.

    The system temp on Windows can come back as an 8.3 short name
    (C:/Users/FANTAST~1/...) which some tools cannot open, and it can sit on
    another drive. A folder under the tool's own data is short, real, and his.
    """
    base = None
    try:
        base = os.path.join(data_dir(), "work")
        os.makedirs(base, exist_ok=True)
        probe = os.path.join(base, ".ok")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("1")
        os.unlink(probe)
    except OSError:
        base = None
    return tempfile.mkdtemp(prefix=prefix, dir=base)


def filter_path(path):
    """A path safe to put inside an ffmpeg filter option.

    A filter string splits options on ':', so a Windows path with a drive letter
    breaks the parser: the colon ends the option. Forward slashes plus an
    escaped colon fix it.
    """
    text = os.path.abspath(path).replace("\\", "/")
    text = text.replace(":", "\\:")
    return "'%s'" % text


_FILTERS = None


def filters():
    """The filter names this ffmpeg build actually has."""
    global _FILTERS
    if _FILTERS is None:
        out = run_out([find_tool(EXE), "-hide_banner", "-filters"])
        names = set()
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and not line.startswith("Filters:"):
                names.add(parts[1])
        _FILTERS = names
    return _FILTERS


def require_filters(*names):
    """Say which filter is missing instead of dying inside a filter graph."""
    have = filters()
    missing = [name for name in names if name not in have]
    if missing:
        raise MediaError(
            "نسخة ffmpeg اللي على الجهاز مفيهاش الفلاتر: %s. "
            "نزّل نسخة كاملة (gpl) أو شيل MIZAN_FFMPEG لو بيشاور على نسخة ناقصة."
            % ", ".join(missing))


def find_tool(name):
    for cand in _candidates(name):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise MediaError(
        "مش لاقي %s. شغّل install.ps1 تاني أو حط المسار في MIZAN_FFMPEG." % name
    )


def run_out(args, timeout=900):
    """Run a tool and return its stdout (ffprobe writes JSON there)."""
    proc = _call(args, timeout)
    return proc.stdout.decode("utf-8", "replace")


def run(args, timeout=900):
    """Run a tool and return its stderr (ffmpeg writes its reports there)."""
    proc = _call(args, timeout)
    return proc.stderr.decode("utf-8", "replace")


def _call(args, timeout=900):
    proc = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=0x08000000 if IS_WIN else 0,
    )
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
        raise MediaError("ffmpeg فشل: %s" % " | ".join(tail))
    return proc


def probe(path):
    out = run_out([find_tool(PEXE), "-v", "error", "-print_format", "json",
                   "-show_format", "-show_streams", path])
    data = json.loads(out)
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise MediaError("الملف مفيهوش صورة: %s" % os.path.basename(path))
    fmt = data.get("format") or {}

    rotation = 0
    for side in video.get("side_data_list") or []:
        if "rotation" in side:
            rotation = int(float(side["rotation"]))
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if rotation in (90, 270):
        width, height = height, width

    fps = 0.0
    rate = video.get("r_frame_rate") or video.get("avg_frame_rate") or "0/1"
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0

    duration = float(fmt.get("duration") or video.get("duration") or 0.0)
    frames = video.get("nb_frames")
    try:
        frames = int(frames)
    except (TypeError, ValueError):
        frames = int(round(duration * fps)) if fps else 0

    bitrate = fmt.get("bit_rate") or video.get("bit_rate")
    try:
        bitrate_kbps = round(float(bitrate) / 1000.0)
    except (TypeError, ValueError):
        bitrate_kbps = None

    return {
        "duration_s": duration,
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "frames": frames,
        "bitrate_kbps": bitrate_kbps,
        "video_codec": video.get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
        "audio_sample_rate": int((audio or {}).get("sample_rate") or 0) or None,
        "has_audio": audio is not None,
        "container": (fmt.get("format_name") or "").split(",")[0],
    }


def loudness(path):
    """EBU R128 integrated loudness, loudness range and true peak."""
    require_filters("loudnorm")
    err = run([find_tool(EXE), "-nostdin", "-hide_banner", "-nostats", "-i", path,
               "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    block = re.search(r"\{[^{}]*\}", err, re.S)
    if not block:
        return {}
    try:
        data = json.loads(block.group(0))
    except ValueError:
        return {}
    out = {}
    for key, name in (("input_i", "lufs_i"), ("input_lra", "lra"),
                      ("input_tp", "true_peak_dbtp"), ("input_thresh", "lufs_thresh")):
        try:
            out[name] = float(data[key])
        except (KeyError, TypeError, ValueError):
            pass
    return out


def decode_pcm(path, rate=8000):
    """Mono PCM wav in a temp file, for the envelope and pace analysis."""
    folder = work_dir("mizan-audio-")
    wav = os.path.join(folder, "audio.wav")
    try:
        run([find_tool(EXE), "-nostdin", "-v", "error", "-y", "-i", path,
             "-vn", "-ac", "1", "-ar", str(rate), "-f", "wav", wav])
    except MediaError:
        os.unlink(wav)
        raise
    return wav


def _series(path, vf, key, txt):
    run([find_tool(EXE), "-nostdin", "-v", "error", "-i", path, "-vf", vf,
         "-f", "null", "-"])
    values = []
    times = []
    if os.path.exists(txt):
        with open(txt, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "pts_time:" in line:
                    m = re.search(r"pts_time:([0-9.]+)", line)
                    times.append(float(m.group(1)) if m else None)
                elif key + "=" in line:
                    m = re.search(re.escape(key) + r"=(-?[0-9.]+)", line)
                    if m:
                        values.append(float(m.group(1)))
    return values, times


def motion(path, workdir, width=180):
    """Per-frame luma difference to the previous frame: how much the picture moves."""
    require_filters("scale", "format", "tblend", "signalstats", "metadata")
    vf = ("scale=%d:-2,format=gray,tblend=all_mode=difference,"
          "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=%s"
          % (width, filter_path(os.path.join(workdir, "motion.txt"))))
    values, _ = _series(path, vf, "lavfi.signalstats.YAVG",
                        os.path.join(workdir, "motion.txt"))
    return values


def scene_scores(path, workdir, width=180):
    """Per-frame scene-change score. A cut is a score above CUT_THRESHOLD."""
    require_filters("scale", "select", "metadata")
    vf = ("scale=%d:-2,select='gte(scene,0)',"
          "metadata=print:key=lavfi.scene_score:file=%s"
          % (width, filter_path(os.path.join(workdir, "scene.txt"))))
    values, _ = _series(path, vf, "lavfi.scene_score",
                        os.path.join(workdir, "scene.txt"))
    return values


def frame_ok(path):
    try:
        probe(path)
        return True, ""
    except MediaError as exc:
        return False, str(exc)
