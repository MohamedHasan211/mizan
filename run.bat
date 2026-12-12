@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
:menu
echo.
echo  ================  mizan  ================
echo   1  قياس فيديو
echo   2  إضافة فيديوهات مرجعية من فولدر
echo   3  قياس فيديو ومقارنته بالمراجع
echo   4  تقرير HTML
echo   5  المراجع المسجلة
echo   6  بناء مكتبة المراجع بالبحث (discover)
echo   7  حالة المكتبة (library)
echo   8  الفحص الذاتي
echo   9  doctor
echo   0  خروج
echo.
set /p choice="  اختار: "
if "%choice%"=="1" goto analyze
if "%choice%"=="2" goto refs
if "%choice%"=="3" goto compare
if "%choice%"=="4" goto report
if "%choice%"=="5" goto list
if "%choice%"=="6" goto discover
if "%choice%"=="7" goto library
if "%choice%"=="8" goto selftest
if "%choice%"=="9" goto doctor
if "%choice%"=="0" exit /b 0
goto menu

:analyze
set /p v="  مسار الفيديو: "
python mizan.py analyze "%v%"
pause
goto menu

:refs
set /p d="  مسار فولدر المراجع: "
set /p n="  اسم الحساب (مثال @اسم): "
python mizan.py refs add "%d%" --name "%n%"
pause
goto menu

:compare
set /p v="  مسار الفيديو: "
python mizan.py compare "%v%"
pause
goto menu

:report
set /p v="  مسار الفيديو: "
python mizan.py report "%v%" --open
pause
goto menu

:list
python mizan.py refs list
pause
goto menu

:discover
python mizan.py discover
pause
goto menu

:library
python mizan.py library
pause
goto menu

:selftest
python mizan.py selftest
pause
goto menu

:doctor
python mizan.py doctor
pause
goto menu
