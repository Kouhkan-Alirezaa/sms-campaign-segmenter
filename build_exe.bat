@echo off
setlocal EnableExtensions
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  set "PYTHON_CMD=py -3.12"
) else (
  where python >nul 2>nul
  if not %errorlevel%==0 (
    echo Python 3.12 was not found. Use the CI build or install Python for the current user.
    exit /b 1
  )
  set "PYTHON_CMD=python"
)

%PYTHON_CMD% -m venv .build-venv
if not %errorlevel%==0 exit /b %errorlevel%

call .build-venv\Scripts\activate.bat
python -m pip install --upgrade pip
if not %errorlevel%==0 exit /b %errorlevel%
python -m pip install -r requirements-build.txt
if not %errorlevel%==0 exit /b %errorlevel%

set "PYTHONPATH=src"
python -m unittest discover -v
if not %errorlevel%==0 exit /b %errorlevel%
python scripts\create_icon.py
if not %errorlevel%==0 exit /b %errorlevel%
pyinstaller --noconfirm --clean SMSCampaignSegmenter.spec
if not %errorlevel%==0 exit /b %errorlevel%

if not exist release mkdir release
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\SmsCampaignSegmenter.exe','README.md','docs\USER_GUIDE_FA.md','docs\DEPLOYMENT_FA.md' -DestinationPath 'release\SmsCampaignSegmenter-win-x64-v1.0.0.zip' -Force"
if not %errorlevel%==0 exit /b %errorlevel%
certutil -hashfile dist\SmsCampaignSegmenter.exe SHA256 > release\SmsCampaignSegmenter-win-x64-v1.0.0.sha256.txt

echo.
echo Build completed:
echo   dist\SmsCampaignSegmenter.exe
echo   release\SmsCampaignSegmenter-win-x64-v1.0.0.zip
endlocal

