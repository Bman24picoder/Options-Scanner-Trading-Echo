$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    if (-not (Test-Path .venv\Scripts\python.exe)) {
        py -3.13 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.13 environment.' }
    }
    $Python = (Resolve-Path .venv\Scripts\python.exe).Path
    & $Python -m pip install -r requirements.txt 'pyinstaller>=6.12,<7'
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    & $Python -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
    & $Python -m PyInstaller --noconfirm --clean --onefile --windowed --name TradingEcho `
        --add-data '.env.example:.' --collect-submodules webull --copy-metadata webull-openapi-python-sdk desktop_app.py
    if ($LASTEXITCODE -ne 0) { throw 'Executable build failed.' }
    Write-Host 'Built dist\TradingEcho.exe'
}
finally {
    Pop-Location
}
