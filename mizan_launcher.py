"""mizan_launcher -- the `mizan` command on PATH, written byte for byte.

A .cmd file is read by cmd.exe as raw bytes. Anything that is not plain ASCII
with CRLF line endings can be mis-parsed one line at a time, which is how you
end up with «'cho' is not recognized» on screen. So this module writes the
bytes itself, then reads them back and checks them, and refuses to call a bad
file a launcher.
"""
import os

NAME = "mizan.cmd"


def body(python, script, folder):
    """The exact text of the launcher, CRLF between lines, no BOM."""
    lines = [
        "@echo off",
        "setlocal",
        'set "MIZAN_OLDCP="',
        'for /f "tokens=2 delims=:" %%a in (\'chcp\') do set "MIZAN_OLDCP=%%a"',
        "chcp 65001 >nul",
        'set "PYTHONIOENCODING=utf-8"',
        'set "PYTHONUTF8=1"',
        'cd /d "%s"' % folder,
        '"%s" "%s" %%*' % (python, script),
        'set "MIZAN_CODE=%ERRORLEVEL%"',
        'if defined MIZAN_OLDCP chcp %MIZAN_OLDCP% >nul',
        "exit /b %MIZAN_CODE%",
    ]
    return "\r\n".join(lines) + "\r\n"


def _bad_path(value, what):
    for ch in ('"', "%", "\r", "\n"):
        if ch in value:
            return "%s فيه حرف بيكسره cmd: %r" % (what, ch)
    return ""


def write(path, python, script, folder):
    """Write the launcher with ASCII bytes and CRLF, then read it back."""
    for value, what in ((python, "مسار بايثون"), (script, "مسار mizan.py"), (folder, "مسار الفولدر")):
        why = _bad_path(value, what)
        if why:
            return False, why
    text = body(python, script, folder)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(text.encode("ascii"))
    return verify(path, python, script)


def verify(path, python=None, script=None):
    """(ok, reason). Checks the bytes on disk, not the intention behind them."""
    if not os.path.isfile(path):
        return False, "الملف مش موجود: %s" % path
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw:
        return False, "الملف فاضي."
    if any(byte > 127 for byte in raw):
        return False, "فيه بايتات مش ASCII (عربي أو ترميز تاني) — cmd هيقراها غلط."
    if raw.startswith(b"\xef\xbb\xbf"):
        return False, "فيه BOM في الأول — cmd هيعتبره جزء من أول سطر."
    text = raw.decode("ascii")
    if "\r\n" not in text:
        return False, "مفيش CRLF — الملف بيتقرا بسطر واحد."
    lone = text.replace("\r\n", "")
    if "\n" in lone or "\r" in lone:
        return False, "فيه سطر بينتهي بـLF لوحده — cmd بيسوء قراءته."
    lines = [line for line in text.split("\r\n") if line.strip()]
    if not lines or lines[0].strip().lower() != "@echo off":
        return False, "أول سطر مش @echo off."
    if python and python not in text:
        return False, "مسار بايثون مش موجود في الملف."
    if script and script not in text:
        return False, "مسار mizan.py مش موجود في الملف."
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("import ", "from ", "def ", "#!")):
            return False, "فيه سطر كود بايثون جوه ملف الـcmd: %s" % stripped[:40]
    calls = [i for i, line in enumerate(lines)
             if line.strip().startswith('"') and line.strip().endswith("%*")]
    if not calls:
        return False, "مفيش سطر بينادي المحرك بالمعاملات (%*)."
    if not lines[-1].strip().lower().startswith("exit /b"):
        return False, "آخر سطر مش exit /b — كود الخروج هيتوه: %s" % lines[-1][:60]
    if calls[0] != len(lines) - 4:
        return False, "نداء المحرك مش في مكانه قبل استرجاع كود الصفحة."
    return True, ""


def install(folder, python, script=None):
    """Write it and say whether it is a launcher or just a file."""
    script = script or os.path.join(folder, "mizan.py")
    path = os.path.join(folder, NAME)
    ok, reason = write(path, python, script, folder)
    return {"path": path, "ok": ok, "reason": reason}
