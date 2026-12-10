@echo off
rem Android Log Analyzer command line, e.g.:
rem   ala analyze logcat.txt -o report.html
rem   ala compare ok.txt fail.txt --fail-on-new high
rem   ala live --connect 192.168.1.20
rem Uses backend\.venv created by start.bat. The exit code of "ala" is passed on (for CI).
setlocal
set "VENV_PY=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
  echo [ala] The Python environment is missing: run start.bat once first.
  exit /b 2
)
"%VENV_PY%" -m ala %*
exit /b %ERRORLEVEL%
