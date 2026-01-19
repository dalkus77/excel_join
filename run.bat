@echo off
setlocal

REM Use Python 3.12 from c:\python312 as requested
set PYTHON_EXE=c:\python312\python.exe

if not exist "%PYTHON_EXE%" (
  echo [ERROR] Python not found at "%PYTHON_EXE%"
  echo Please install Python 3.12 to c:\python312 or update run.bat.
  exit /b 1
)

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [INFO] Creating venv...
  "%PYTHON_EXE%" -m venv .venv
)

echo [INFO] Activating venv...
call ".venv\Scripts\activate.bat"

echo [INFO] Upgrading pip...
python -m pip install --upgrade pip

echo [INFO] Installing requirements...
python -m pip install -r requirements.txt

echo [INFO] Starting server on port 5130...
python -m uvicorn backend.main:app --host 127.0.0.1 --port 5130

endlocal
