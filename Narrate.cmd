@echo off
setlocal
set "NARRATE_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%NARRATE_PY%" (
  echo Python environment missing. See README.md for setup.
  exit /b 2
)
"%NARRATE_PY%" -X utf8 "%~dp0scripts\narrate.py" %*
exit /b %ERRORLEVEL%
