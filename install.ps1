# OpenAgri installer for Windows (on Linux and macOS: install.sh).
#
# In PowerShell, in this folder:
#     powershell -ExecutionPolicy Bypass -File install.ps1             check this machine, then ask the setup questions
#     powershell -ExecutionPolicy Bypass -File install.ps1 -Defaults   check this machine, then set up without questions
# ("-ExecutionPolicy Bypass" applies to this one run only: by default Windows runs no downloaded scripts.)
#
# It checks Docker first, then Python, and installs nothing itself: when something is missing it says how to
# install it and stops. When all is there it starts  py openagri.py setup , which checks the rest (processor,
# memory, ports, domain names). Afterwards use  py openagri.py <command> .
param([switch]$Defaults)

Set-Location -LiteralPath $PSScriptRoot
$script:problems = 0
function Ok($text)      { Write-Host ("  {0,-8} {1}" -f "ok", $text) }
function Problem($text) { Write-Host ("  {0,-8} {1}" -f "PROBLEM", $text); $script:problems++ }
function Hint($text)    { Write-Host ("  {0,-8} {1}" -f "", $text) }

Write-Host "OpenAgri installer"
Write-Host ""
Write-Host "Checking this machine:"

# 1. A 64-bit Windows: the images exist for 64-bit Intel/AMD and 64-bit ARM only.
if (-not [Environment]::Is64BitOperatingSystem) {
    Problem "This is a 32-bit Windows; OpenAgri needs a 64-bit one"
}

# 2. Docker Desktop, its compose plugin (version 2 or newer), and a running engine with Linux containers.
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Problem "Docker not found"
    Hint "Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/"
    Hint "(it needs WSL 2; if Docker Desktop asks for it, run: wsl --install)"
} else {
    $version = "$(& docker --version 2>$null)" -replace '^Docker version ([^,]+).*$', '$1'
    Ok "Docker $version"

    $compose = "$(& docker compose version --short 2>$null)".Trim() -replace '^v', ''
    if ($compose -match '^(\d+)\.' -and [int]$Matches[1] -ge 2) {
        Ok "Docker Compose $compose"
    } else {
        Problem "Docker's compose plugin (docker compose, version 2 or newer) not found"
        Hint "It comes with Docker Desktop: update Docker Desktop."
    }

    $output = (& docker info 2>&1 | Out-String)
    if ($LASTEXITCODE -eq 0) {
        $engine = "$(& docker version --format '{{.Server.Os}}' 2>$null)".Trim()
        if ($engine -eq "windows") {
            Problem "Docker Desktop runs Windows containers; OpenAgri's are Linux containers"
            Hint "Right-click the Docker icon (by the clock) and choose 'Switch to Linux containers...'."
        } else {
            Ok "Docker is running and this account may use it"
        }
    } elseif ($output -match "denied") {
        Problem "This account may not use Docker"
        Hint "As administrator: net localgroup docker-users $env:USERNAME /add   then sign out and in again"
    } else {
        Problem "Docker is installed but not running"
        Hint "Start Docker Desktop and wait until it shows that the engine is running."
    }
}

# 3. Python 3.8 or newer, for openagri.py. The "py" launcher first: "python" may be the Microsoft Store's placeholder.
$python = $null
$pyversion = $null
foreach ($candidate in @("py -3", "python", "python3")) {
    $parts = $candidate -split " "
    if (-not (Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
    $rest = @($parts | Select-Object -Skip 1)
    $found = "$(& $parts[0] @rest -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null)".Trim()
    if ($LASTEXITCODE -eq 0 -and $found) { $python = $parts; $pyversion = $found; break }
}
if (-not $python) {
    Problem "Python 3 not found"
    Hint "Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH'),"
    Hint "or in a terminal: winget install Python.Python.3.12"
} else {
    $rest = @($python | Select-Object -Skip 1)
    & $python[0] @rest -c "import sys; sys.exit(sys.version_info < (3, 8))" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Ok "Python $pyversion"
    } else {
        Problem "Python $pyversion is too old; 3.8 or newer is needed"
        Hint "Install a newer one from https://www.python.org/downloads/windows/"
    }
}

if ($script:problems -gt 0) {
    Write-Host ""
    Write-Host "Install or start what is missing (see above), then run install.ps1 again."
    exit 1
}

$env:OPENAGRI_FROM_INSTALLER = "1"   # openagri.py then doesn't repeat the lines above
$setup = @("openagri.py", "setup")
if ($Defaults) { $setup += "--defaults" }
$rest = @($python | Select-Object -Skip 1)
& $python[0] @rest @setup
exit $LASTEXITCODE
