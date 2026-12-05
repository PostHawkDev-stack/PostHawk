@echo off
setlocal
cd /d "%~dp0"
title PostHawk self-check, in a loop

rem ---- Which Python to use --------------------------------------------------------
rem  If you have several Pythons and want a particular one, change -3 to e.g. -3.12
set "PICK=-3"

set "PY="
set "PYW="
where py >nul 2>nul && set "PY=py %PICK%"
where pyw >nul 2>nul && set "PYW=pyw %PICK%"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
  where pythonw >nul 2>nul && set "PYW=pythonw"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto nopython
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 goto notk

echo  Running every check again and again. Press Ctrl+C to stop (then N if Windows asks).
echo  Each run takes about five minutes. Runs that are not clean keep their report in logs\test_loop.
echo.
%PY% "%~dp0run_tests.py" --loop %1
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

:notk
echo.
echo  Python is installed, but its window toolkit (tcl/tk) is missing.
echo  Run the Python installer again, choose "Modify", tick "tcl/tk and IDLE",
echo  then double-click this file again.
echo.
pause
exit /b 1
