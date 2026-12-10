@echo off
rem Android Log Analyzer: start the web UI (http://127.0.0.1:8000) with one click.
rem
rem First run: creates backend\.venv (Python 3.12+ needed) and builds the UI (Node.js needed).
rem Later runs start right away; after "git pull" the Python package is reinstalled when
rem backend\pyproject.toml changed. Use "start.bat --rebuild" to rebuild the UI as well.
rem Other arguments go to "ala serve", e.g.: start.bat --port 8080 --no-open --rules D:\ivi-rules
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_PY=backend\.venv\Scripts\python.exe"
set "STAMP=backend\.venv\ala-installed-pyproject.toml"
set "REBUILD="
if /i "%~1"=="--rebuild" (
  set "REBUILD=1"
  shift
)

if exist "%VENV_PY%" goto :have_venv
call :find_python || goto :fail
echo [ala] Creating the Python environment in backend\.venv ...
"%PYTHON%" -m venv backend\.venv || goto :fail

:have_venv
fc /b "backend\pyproject.toml" "%STAMP%" >nul 2>nul
if not errorlevel 1 goto :have_package
echo [ala] Installing the backend package (a minute on the first run) ...
"%VENV_PY%" -m pip install --disable-pip-version-check -q -e backend || goto :fail
copy /y "backend\pyproject.toml" "%STAMP%" >nul

:have_package
if defined REBUILD goto :build_ui
if exist "frontend\dist\index.html" goto :serve

:build_ui
where npm >nul 2>nul
if errorlevel 1 (
  echo [ala] Node.js was not found, so the web UI cannot be built.
  echo [ala] The API still starts; install Node.js 22+ and run "start.bat --rebuild" for the UI.
  goto :serve
)
echo [ala] Building the web UI ...
pushd frontend
call npm ci --no-audit --no-fund || (popd & goto :fail)
call npm run build || (popd & goto :fail)
popd

:serve
set "ARGS="
:collect
if "%~1"=="" goto :run
set ARGS=%ARGS% %1
shift
goto :collect
:run
echo [ala] Starting Android Log Analyzer - close this window or press Ctrl+C to stop.
"%VENV_PY%" -m ala serve%ARGS%
exit /b %ERRORLEVEL%

:find_python
for %%P in (python py) do (
  for /f "delims=" %%X in ('%%P -c "import sys; print(sys.executable) if sys.version_info >= (3, 12) else None" 2^>nul') do (
    if not "%%X"=="None" (
      set "PYTHON=%%X"
      exit /b 0
    )
  )
)
echo [ala] Python 3.12 or newer was not found. Install it from https://www.python.org/downloads/
echo [ala] and tick "Add python.exe to PATH", then run start.bat again.
exit /b 1

:fail
echo.
echo [ala] Setup failed - see the messages above.
pause
exit /b 1
