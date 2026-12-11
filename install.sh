#!/bin/sh
# OpenAgri installer for Linux and macOS (on Windows: install.ps1).
#
#   ./install.sh              check this machine, then ask the setup questions
#   ./install.sh --defaults   check this machine, then set up without questions
#
# It checks Docker first, then Python, and installs nothing itself: when something is missing it says how to
# install it on this system and stops; when Docker is installed but not running, it offers to start it. When all
# is there it starts  python3 openagri.py setup , which checks the rest (processor, memory, disk, ports, domain
# names). Afterwards use  python3 openagri.py <command> .

cd "$(dirname "$0")" || exit 1

problems=0
ok()      { printf '  %-8s %s\n' ok "$1"; }
warning() { printf '  %-8s %s\n' WARNING "$1"; }
problem() { printf '  %-8s %s\n' PROBLEM "$1"; problems=$((problems + 1)); }
hint()    { printf '  %-8s %s\n' '' "$1"; }

# Which system this is, for the install steps shown below.
system=other
case $(uname -s) in
    Darwin) system=mac ;;
    Linux)
        ids=$( (. /etc/os-release 2>/dev/null && printf '%s %s' "${ID:-}" "${ID_LIKE:-}") )
        case " $ids " in
            *" ubuntu "*) system=ubuntu ;;                 # also Kubuntu, Linux Mint, Pop!_OS
            *" debian "*|*" raspbian "*) system=debian ;;  # also Raspberry Pi OS
            *" rhel "*|*" centos "*|*" rocky "*|*" almalinux "*) system=rhel ;;
            *" fedora "*) system=fedora ;;
            *) system=linux ;;
        esac ;;
esac

docker_help() {
    case $system in
        mac) hint "Install Docker Desktop: https://docs.docker.com/desktop/setup/install/mac-install/" ;;
        ubuntu|debian|fedora|rhel) hint "Install Docker Engine: https://docs.docker.com/engine/install/$system/" ;;
        *) hint "Install Docker Engine: https://docs.docker.com/engine/install/" ;;
    esac
    [ "$system" = mac ] || hint "Then let your account use it: sudo usermod -aG docker \$USER  (sign out and in again afterwards)"
}

compose_help() {
    case $system in
        mac) hint "It comes with Docker Desktop: update Docker Desktop." ;;
        ubuntu) hint "Install it: sudo apt install docker-compose-plugin  (docker-compose-v2 if Docker came from Ubuntu's own packages)" ;;
        debian) hint "Install it: sudo apt install docker-compose-plugin" ;;
        fedora|rhel) hint "Install it: sudo dnf install docker-compose-plugin" ;;
        *) hint "Install it: https://docs.docker.com/compose/install/linux/" ;;
    esac
}

python_help() {
    case $system in
        mac) hint "Install it: xcode-select --install   (or from https://www.python.org/downloads/macos/)" ;;
        ubuntu|debian) hint "Install it: sudo apt install python3" ;;
        fedora|rhel) hint "Install it: sudo dnf install python3" ;;
        *) hint "Install Python 3.8 or newer with this system's package manager, or from https://www.python.org/downloads/" ;;
    esac
}

# Docker is installed but not running: offer to start it, then wait until it answers (at most 3 minutes).
# Only when someone can answer (a terminal), and only where the command is known: Docker Desktop on a Mac;
# on Linux the docker service, when the docker command uses its usual address. $1: what Docker said.
start_docker() {
    [ -t 0 ] && [ -t 1 ] || return 1
    note=
    case $system in
        mac) how="open -a Docker"; note="; if Docker Desktop asks something, answer it there" ;;
        *)
            case $1 in *"unix:///var/run/docker.sock"*|*"unix:///run/docker.sock"*) ;; *) return 1 ;; esac
            command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1 || return 1
            if [ "$(id -u)" = 0 ]; then
                how="systemctl start docker"
            elif command -v sudo >/dev/null 2>&1; then
                how="sudo systemctl start docker"
            else
                return 1
            fi ;;
    esac
    printf '  %-8s %s' '' "Docker is not running. Start it now ($how)? [Y/n] "
    read -r answer || { printf '\n'; return 1; }
    case $answer in ''|[Yy]*) ;; *) return 1 ;; esac
    $how || return 1
    printf '  %-8s %s' '' "Waiting for Docker (at most 3 minutes$note) "
    waited=0
    while [ "$waited" -lt 180 ]; do
        if reply=$(docker info 2>&1); then
            printf ' started\n'
            return 0
        fi
        case $reply in *"ermission denied"*) printf '\n'; return 0 ;; esac   # running; the check below says the rest
        printf '.'
        sleep 5
        waited=$((waited + 5))
    done
    printf '\n'
    hint "Docker didn't answer within 3 minutes."
    return 1
}

printf 'OpenAgri installer\n\nChecking this machine:\n'

# 1. A 64-bit system: the images exist for 64-bit Intel/AMD and 64-bit ARM only.
if [ "$(getconf LONG_BIT 2>/dev/null)" = 32 ]; then
    problem "This is a 32-bit system ($(uname -m)); OpenAgri needs a 64-bit one"
    hint "On a Raspberry Pi (3, 4 or 5): install the 64-bit Raspberry Pi OS."
fi

# 2. Docker, its compose plugin (version 2 or newer), and a running Docker this account may use.
if ! command -v docker >/dev/null 2>&1; then
    problem "Docker not found"
    docker_help
else
    version=$(docker --version 2>/dev/null)
    case $version in
        *[Pp]odman*) warning "\"docker\" is Podman here ($version); OpenAgri is tested with Docker only" ;;
        *) version=${version#Docker version }; ok "Docker ${version%%,*}" ;;
    esac

    compose=$(docker compose version --short 2>/dev/null)
    compose=${compose#v}
    case $compose in
        [2-9].*|[1-9][0-9]*.*) ok "Docker Compose $compose" ;;
        '') problem "Docker's compose plugin (docker compose) not found"
            command -v docker-compose >/dev/null 2>&1 && hint "The old separate docker-compose program is not enough."
            compose_help ;;
        *) problem "Docker Compose $compose is too old; version 2 or newer is needed"; compose_help ;;
    esac

    output=$(docker info 2>&1); status=$?
    case $status:$output in
        0:*|*"ermission denied"*) ;;
        *) if start_docker "$output"; then output=$(docker info 2>&1); status=$?; fi ;;
    esac
    if [ "$status" = 0 ]; then
        ok "Docker is running and this account may use it"
    else
        case $output in
            *"ermission denied"*)
                problem "This account may not use Docker"
                hint "sudo usermod -aG docker \$USER   then sign out and in again" ;;
            *)
                problem "Docker is installed but not running"
                if [ "$system" = mac ]; then
                    hint "Start Docker Desktop and wait until it shows that the engine is running."
                elif case $output in *"/.docker/desktop/"*) true ;; *) false ;; esac; then
                    hint "Start Docker Desktop and wait until it shows that the engine is running."
                else
                    hint "sudo systemctl start docker   (to start it with the machine as well: sudo systemctl enable docker)"
                fi ;;
        esac
        said=$(printf '%s\n' "$output" | grep -iE -m 1 'permission denied|connect|error')
        [ -n "$said" ] && hint "(Docker said: $said)"
    fi
fi

# 3. Python 3.8 or newer, for openagri.py.
if pyversion=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null); then
    if python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
        ok "Python $pyversion"
    else
        problem "Python $pyversion is too old; 3.8 or newer is needed"
        hint "Install a newer one (this system's packages, or https://www.python.org/downloads/), then either make it"
        hint "the python3 command or run the setup with it directly, e.g.  python3.12 openagri.py setup"
    fi
else
    problem "Python 3 not found"
    python_help
fi

if [ "$problems" -gt 0 ]; then
    printf '\nInstall or start what is missing (see above), then run ./install.sh again.\n'
    exit 1
fi

export OPENAGRI_FROM_INSTALLER=1   # openagri.py then doesn't repeat the lines above
exec python3 openagri.py setup "$@"
