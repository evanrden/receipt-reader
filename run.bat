@echo off
rem Starts Receipt Reader and opens it in the browser. Close this window to stop it.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo First run: setting up Python packages...
    python -m venv .venv || goto :error
    .venv\Scripts\python -m pip install -q -r requirements.txt || goto :error
)
.venv\Scripts\python -m receipt_reader
goto :eof
:error
echo Setup failed. Is Python 3.10 or newer installed?
pause
