@echo off
setlocal
cd /d "%~dp0"
title PostHawk: desktop shortcut

rem  Puts a "PostHawk" shortcut with PostHawk's icon on your desktop. Double-clicking it does the same as
rem  double-clicking "Start PostHawk.bat". Nothing else on your PC is changed, and you can delete the shortcut
rem  like any other. If you move the PostHawk folder, run this file again.
rem  It uses Windows' own PowerShell and its WScript.Shell, the usual way to make a shortcut.

set "PH=%~dp0"
if not exist "%PH%assets\posthawk.ico" goto noicon
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d = [Environment]::GetFolderPath('Desktop');" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'PostHawk.lnk'));" ^
  "$s.TargetPath = Join-Path $env:PH 'Start PostHawk.bat';" ^
  "$s.WorkingDirectory = $env:PH;" ^
  "$s.IconLocation = (Join-Path $env:PH 'assets\posthawk.ico') + ',0';" ^
  "$s.WindowStyle = 7;" ^
  "$s.Description = 'Open PostHawk';" ^
  "$s.Save(); Write-Output ('Made: ' + (Join-Path $d 'PostHawk.lnk'))"
if errorlevel 1 goto failed
echo.
echo  Done: the PostHawk shortcut is on your desktop.
echo  If it still shows an old icon, wait a moment or press F5 on the desktop.
echo.
pause
exit /b 0

:noicon
echo.
echo  The icon file assets\posthawk.ico is missing from the PostHawk folder.
echo  Copy the whole PostHawk folder again, then double-click this file again.
echo.
pause
exit /b 1

:failed
echo.
echo  Windows did not make the shortcut (see the message above).
echo  You can make one by hand: right-click "Start PostHawk.bat", Show more options, Send to,
echo  Desktop (create shortcut). Then right-click the shortcut, Properties, Change Icon...,
echo  and choose assets\posthawk.ico in the PostHawk folder.
echo.
pause
exit /b 1
