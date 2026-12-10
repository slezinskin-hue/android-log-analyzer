@echo off
rem Android Log Analyzer: collect logs from a device (read-only) into logs\<model>_<date-time>.
rem   collect.bat                     one device connected, or pick one from a list
rem   collect.bat -s 192.168.1.20:5555
rem   collect.bat --bugreport         also take a bugreport (a few minutes)
rem   collect.bat --analyze           write report.html next to the logs
rem Nothing on the device is changed: no "logcat -c", no am/pm, no reboot.
rem Other options: "ala collect --help". Uses backend\.venv created by start.bat.
setlocal
cd /d "%~dp0"
set "VENV_PY=backend\.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
  echo [ala] The Python environment is missing: run start.bat once first.
  set "RC=2"
  goto :end
)
"%VENV_PY%" -m ala collect %*
set "RC=%ERRORLEVEL%"

:end
rem Keep the window open when started by double-click from Explorer (no arguments).
if "%~1"=="" echo %CMDCMDLINE% | find /i "%~nx0" >nul && pause
exit /b %RC%
