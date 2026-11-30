@echo off
setlocal
cd /d "%~dp0"
title PostHawk: install the AI Python

rem  Sets up the AI Python (the ai_python folder) that the AI plugins' helper programs run in:
rem  Python 3.12 (from python.org, if this computer has none) and the packages the plugins use,
rem  from pypi.org. It asks before downloading anything. An ai_python folder you already have is
rem  never replaced: only missing packages are added. tools\install_ai_python.py explains it all.
rem  Close PostHawk first.

rem ---- Which Python runs this (any 3.11 or newer; the AI Python itself is 3.12) ------------
set "PICK=-3"

set "PY="
where py >nul 2>nul && set "PY=py %PICK%"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

%PY% "%~dp0tools\install_ai_python.py" %*
echo.
pause
exit /b 0

:nopython
echo.
echo  PostHawk needs Python 3.11 or newer, and it was not found on this computer
echo  (or the one that was found is too old).
echo.
echo  Get it from the official site: https://www.python.org/downloads/
echo  docs\ASSEMBLY_GUIDE.md explains the install step by step.
echo  Then double-click this file again.
echo.
pause
exit /b 1
