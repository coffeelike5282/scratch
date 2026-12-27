param(
    [switch]$InstallPyInstaller
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectDir

$PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$PipExe = Join-Path $ProjectDir ".venv\Scripts\pip.exe"

if (-not (Test-Path $PythonExe)) {
    throw "가상환경 Python을 찾을 수 없습니다: $PythonExe"
}

& $PythonExe -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    if ($InstallPyInstaller) {
        Write-Host "PyInstaller 설치 중..." -ForegroundColor Cyan
        & $PipExe install pyinstaller
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller 설치 실패" }
    } else {
        Write-Host "PyInstaller가 설치되어 있지 않습니다. 다음 명령으로 실행하세요:" -ForegroundColor Yellow
        Write-Host "  .\build_release.ps1 -InstallPyInstaller" -ForegroundColor White
        exit 1
    }
}

$Version = & $PythonExe -c "import src; print(src.__version__)"
if (-not $Version) { $Version = "1.1.0" }

Write-Host "[1/3] Windows 멀티 해상도 아이콘 생성 중..." -ForegroundColor Cyan
& $PythonExe "scripts\generate_icon.py"
if ($LASTEXITCODE -ne 0) { throw "아이콘 생성 실패" }

Write-Host "[2/3] PyInstaller 포터블 빌드 실행 중 (v$Version)..." -ForegroundColor Cyan
& $PythonExe -m PyInstaller --clean --noconfirm "dalbit_voice.spec"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 빌드 실패" }

$DistFolder = Join-Path $ProjectDir "dist\DalbitVoice"
$ZipPath = Join-Path $ProjectDir "dist\DalbitVoice-v$Version-win64.zip"
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }

Write-Host "[3/3] 포터블 배포 ZIP 생성 중: $ZipPath" -ForegroundColor Cyan
Compress-Archive -Path "$DistFolder\*" -DestinationPath $ZipPath -Force

Write-Host "배포 패키지 생성 완료! -> $ZipPath" -ForegroundColor Green
