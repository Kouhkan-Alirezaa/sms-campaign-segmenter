$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $python = @("py", "-3.12")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $python = @("python")
} else {
    throw "Python 3.12 was not found. Use the Windows CI build or install Python for the current user."
}

function Invoke-Python([string[]]$Arguments) {
    if ($python.Count -eq 2) {
        & $python[0] $python[1] @Arguments
    } else {
        & $python[0] @Arguments
    }
    if ($LASTEXITCODE -ne 0) { throw "Python command failed." }
}

Invoke-Python @("-m", "venv", ".build-venv")
& ".\.build-venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.build-venv\Scripts\python.exe" -m pip install -r requirements-build.txt
$env:PYTHONPATH = "src"
& ".\.build-venv\Scripts\python.exe" -m unittest discover -v
& ".\.build-venv\Scripts\python.exe" scripts\create_icon.py
& ".\.build-venv\Scripts\pyinstaller.exe" --noconfirm --clean SMSCampaignSegmenter.spec

New-Item -ItemType Directory -Path release -Force | Out-Null
$archive = "release\SmsCampaignSegmenter-win-x64-v1.0.0.zip"
Compress-Archive -Path @(
    "dist\SmsCampaignSegmenter.exe",
    "README.md",
    "docs\USER_GUIDE_FA.md",
    "docs\DEPLOYMENT_FA.md"
) -DestinationPath $archive -Force
Get-FileHash "dist\SmsCampaignSegmenter.exe" -Algorithm SHA256 |
    Format-List | Out-File "release\SmsCampaignSegmenter-win-x64-v1.0.0.sha256.txt" -Encoding utf8
Write-Host "Build completed: $archive"

