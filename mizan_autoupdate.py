"""mizan_autoupdate -- التحديث الأسبوعي اللي بيحصل من غير ما يفتكر.

الوعد إن المكتبة بتتجدّد لوحدها. أمر هو لازم يكتبه مش "لوحدها". الموديول ده
بيسجّل مهمة في ويندوز بتشغّل `mizan discover --auto` مرة كل أسبوع، ومرة تانية
بعد ما يدخل الجهاز بخمس دقايق، فالاسبوع اللي الجهاز كان مقفول فيه مش اسبوع ضايع.

كل حاجة هنا قابلة للعكس: `enable` بتكتب المهمة، `disable` بتمسحها، و`status`
بتقول متسجلة ولا لأ وآخر محاولة عملت إيه.

المهمة بتشغّل نفس أمر `discover` اللي هو بيشغّله بإيده. مش بتخترع مرجع: الفلاتر
والمصدر وقاعدة "مبيمسحش حاجة موجودة" كلها في mizan_discover، مش هنا.
"""
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape

import mizan_refs

TASK_NAME = "mizan-autoupdate"
WATCH_NAME = "mizan-watch"
TASKS = {"autoupdate": TASK_NAME, "watch": WATCH_NAME}
DEFAULT_AT = "09:00"
DEFAULT_DAY = "SUN"
# تلات مرات في اليوم، كلهم في وقت يكون فيه الجهاز شغال ومفتوح.
FIRE_TIMES = ("09:00", "15:00", "21:00")

DAYS = {
    "SUN": "Sunday", "MON": "Monday", "TUE": "Tuesday", "WED": "Wednesday",
    "THU": "Thursday", "FRI": "Friday", "SAT": "Saturday",
}
DAYS_AR = {
    "SUN": "الأحد", "MON": "الاتنين", "TUE": "التلات", "WED": "الأربع",
    "THU": "الخميس", "FRI": "الجمعة", "SAT": "السبت",
}


def task_name(kind="autoupdate"):
    return TASKS.get(kind, TASK_NAME)


def tool_dir():
    return os.path.dirname(os.path.abspath(__file__))


def record_path():
    return os.path.join(mizan_refs.data_dir(), "autoupdate.json")


def log_path():
    return os.path.join(mizan_refs.data_dir(), "autoupdate.log")


def xml_path(kind="autoupdate"):
    return os.path.join(mizan_refs.data_dir(), "%s-task.xml" % task_name(kind))


def schtasks():
    """The scheduler command as a list, or None when this machine has no scheduler.

    MIZAN_SCHTASKS can point at a stand-in (a script, or "python x.py") so the
    whole thing is testable without touching a real task list.
    """
    override = os.environ.get("MIZAN_SCHTASKS")
    if override == "none":
        return None
    if override:
        if override.lower().endswith(".py"):
            return [sys.executable, override]
        return shlex.split(override, posix=(os.name != "nt"))
    found = shutil.which("schtasks")
    if found:
        return [found]
    if os.name == "nt":
        guess = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                             "System32", "schtasks.exe")
        if os.path.isfile(guess):
            return [guess]
    return None


def _run(prefix, args, timeout=120):
    try:
        proc = subprocess.run(prefix + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    text = proc.stdout.decode("utf-8", "replace") if proc.stdout else ""
    return proc.returncode, text.strip()


def _parse_at(at):
    try:
        hour, minute = str(at).split(":")[:2]
        hour, minute = int(hour), int(minute)
    except (TypeError, ValueError):
        raise ValueError("الوقت لازم يكون بالشكل 09:00")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("الوقت لازم يكون بالشكل 09:00")
    return hour, minute


def next_start(day=DEFAULT_DAY, at=DEFAULT_AT, today=None):
    """The next time that weekday comes round at that hour."""
    key = str(day).upper()
    if key not in DAYS:
        raise ValueError("اليوم لازم يكون واحد من: %s" % ", ".join(DAYS))
    hour, minute = _parse_at(at)
    today = today or datetime.date.today()
    target = list(DAYS).index(key)
    # Monday is 0 in date.weekday(), Sunday is 6
    ahead = (target - today.weekday()) % 7
    day_at = today + datetime.timedelta(days=ahead)
    now = datetime.datetime.now()
    if day_at == today and (hour, minute) <= (now.hour, now.minute):
        day_at = day_at + datetime.timedelta(days=7)
    return "%sT%02d:%02d:00" % (day_at.isoformat(), hour, minute)


def next_fire(at=DEFAULT_AT, now=None):
    """The next time that clock time comes round, as a task StartBoundary."""
    hour, minute = _parse_at(at)
    now = now or datetime.datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return target.strftime("%Y-%m-%dT%H:%M:00")


def _principal():
    """The account the task runs under: him, not the system, no stored password."""
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    who = ("%s\\%s" % (domain, user)) if (user and domain) else user
    lines = ['  <Principals>', '    <Principal id="Author">']
    if who:
        lines.append("      <UserId>%s</UserId>" % escape(who))
    lines += ["      <LogonType>InteractiveToken</LogonType>",
              "      <RunLevel>LeastPrivilege</RunLevel>",
              "    </Principal>", "  </Principals>"]
    return "\n".join(lines)


def task_xml(python=None, script=None, times=FIRE_TIMES, starts=None):
    """Three fires a day, and Windows catches up any fire it missed.

    StartWhenAvailable is what makes a missed fire (machine asleep, screen
    locked, user logged off) run as soon as the machine is available again.
    The work itself is age-gated and adds only, so a caught-up fire and a
    normal fire do the same thing and neither can damage the library.
    """
    python = python or sys.executable
    script = script or os.path.join(tool_dir(), "mizan.py")
    times = tuple(times or FIRE_TIMES)
    starts = starts or [next_fire(at) for at in times]
    args = '"%s" discover --auto' % script
    triggers = "\n".join(
        """    <CalendarTrigger>
      <StartBoundary>%s</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>""" % escape(start) for start in starts)
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>mizan</Author>
    <Description>mizan: تحديث مكتبة المراجع %s كل يوم. الأمر: mizan autoupdate disable</Description>
  </RegistrationInfo>
  <Triggers>
%s
  </Triggers>
%s
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>%s</Command>
      <Arguments>%s</Arguments>
      <WorkingDirectory>%s</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
""" % (" و".join(times), triggers, _principal(),
       escape(python), escape(args), escape(tool_dir()))


def watch_xml(python=None, script=None):
    """The always-on task: start when he logs in, restart if it falls over.

    No time limit, so it is not killed after three days. No weekly trigger:
    the watcher polls the folder itself, and the weekly refresh is its own task.
    """
    python = python or sys.executable
    script = script or os.path.join(tool_dir(), "mizan.py")
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>mizan</Author>
    <Description>mizan: بيراقب فولدر الفيديوهات ويطلع التقرير لوحده. الأمر: mizan autostart disable</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT1M</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>%(python)s</Command>
      <Arguments>%(args)s</Arguments>
      <WorkingDirectory>%(workdir)s</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
""" % {
        "python": escape(python),
        "args": escape('"%s" watch' % script),
        "workdir": escape(tool_dir()),
    }


def enable(times=FIRE_TIMES, dry_run=False, log=print, kind="autoupdate"):
    """Register the task. Returns {"ok": bool, "message": str, ...}."""
    exe = schtasks()
    name = task_name(kind)
    if kind == "watch":
        start = ""
        xml = watch_xml()
    else:
        times = tuple(times or FIRE_TIMES)
        start = ", ".join(next_fire(at) for at in times)
        xml = task_xml(times=times)
    if dry_run:
        # تجريبي: بيوري المهمة والأمر من غير ما يسجّل، وكمان على جهاز من غير جدولة
        return {"ok": True, "dry_run": True, "xml": xml, "start": start,
                "times": list(times) if kind != "watch" else [],
                "command": (exe or ["schtasks"]) + ["/Create", "/TN", name, "/XML",
                                                    xml_path(kind), "/F"],
                "message": "تجريبي: مفيش حاجة اتسجلت."}
    if not exe:
        return {"ok": False, "reason": "no-scheduler",
                "message": "مفيش schtasks على الجهاز. الجدولة على ويندوز بس."}
    path = xml_path(kind)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-16") as fh:
            fh.write(xml)
    except OSError as exc:
        return {"ok": False, "reason": "write", "message": "مش قادر يكتب ملف المهمة: %s" % exc}
    code, out = _run(exe, ["/Create", "/TN", name, "/XML", path, "/F"])
    if code != 0:
        try:
            os.unlink(path)
        except OSError:
            pass
        return {"ok": False, "reason": "register", "code": code,
                "message": "ويندوز رفض تسجيل المهمة: %s" % (out or "كود %d" % code)}
    if kind == "watch":
        return {"ok": True, "start": start, "message":
                "التشغيل الدايم متسجل: بيبدأ مع الدخول، ولو وقع ويندوز بيعيد تشغيله."}
    return {"ok": True, "start": start, "times": list(times), "message":
            "التحديث التلقائي متسجل: %s كل يوم. ولو الجهاز كان مقفول أو مقفول الشاشة "
            "وقت الميعاد، ويندوز بيشغّله أول ما يرجع." % " و".join(times)}


def disable(kind="autoupdate"):
    exe = schtasks()
    name = task_name(kind)
    if not exe:
        return {"ok": False, "reason": "no-scheduler",
                "message": "مفيش schtasks على الجهاز."}
    code, out = _run(exe, ["/Query", "/TN", name])
    if code != 0:
        return {"ok": True, "already": True, "message": "المهمة مش متسجلة أصلاً."}
    code, out = _run(exe, ["/Delete", "/TN", name, "/F"])
    if code != 0:
        return {"ok": False, "reason": "delete",
                "message": "ويندوز رفض يمسح المهمة: %s" % (out or "كود %d" % code)}
    try:
        os.unlink(xml_path())
    except OSError:
        pass
    return {"ok": True, "message": "التحديث التلقائي اتوقف. المكتبة زي ما هي، ومش هتتغير لوحدها."}


def read_record():
    path = record_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def record(result, added=0, library=None, note=""):
    """Write down that a run happened, whatever it found. Never touches refs."""
    entry = {
        "last_attempt": datetime.datetime.now().isoformat(timespec="seconds"),
        "result": result,
        "added": added,
        "library": library,
        "note": note,
    }
    path = record_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(entry, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        return entry
    return entry


def log_tail(lines=6):
    path = log_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return [line.rstrip() for line in fh.readlines()[-lines:]]
    except OSError:
        return []


def status(kind="autoupdate"):
    exe = schtasks()
    registered = None
    name = task_name(kind)
    if exe:
        code, _out = _run(exe, ["/Query", "/TN", name])
        registered = code == 0
    rec = read_record()
    days_since = None
    if rec and rec.get("last_attempt"):
        try:
            when = datetime.datetime.fromisoformat(rec["last_attempt"])
            days_since = (datetime.datetime.now() - when).days
        except ValueError:
            days_since = None
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    return {
        "task": name,
        "account": (("%s\\%s" % (domain, user)) if (user and domain) else user),
        "times": list(FIRE_TIMES) if kind != "watch" else [],
        "start_when_available": True,
        "registered": registered,
        "scheduler": bool(exe),
        "last_attempt": (rec or {}).get("last_attempt"),
        "last_result": (rec or {}).get("result"),
        "last_added": (rec or {}).get("added"),
        "days_since": days_since,
        "record": rec,
        "log": log_tail(),
        "library": len(mizan_refs.load()["refs"]),
    }
