@echo off
setlocal
cd /d "%~dp0"
title PostHawk: make a release zip

rem  Packs only what may be shared (the files the GitHub release holds) into one zip file, next to
rem  this folder. Your data, logs, avatars, models, AI Python and FFmpeg stay out, and no zip is made
rem  if one of your stream keys or a personal folder path is found in a file that would go in.
rem  tools\make_release_zip.py explains it all. Nothing in this folder is changed.

set "PICK=-3"

set "PY="
where py >nul 2>nul && set "PY=py %PICK%"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

%PY% "%~dp0tools\make_release_zip.py" %*
echo.
pause
exit /b 0

:nopython
echo.
echo  PostHawk needs Python 3.11 or newer, and it was not found on this computer
echo  (or the one that was found is too old).
echo.
echo  Get it from the official site: https://www.python.org/downloads/
echo  Then double-click this file again.
echo.
pause
exit /b 1
