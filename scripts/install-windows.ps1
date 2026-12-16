# Friday one-command setup for Windows.
#
# Run from the Friday-Hub folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
#
# It makes a private Python environment (.venv), installs Friday with voice,
# browser and Google Calendar support, downloads the speech model and the
# browser, tests your microphone and speakers, and starts Friday at log-on.
# Safe to run again: it only adds what is missing.

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

function Find-Python {
    foreach ($cmd in @("py -3.13", "py -3.12", "py -3.11", "py -3.10", "python")) {
        $parts = $cmd.Split(" ")
        try {
            $ver = & $parts[0] $parts[1..($parts.Length - 1)] -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
            if ($ver -eq "True") { return $parts }
        } catch { }
    }
    return $null
}

Write-Host "Friday setup" -ForegroundColor Cyan
$python = Find-Python
if (-not $python) {
    Write-Host "Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ (tick 'Add to PATH'), then run this again." -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating the .venv environment..."
    & $python[0] $python[1..($python.Length - 1)] -m venv .venv
}
$venvPy = Join-Path $repo ".venv\Scripts\python.exe"

Write-Host "Installing Friday with voice, browser, screen control and Google Calendar support (a few minutes the first time)..."
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -e ".[voice,browser,google,screen]" --quiet
if ($LASTEXITCODE -ne 0) { Write-Host "pip install failed; see the messages above." -ForegroundColor Red; exit 1 }

# Put `friday` on PATH for new terminals (user PATH only, no admin needed).
$scripts = Join-Path $repo ".venv\Scripts"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not ($userPath -split ";" | Where-Object { $_ -eq $scripts })) {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$scripts", "User")
    Write-Host "Added $scripts to your PATH (open a new terminal to use 'friday')."
}

& $venvPy -m friday setup --skip-install @args
exit $LASTEXITCODE
