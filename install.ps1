# mizan install -- أمر واحد، ومفيش خطوة يدوية بعده.
#
# اللي بيعمله بالترتيب، ومش بيعمل غيره:
#   1. يتأكد إن بايثون موجود (ولو مش موجود بيجيبه بـ winget).
#   2. بينزّل ملفات الأداة في فولدر (افتراضي: $HOME\mizan).
#   3. بينزّل ffmpeg مرة واحدة وبيحطه جوه الفولدر، لو مش موجود.
#   4. بيشغّل الفحص الذاتي بنفسه، ولو الفحص فشل بيقول فشل ومش بيدّعي نجاح.
#   5. بيضيف أمر mizan على PATH، فتقدر تكتب mizan من أي مكان.
#
# التشغيل:
#   irm https://raw.githubusercontent.com/MohamedHasan211/mizan/main/install.ps1 | iex
#   أو لو الملفات عندك: powershell -ExecutionPolicy Bypass -File install.ps1
#
# من غير نت خالص (الفولدر لازم يكون فيه ملفات الأداة، و ffmpeg):
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Offline

param(
    [string]$Path = (Join-Path $HOME "mizan"),
    [string]$Repo = "MohamedHasan211/mizan",
    [string]$Branch = "main",
    [switch]$NoPath,
    [switch]$Offline
)

$ErrorActionPreference = "Stop"
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
$ProgressPreference = "SilentlyContinue"

# العربي في ويندوز PowerShell 5.1: الكونسول على كود بيدج قديم بيطبع رموز غريبة،
# والبايثون بيكتب UTF-8 فالسطور العربية بتطلع مش مقروءة. بنحوّل الكونسول
# لـUTF-8 طول السكربت، وبنرجّعه زي ما كان في الآخر.
$script:MizanOldEncoding = $null
function Enable-Utf8Console {
    try {
        $script:MizanOldEncoding = [Console]::OutputEncoding
        [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    } catch { }
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUTF8 = "1"
    try { $global:OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
}
function Restore-Console {
    if ($script:MizanOldEncoding) {
        try { [Console]::OutputEncoding = $script:MizanOldEncoding } catch { }
        $script:MizanOldEncoding = $null
    }
}
Enable-Utf8Console
trap { Restore-Console; throw }

# أي برنامج خارجي بيكتب على stderr (سيرفر الفحص الذاتي، schtasks، ffmpeg) بيتحوّل
# لخطأ قاتل مع ErrorActionPreference=Stop، فالتنصيب يموت بعد ما نجح. الهيلبر ده
# بياخد المخرجات كنص عادي وبيرجّع السطور وكود الخروج.
function Invoke-Program($exe, $arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $lines = @()
    $code = 0
    try {
        $lines = @(& $exe @arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } catch {
        $lines = @("$($_.Exception.Message)")
        $code = 1
    } finally {
        $ErrorActionPreference = $previous
    }
    return @{ lines = $lines; code = $code }
}

function Say($text) { Write-Host $text }
function Fail($text, $hint) {
    Write-Host ""
    Write-Host "فشل: $text" -ForegroundColor Red
    if ($hint) { Write-Host $hint -ForegroundColor Yellow }
    Restore-Console
    throw "mizan install: $text"
}
function Test-Python($exe) {
    try {
        $got = Invoke-Program $exe @("-c", "import sys;print(sys.version_info[0])")
        return ($got.code -eq 0 -and ($got.lines -join "").Trim() -eq "3")
    } catch { return $false }
}

$selfTestFailed = $false
Say "mizan install"
Say "  الفولدر: $Path"

# ---------------------------------------------------------------- 1. بايثون
$python = $null
foreach ($candidate in @("python", "python3", "py")) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Python $cmd.Source)) { $python = $cmd.Source; break }
}
if (-not $python) {
    foreach ($guess in @("Python312", "Python313", "Python311")) {
        $known = Join-Path $env:LOCALAPPDATA "Programs\Python\$guess\python.exe"
        if ((Test-Path $known) -and (Test-Python $known)) { $python = $known; break }
    }
}
if (-not $python) {
    Say "  بايثون مش موجود، بيجيبه winget..."
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Fail "مفيش بايثون ومفيش winget. نزّل Python من python.org وبعدين شغّل الأمر تاني."
    }
    & winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
    foreach ($guess in @("Python312", "Python313")) {
        $known = Join-Path $env:LOCALAPPDATA "Programs\Python\$guess\python.exe"
        if ((Test-Path $known) -and (Test-Python $known)) { $python = $known; break }
    }
    if (-not $python) {
        $cmd = Get-Command python -ErrorAction SilentlyContinue
        if ($cmd -and (Test-Python $cmd.Source)) { $python = $cmd.Source }
    }
}
if (-not $python) { Fail "بايثون لسه مش موجود بعد التثبيت. افتح تيرمنال جديد وشغّل الأمر تاني." }
Say "  بايثون: $python"

# ---------------------------------------------------------------- 2. الملفات
New-Item -ItemType Directory -Force -Path $Path | Out-Null
foreach ($folder in @("data", "data\work", "inbox", "reports", "vendor\whisper")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Path $folder) | Out-Null
}

# كل ملفات .py بتتنسخ، مش ليستة مكتوبة بإيد: لو اتضاف موديول جديد
# بيتنسخ لوحده ومش ممكن التثبيت يطلع أداة ناقصة.
function Copy-Tool($source) {
    $count = 0
    Get-ChildItem -Path $source -Filter "*.py" -File -ErrorAction SilentlyContinue | ForEach-Object {
        Copy-Item -Force $_.FullName (Join-Path $Path $_.Name)
        $count++
    }
    foreach ($extra in @("run.bat", "README.md", "install.ps1", ".gitignore")) {
        $from = Join-Path $source $extra
        if (Test-Path $from) { Copy-Item -Force $from (Join-Path $Path $extra); $count++ }
    }
    return $count
}

$here = $null
try { if ($MyInvocation.MyCommand.Path) { $here = Split-Path -Parent $MyInvocation.MyCommand.Path } } catch { }
$script:IsFile = [bool]$here

$copied = 0
if ($here -and (Test-Path (Join-Path $here "mizan.py"))) {
    Say "  بينسخ من الفولدر اللي جنبه: $here"
    $copied = Copy-Tool $here
} elseif ($Offline) {
    Fail "وضع -Offline ومفيش ملفات الأداة جانب install.ps1. الفولدر لازم يكون فيه mizan.py وباقي الملفات."
} else {
    Say "  بينزّل من جيت هب: $Repo"
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("mizan-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = Join-Path $tmp "src.zip"
    $url = "https://codeload.github.com/$Repo/zip/refs/heads/$Branch"
    try { Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing }
    catch { Fail "مش قادر ينزّل الملفات من $url — اتأكد من النت." }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $src = Get-ChildItem $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName "mizan.py") } | Select-Object -First 1
    if (-not $src) { Fail "الملف اللي نزل مش فيه mizan.py." }
    $copied = Copy-Tool $src.FullName
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
Say "  اتنسخ $copied ملف"
if (-not (Test-Path (Join-Path $Path "mizan.py"))) { Fail "mizan.py مش موجود في $Path" }

# ---------------------------------------------------------------- 3. ffmpeg
$ffmpeg = Join-Path (Join-Path (Join-Path $Path "ffmpeg") "bin") "ffmpeg.exe"
$ffprobe = Join-Path (Join-Path (Join-Path $Path "ffmpeg") "bin") "ffprobe.exe"
$bundled = $null
if ($here) {
    $candidate = Join-Path (Join-Path $here "ffmpeg") "bin"
    if ((Test-Path (Join-Path $candidate "ffmpeg.exe")) -and (Test-Path (Join-Path $candidate "ffprobe.exe"))) {
        $bundled = $candidate
    }
}
if ((Test-Path $ffmpeg) -and (Test-Path $ffprobe)) {
    Say "  ffmpeg: موجود في الفولدر"
} elseif ($bundled) {
    New-Item -ItemType Directory -Force -Path (Join-Path (Join-Path $Path "ffmpeg") "bin") | Out-Null
    Copy-Item -Force (Join-Path $bundled "ffmpeg.exe") $ffmpeg
    Copy-Item -Force (Join-Path $bundled "ffprobe.exe") $ffprobe
    Say "  ffmpeg: اتنسخ من الفولدر اللي جنبه"
} else {
    $onPath = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($onPath) {
        Say "  ffmpeg: موجود على الجهاز ($($onPath.Source))"
    } elseif ($Offline) {
        Fail "ffmpeg مش موجود، ومفيش نت في وضع -Offline." @"
عشان يشتغل من غير نت، حط الملفين دول:
  ffmpeg.exe
  ffprobe.exe
في فولدر اسمه ffmpeg\bin جانب install.ps1، وشغّل الأمر تاني.
أو وصّل النت مرة واحدة وشغّل الأمر من غير -Offline.
"@
    } else {
        Say "  ffmpeg: بينزّل (مرة واحدة، حوالي ٤٠ ميجا)..."
        $tmp2 = Join-Path ([System.IO.Path]::GetTempPath()) ("mizan-ffmpeg-" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Force -Path $tmp2 | Out-Null
        $zip2 = Join-Path $tmp2 "ffmpeg.zip"
        $sources = @(
            "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip",
            "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        )
        $got = $false
        foreach ($src2 in $sources) {
            try {
                Invoke-WebRequest -Uri $src2 -OutFile $zip2 -UseBasicParsing
                $got = $true
                break
            } catch { Say "    مش قادر من $src2" }
        }
        if (-not $got) { Fail "مش قادر ينزّل ffmpeg. الأداة مش هتشتغل من غيره." }
        Expand-Archive -Path $zip2 -DestinationPath $tmp2 -Force
        $exe = Get-ChildItem -Path $tmp2 -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
        $pex = Get-ChildItem -Path $tmp2 -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
        if (-not $exe -or -not $pex) { Fail "الملف اللي نزل مش فيه ffmpeg.exe و ffprobe.exe." }
        New-Item -ItemType Directory -Force -Path (Join-Path (Join-Path $Path "ffmpeg") "bin") | Out-Null
        Copy-Item -Force $exe.FullName $ffmpeg
        Copy-Item -Force $pex.FullName $ffprobe
        Remove-Item -Recurse -Force $tmp2 -ErrorAction SilentlyContinue
        Say "  ffmpeg: اتحط في $Path (فولدر ffmpeg)"
    }
}

# ---------------------------------------------------------------- 3b. yt-dlp
$ytdlp = Join-Path $Path "yt-dlp.exe"
$bundledYt = if ($here) { Join-Path $here "yt-dlp.exe" } else { $null }
if (Test-Path $ytdlp) {
    Say "  yt-dlp: موجود"
} elseif ($bundledYt -and (Test-Path $bundledYt)) {
    Copy-Item -Force $bundledYt $ytdlp
    Say "  yt-dlp: اتنسخ من الفولدر اللي جنبه"
} elseif ($Offline) {
    Say "  yt-dlp: مش موجود (وضع -Offline). الملفات شغالة، قراءة الروابط لأ."
} else {
    try {
        Invoke-WebRequest -Uri "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe" -OutFile $ytdlp -UseBasicParsing
        Say "  yt-dlp: اتنزّل"
    } catch {
        Say "  yt-dlp: مش قادر ينزّله. الملفات شغالة، قراءة الروابط لأ."
    }
}

if (Test-Path $ytdlp) {
    try {
        $ver = Invoke-Program $ytdlp @("--version")
        $verText = ($ver.lines -join " ").Trim()
        if ($ver.code -eq 0 -and $verText) { Say "  yt-dlp: بيشتغل ($verText)" }
        else { Say "  yt-dlp: الملف موجود بس مش بيشتغل. الملفات شغالة، قراءة الروابط لأ." }
    } catch {
        Say "  yt-dlp: الملف موجود بس مش بيشتغل. الملفات شغالة، قراءة الروابط لأ."
    }
}

# ---------------------------------------------------------------- 4. الفحص
Say ""
Say "  بيفحص نفسه..."
Push-Location $Path
$doctor = Invoke-Program $python @((Join-Path $Path "mizan.py"), "doctor")
$doctor.lines | ForEach-Object { Write-Host "    $_" }
$test = Invoke-Program $python @((Join-Path $Path "mizan.py"), "selftest")
$test.lines | ForEach-Object { Write-Host "    $_" }
Pop-Location
$selfTestFailed = ($test.code -ne 0)
if ($selfTestFailed) {
    Say ""
    Say "  تحذير: الفحص الذاتي فشل على الجهاز ده." -ForegroundColor Yellow
    $failed = @($test.lines | Where-Object { $_ -match '✗' })
    if ($failed.Count -gt 0) {
        Say "  اللي فشل:"
        $failed | ForEach-Object { Say "    $($_ -replace '^\s*✗\s*', '')" }
    } else {
        $last = ""
        if ($test.lines.Count -gt 0) { $last = $test.lines[$test.lines.Count - 1] }
        Say "  مفيش سطر فشل واضح. آخر سطر: $last"
    }
    Say "  الملفات اتركبت وهتشتغل، بس القياس مش مضمون." -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 5. PATH
# cmd.exe بيقرا ملفات .bat/.cmd بايت بايت. أي سطر بينتهي لوحده بـLF، أو عربي
# جوه الملف، بيخلّي cmd يقطّع السطور ويطلع أوامر زي «'cho' is not recognized».
# عشان كده بنصلّح سطور الملفات دي، والأمر اللي على PATH بيتكتب ويتقرا ويتأكد
# منه، والملف اللي فشل الفحص مش بيتحط على PATH.
function Repair-Batch($file) {
    if (-not (Test-Path $file)) { return }
    $text = [System.IO.File]::ReadAllText($file)
    $text = $text.Replace("`r`n", "`n").Replace("`n", "`r`n")
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($file, $text, $utf8)
    $bytes = [System.IO.File]::ReadAllBytes($file)
    $lone = 0
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        if ($bytes[$i] -eq 10 -and ($i -eq 0 -or $bytes[$i - 1] -ne 13)) { $lone++ }
    }
    if ($lone -gt 0) {
        Say "  تحذير: $file فيه $lone سطر بـLF لوحده." -ForegroundColor Yellow
    }
}
Repair-Batch (Join-Path $Path "run.bat")

$launcherOk = $false
Push-Location $Path
try {
    $made = Invoke-Program $python @((Join-Path $Path "mizan.py"), "launcher", "--path", $Path, "--python", $python)
    $made.lines | ForEach-Object { Write-Host "    $_" }
    $launcherOk = ($made.code -eq 0)
} catch {
    Say "  تحذير: مش قادر أكتب الأمر mizan: $($_.Exception.Message)" -ForegroundColor Yellow
} finally {
    Pop-Location
}

if ($NoPath) {
    Say "  الأمر mizan: اتكتب، وPATH زي ما هو (عشان -NoPath)"
} elseif ($launcherOk) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath -notlike "*$Path*") {
        [Environment]::SetEnvironmentVariable("Path", "$userPath;$Path", "User")
        Say "  اتضاف على PATH: $Path (تيرمنال جديد هيشوف الأمر mizan)"
    } else {
        Say "  PATH: موجود"
    }
} else {
    Say "  الأمر mizan مش سليم، فمش هحطه على PATH." -ForegroundColor Yellow
    Say "  شغّل من مكانه لحد ما يتصلّح:" -ForegroundColor Yellow
    Say "  `"$python`" `"$Path\mizan.py`" doctor"
}

# ---------------------------------------------------------------- 6. التحديث التلقائي
# الجدولة آخر حاجة، ومحاوطة: لو فشلت، التنصيب بيكمل. الملفات اللي اتركبت أهم.
try {
    $auto = Invoke-Program $python @((Join-Path $Path "mizan.py"), "autoupdate", "enable")
    $auto.lines | ForEach-Object { Write-Host "    $_" }
    if ($auto.code -ne 0) { Say "  الملفات اتركبت، التحديث التلقائي لأ." }
} catch {
    Say "  الملفات اتركبت، التحديث التلقائي لأ."
}

try {
    $watch = Invoke-Program $python @((Join-Path $Path "mizan.py"), "autostart", "enable")
    $watch.lines | ForEach-Object { Write-Host "    $_" }
    if ($watch.code -ne 0) { Say "  الملفات اتركبت، التشغيل الدايم لأ." }
} catch {
    Say "  الملفات اتركبت، التشغيل الدايم لأ."
}

# ---------------------------------------------------------------- 7. أول بناء للمكتبة
# بيبدأ في الخلفية فورًا: التنصيب مبيستناهوش، ومفيش نافذة بتفضل مفتوحة.
# لو فشل، التنصيب بيكمل — المكتبة هتبني نفسها في أول دخول أو يوم الأحد.
try {
    $firstOut = Join-Path $Path "data\first-build.log"
    $firstErr = Join-Path $Path "data\first-build.err.log"
    $scriptPath = Join-Path $Path "mizan.py"
    $buildArgs = @("`"$scriptPath`"", "discover", "--auto")
    try {
        Start-Process -FilePath $python -ArgumentList $buildArgs -WorkingDirectory $Path `
            -WindowStyle Hidden -RedirectStandardOutput $firstOut `
            -RedirectStandardError $firstErr -ErrorAction Stop | Out-Null
    } catch {
        Start-Process -FilePath $python -ArgumentList $buildArgs -WorkingDirectory $Path | Out-Null
    }
    Say "  المكتبة بتبني نفسها في الخلفية. أول تقرير هيبقى فيه مقارنة لما تخلص."
} catch {
    Say "  الملفات اتركبت، بناء المكتبة لأ."
}

Say ""
Say "خلص. من أي تيرمنال جديد:"
Say "  mizan discover                            (يبني مكتبة المراجع بنفسه)"
Say "  mizan refs add `"D:\refs`" --name @حساب    (أو مراجع بإيدك)"
Say "  mizan compare `"D:\video.mp4`"              (أرقامك جانب المراجع)"
Say "  mizan report  `"D:\video.mp4`"              (ملف أرقام جانب الفيديو: md + json)"
Say "  mizan autoupdate status                   (التحديث التلقائي: المواعيد وآخر محاولة)"
Say "  mizan books                               (كتب محتاجها، إنت اللي بتجيب النسخة)"
Say "  mizan autostart status                    (المراقب شغال ولا لأ)"
Say ""
Say "فولدرك: $Path\inbox"
Say "  حط فيه أي فيديو، والتقرير بيفتح لوحده. مفيش أمر يتكتب."
Restore-Console
if ($selfTestFailed) {
    Say ""
    Say "الفحص الذاتي فشل — ابعت آخر ٥ سطور من اللي فوق."
    if ($script:IsFile) { exit 1 }
    return
}
if ($script:IsFile) { exit 0 }
