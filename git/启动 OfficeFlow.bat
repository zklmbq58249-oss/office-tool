@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py" %*
    exit /b 0
)

where pythonw.exe >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw.exe "%~dp0app.py" %*
    exit /b 0
)

where python.exe >nul 2>nul
if %errorlevel%==0 (
    python.exe "%~dp0app.py" %*
    exit /b %errorlevel%
)

echo 未检测到 Python，请先安装 Python 3.9 或更高版本。
pause
exit /b 1
