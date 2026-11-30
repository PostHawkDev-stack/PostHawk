@echo off
setlocal
cd /d "%~dp0"
title PostHawk: bring in AI files

rem  Copies an AI model, the Kokoro voice files and an "AI Python" from another app's folder
rem  into PostHawk. Drag that app's folder onto this file, or double-click and drag it in.
rem  Nothing in the other folder is changed. tools\bring_in_ai_files.py explains what it copies.

rem ---- Which Python to use --------------------------------------------------------
rem  If you have several Pythons and want a particular one, change -3 to e.g. -3.12
set "PICK=-3"

set "PY="
where py >nul 2>nul && set "PY=py %PICK%"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

%PY% "%~dp0tools\bring_in_ai_files.py" %*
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
