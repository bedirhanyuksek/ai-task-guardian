@echo off
setlocal DisableDelayedExpansion
python -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto python
py -3 -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto launcher
echo Guardian needs Python 3.11 or newer. Install it from https://www.python.org/downloads/windows/ and reopen PowerShell. 1>&2
exit /b 1

:python
python -X utf8 "%~dp0guardian.py" %*
exit /b %errorlevel%

:launcher
py -3 -X utf8 "%~dp0guardian.py" %*
exit /b %errorlevel%
