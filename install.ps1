# OpenAgri installer for Windows (on Linux and macOS: install.sh).
#
# In PowerShell, in this folder:
#     powershell -ExecutionPolicy Bypass -File install.ps1             check this machine, then ask the setup questions
#     powershell -ExecutionPolicy Bypass -File install.ps1 -Defaults   check this machine, then set up without questions
# ("-ExecutionPolicy Bypass" applies to this one run only: by default Windows runs no downloaded scripts.)
#
# It checks Docker first, then Python, and installs nothing itself: when something is missing it says how to
# install it and stops; when Docker Desktop is installed but not running, it offers to start it. When all is
# there it starts  py openagri.py setup , which checks the rest (processor, memory, ports, domain names).
# Afterwards use  py openagri.py <command> .
param([switch]$Defaults)

Set-Location -LiteralPath $PSScriptRoot
$script:problems = 0
function Ok($text)      { Write-Host ("  {0,-8} {1}" -f "ok", $text) }
function Problem($text) { Write-Host ("  {0,-8} {1}" -f "PROBLEM", $text); $script:problems++ }
function Hint($text)    { Write-Host ("  {0,-8} {1}" -f "", $text) }

# Docker Desktop is installed but not running: offer to start it, then wait until it answers (at most 3 minutes).
# Only when someone can answer (a console window, input not redirected).
function Start-DockerDesktop {
    $exe = [IO.Path]::Combine($env:ProgramFiles, "Docker", "Docker", "Docker Desktop.exe")
    if (-not $env:ProgramFiles -or -not (Test-Path -LiteralPath $exe)) { return $false }
    if ([Console]::IsInputRedirected) { return $false }
    $answer = Read-Host ("  {0,-8} {1}" -f "", "Docker is not running. Start Docker Desktop now? [Y/n]")
    if ($answer -and $answer -notmatch '^[Yy]') { return $false }
    try {
        Start-Process -FilePath $exe -ErrorAction Stop
    } catch {
        Hint "Docker Desktop didn't start: $($_.Exception.Message)"
        return $false
    }
    $waiting = "Waiting for Docker (at most 3 minutes; if Docker Desktop asks something, answer it there) "
    Write-Host -NoNewline ("  {0,-8} {1}" -f "", $waiting)
    for ($waited = 0; $waited -lt 180; $waited += 5) {
        $reply = (& docker info 2>&1 | Out-String)
        if ($LASTEXITCODE -eq 0) { Write-Host " started"; return $true }
        if ($reply -match "denied") { Write-Host ""; return $true }   # running; the check below says the rest
        Write-Host -NoNewline "."
        Start-Sleep -Seconds 5
    }
    Write-Host ""
    Hint "Docker didn't answer within 3 minutes."
    return $false
}

Write-Host "OpenAgri installer"
Write-Host ""
Write-Host "Checking this machine:"

# 1. A 64-bit Windows: the images exist for 64-bit Intel/AMD and 64-bit ARM only.
if (-not [Environment]::Is64BitOperatingSystem) {
    Problem "This is a 32-bit Windows; OpenAgri needs a 64-bit one"
}

# 2. Docker Desktop, its compose plugin (version 2 or newer), and a running engine with Linux containers.
# A window opened before Docker Desktop was installed (or before signing out and in since) doesn't find the docker
# command yet. Then it is used from Docker Desktop's folder for this run; the setup started below inherits that.
$dockerBin = $null
if ($env:ProgramFiles) { $dockerBin = [IO.Path]::Combine($env:ProgramFiles, "Docker", "Docker", "resources", "bin") }
$dockerFromFolder = $false
if (-not (Get-Command docker -ErrorAction SilentlyContinue) -and $dockerBin -and
        (Test-Path -LiteralPath (Join-Path $dockerBin "docker.exe"))) {
    $env:Path = "$dockerBin;$env:Path"
    $dockerFromFolder = $true
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Problem "Docker not found"
    Hint "Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/"
    Hint "(it needs WSL 2; if Docker Desktop asks for it, run: wsl --install)"
    Hint "Just installed it? Close this window, open a new one (or sign out and in), and run install.ps1 again."
} else {
    $version = "$(& docker --version 2>$null)" -replace '^Docker version ([^,]+).*$', '$1'
    Ok "Docker $version"
    if ($dockerFromFolder) {
        Hint "Docker Desktop is installed, but this window doesn't find it yet; it is used from its folder"
        Hint "for this run. Before using  py openagri.py  later, open a new window (or sign out and in)."
    }

    $compose = "$(& docker compose version --short 2>$null)".Trim() -replace '^v', ''
    if ($compose -match '^(\d+)\.' -and [int]$Matches[1] -ge 2) {
        Ok "Docker Compose $compose"
    } else {
        Problem "Docker's compose plugin (docker compose, version 2 or newer) not found"
        Hint "It comes with Docker Desktop: update Docker Desktop."
    }

    $output = (& docker info 2>&1 | Out-String)
    $running = ($LASTEXITCODE -eq 0)
    if (-not $running -and $output -notmatch "denied" -and (Start-DockerDesktop)) {
        $output = (& docker info 2>&1 | Out-String)
        $running = ($LASTEXITCODE -eq 0)
    }
    if ($running) {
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
$code = $LASTEXITCODE
if ($dockerFromFolder) {
    Write-Host ""
    Write-Host "This window doesn't find Docker by itself yet: open a new window (or sign out and in) before using"
    Write-Host "py openagri.py ."
}
exit $code
