#!/usr/bin/env python3
"""
OpenAgri in one command.

    ./install.sh  (Windows: install.ps1)   check Docker and Python, then run setup (the way to install)
    python3 openagri.py setup              check this machine, ask a few questions, write .env, start everything
    python3 openagri.py setup --defaults   no questions: localhost, all services, generated passwords
    python3 openagri.py up -d              (and any other docker compose command: down, logs, ps, pull, ...)
    python3 openagri.py status             what runs, and the addresses to open
    python3 openagri.py check              check this machine and the settings, change nothing
    python3 openagri.py update             pull the newest images and restart what changed
    python3 openagri.py examples           add four example farms with a year of data (see examples/README.md)
    python3 openagri.py examples --remove  delete ALL farm data of the installation

The few values in .env are the only ones a deployment needs; openagri.py works out the rest (public addresses,
which compose files to use, which services are on) and passes it to docker compose. Everything else has a
default inside the services and can still be changed by adding a line to .env (see README.md).

Needs Python 3.8+ and Docker with the compose plugin. No other dependencies. On Windows the command is
`py openagri.py` instead of `python3 openagri.py`.
"""
import errno
import getpass
import gzip
import http.client
import ipaddress
import os
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request

if sys.version_info < (3, 8):
    sys.exit("OpenAgri needs Python 3.8 or newer; this is Python %d.%d." % sys.version_info[:2])

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = ("py" if sys.platform == "win32" else "python3") + " openagri.py"   # how to run this script, in messages
ENV_FILE = os.path.join(HERE, ".env")
OPTIONAL_SERVICES = ["weather", "pdm", "irrigation", "reporting"]
SERVICE_LABELS = {
    "weather": "Weather (forecasts, spray and drone-flight conditions)",
    "pdm": "Pest and disease (risk forecasts, degree days)",
    "irrigation": "Irrigation (crop water need, soil moisture)",
    "reporting": "Reporting (PDF reports)",
}
GENERATED_SECRETS = [
    "SERVICES_PASSWORD", "JWT_SIGNING_KEY", "GATEKEEPER_SECRET_KEY", "FARMCALENDAR_SECRET_KEY",
    "GATEKEEPER_DB_PASSWORD", "FARMCALENDAR_DB_PASSWORD", "WEATHER_DB_PASSWORD", "PDM_DB_PASSWORD",
    "IRRIGATION_DB_PASSWORD", "REPORTING_DB_PASSWORD",
]


# ----------------------------------------------------------------------------------------------- .env handling
def read_env(path=ENV_FILE):
    values = {}
    if not os.path.exists(path):
        return values
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_env(values, path=ENV_FILE):
    def line(key, comment=None):
        out = f"# {comment}\n" if comment else ""
        return out + f"{key}={values.get(key, '')}\n"

    text = (
        f"# OpenAgri deployment settings, written by `{RUN} setup`.\n"
        f"# Change a value, then run `{RUN} up -d`. Any setting of any service can be added here too;\n"
        "# README.md lists the common ones. Keep this file private: it holds passwords.\n\n"
        + line("DOMAIN", "Public domain name, e.g. farm.example.org (the GateKeeper then lives at gk.farm.example.org). Empty: this machine only.")
        + line("LETSENCRYPT_EMAIL", "Only with a domain: the address Let's Encrypt writes to about certificates.")
        + line("DASHBOARD", "true: run the User Dashboard (the web application). false: an API-only installation.")
        + line("SERVICES", "Optional services to run, comma-separated: weather, pdm, irrigation, reporting. 'all' or 'none'.")
        + "\n"
        + line("ADMIN_USERNAME", "The first account, with full rights (sign in to the dashboard with it).")
        + line("ADMIN_EMAIL")
        + line("ADMIN_PASSWORD")
        + "\n"
        + line("ALLOW_REGISTRATION", "true: anyone who can open the dashboard may create an account. false: only the admin creates accounts.")
        + line("EVALUATION_NOTICE", "true: show the 'evaluation service' notice and privacy page (for a demo installation).")
        + line("OPENWEATHERMAP_API_KEY", "Optional, for the weather service's current-weather data (https://openweathermap.org/api).")
        + line("MAPBOX_TOKEN", "Optional, for satellite pictures of parcels (public token from https://www.mapbox.com/).")
        + line("IMAGE_TAG", "Version of the OpenAgri images to run; 'latest' is the newest release.")
        + line("DASHBOARD_PORT", "Localhost mode only: ports on this machine for the dashboard and the GateKeeper.")
        + line("GATEKEEPER_PORT")
        + "\n# Generated secrets. Changing a database password after the first start also needs the database changed.\n"
        + "".join(line(k) for k in GENERATED_SECRETS)
    )
    written = {entry.split("=", 1)[0] for entry in text.splitlines() if entry and not entry.startswith("#")}
    others = other_lines(path, written)
    if others:
        text += "\n" + OTHER_SETTINGS + "\n" + "\n".join(others) + "\n"
    with open(path, "w", newline="\n") as f:
        f.write(text)
    os.chmod(path, 0o600)   # on Windows this only clears "read-only"; the file keeps the folder's permissions


OTHER_SETTINGS = "# Other settings, added by hand: setup keeps them (README.md lists the common ones)."


def other_lines(path, written):
    """The lines of an existing .env that setup doesn't write itself, unchanged, with the comment lines just above them."""
    if not os.path.exists(path):
        return []
    kept, comments = [], []
    with open(path) as f:
        for raw in f:
            entry = raw.rstrip("\r\n")
            stripped = entry.strip()
            if stripped.startswith("#"):
                if stripped != OTHER_SETTINGS:
                    comments.append(entry)
            elif "=" in stripped and stripped.split("=", 1)[0].strip() not in written:
                kept += comments + [entry]
                comments = []
            else:
                comments = []
    return kept


def generate(length=32):
    alphabet = string.ascii_letters + string.digits   # safe inside database URLs
    return "".join(secrets.choice(alphabet) for _ in range(length))


# ----------------------------------------------------------------------------------------------- derived values
def selected_services(values):
    raw = values.get("SERVICES", "all").strip().lower()
    if raw in ("", "all"):
        return list(OPTIONAL_SERVICES)
    if raw == "none":
        return []
    chosen = [s.strip() for s in raw.split(",") if s.strip()]
    unknown = [s for s in chosen if s not in OPTIONAL_SERVICES]
    if unknown:
        sys.exit(f"Unknown service(s) in SERVICES: {', '.join(unknown)}. Known: {', '.join(OPTIONAL_SERVICES)}.")
    return chosen


def dashboard_wanted(values):
    return values.get("DASHBOARD", "true").strip().lower() != "false"


def derived_environment(values):
    """What docker compose needs beyond .env: public addresses, mode, profiles."""
    env = dict(os.environ)
    domain = values.get("DOMAIN", "").strip().lower()
    if domain:
        dashboard = f"https://{domain}/"
        gatekeeper = f"https://gk.{domain}/"
        env["GATEKEEPER_ALLOWED_HOSTS"] = f"gatekeeper,farmcalendar,weathersrv,.{domain}"
        env["TRUSTED_PROXY_COUNT"] = "1"
    else:
        dashboard = f"http://localhost:{values.get('DASHBOARD_PORT') or 8007}/"
        gatekeeper = f"http://localhost:{values.get('GATEKEEPER_PORT') or 8001}/"
        env["TRUSTED_PROXY_COUNT"] = "0"
    env["PUBLIC_DASHBOARD_URL"] = dashboard
    env["PUBLIC_GATEKEEPER_URL"] = gatekeeper
    env["DISABLE_SIGN_UP"] = "false" if values.get("ALLOW_REGISTRATION", "true").lower() == "true" else "true"
    env["COMPOSE_PROFILES"] = ",".join((["dashboard"] if dashboard_wanted(values) else []) + selected_services(values))
    env["COMPOSE_PROJECT_NAME"] = env.get("COMPOSE_PROJECT_NAME", "openagri")
    return env


def compose_files(values):
    mode = "compose.https.yml" if values.get("DOMAIN", "").strip() else "compose.localhost.yml"
    return [os.path.join(HERE, "docker-compose.yml"), os.path.join(HERE, mode)]


def compose(args, values, check=True, capture=False):
    cmd = ["docker", "compose"]
    for f in compose_files(values):
        cmd += ["-f", f]
    cmd += args
    return subprocess.run(cmd, cwd=HERE, env=derived_environment(values), check=check,
                          capture_output=capture, text=capture)


# ----------------------------------------------------------------------------------------------- setup
def ask(question, default="", secret=False):
    prompt = f"{question} [{default}]: " if default else f"{question}: "
    answer = getpass.getpass(prompt) if secret else input(prompt)
    answer = answer.strip()
    return answer if answer else default


def yes_no(question, default=True):
    answer = ask(question + (" (Y/n)" if default else " (y/N)"), "")
    if not answer:
        return default
    return answer.lower().startswith("y")


def installation_started(values):
    """True when this installation has started before: its GateKeeper database exists."""
    project = derived_environment(values)["COMPOSE_PROJECT_NAME"]
    return docker_cmd("volume", "inspect", f"{project}_gatekeeper_db_data").returncode == 0


def setup(use_defaults):
    if os.environ.get("OPENAGRI_FROM_INSTALLER") != "1":   # install.sh / install.ps1 printed this heading already
        print("Checking this machine:")
    if not check_system():
        sys.exit("\nFix the problems above, then run setup again.")
    existing = read_env()
    if existing and not use_defaults:
        print("There is already a .env file; its values are offered as defaults below.")
    values = dict(existing)
    for key in GENERATED_SECRETS:
        values.setdefault(key, generate())
    values.setdefault("IMAGE_TAG", "latest")
    values.setdefault("DASHBOARD_PORT", "8007")
    values.setdefault("GATEKEEPER_PORT", "8001")

    if use_defaults:
        values.setdefault("DOMAIN", "")
        values.setdefault("DASHBOARD", "true")
        values.setdefault("SERVICES", "all")
        values.setdefault("ADMIN_USERNAME", "admin")
        values.setdefault("ADMIN_EMAIL", "")
        values.setdefault("ADMIN_PASSWORD", generate(16))
        values.setdefault("ALLOW_REGISTRATION", "true")
        values.setdefault("EVALUATION_NOTICE", "false")
        values.setdefault("OPENWEATHERMAP_API_KEY", "")
        values.setdefault("MAPBOX_TOKEN", "")
    else:
        print("\nOpenAgri setup. Press Enter to accept a default.\n")
        values["DOMAIN"] = ask("1. Domain name for this installation (empty: run on this machine only)", values.get("DOMAIN", ""))
        if values["DOMAIN"]:
            values["LETSENCRYPT_EMAIL"] = ask("   E-mail address for the Let's Encrypt certificates", values.get("LETSENCRYPT_EMAIL", ""))
            while not values["LETSENCRYPT_EMAIL"]:
                values["LETSENCRYPT_EMAIL"] = ask("   An e-mail address is needed for certificates")
        else:
            values["LETSENCRYPT_EMAIL"] = ""
        values["DASHBOARD"] = "true" if yes_no("2. Run the User Dashboard (the web application)? No means an API-only installation", dashboard_wanted(values)) else "false"
        print("   Optional services:")
        chosen = []
        for key in OPTIONAL_SERVICES:
            default_on = key in selected_services(values) if values.get("SERVICES") else True
            if yes_no(f"   {SERVICE_LABELS[key]}", default_on):
                chosen.append(key)
        values["SERVICES"] = ",".join(chosen) if chosen else "none"
        if installation_started(values):
            # The GateKeeper creates the first account from these settings once; answers given now would change
            # only .env (a new name would even make a second account), so they are not asked again.
            gatekeeper = derived_environment(values)["PUBLIC_GATEKEEPER_URL"]
            print(f"3-4. The first account, {values.get('ADMIN_USERNAME', 'admin')}, stays as it is: this installation has started before,\n"
                  "   and the GateKeeper makes that account from .env only once. To change its password, sign in at\n"
                  f"   {gatekeeper}admin/password_change/  and put the new one in .env as ADMIN_PASSWORD\n"
                  f"   ({RUN} examples signs in with it).")
        else:
            values["ADMIN_USERNAME"] = ask("3. Username of the first account (full rights)", values.get("ADMIN_USERNAME", "admin"))
            values["ADMIN_EMAIL"] = ask("   Its e-mail address (optional)", values.get("ADMIN_EMAIL", ""))
            while True:
                password = ask("4. Its password (at least 8 characters; empty: generate one)", "", secret=True)
                if not password:
                    password = values.get("ADMIN_PASSWORD") or generate(16)
                    print("   A password was generated; it is shown at the end and kept in .env.")
                    break
                if len(password) >= 8:
                    break
                print("   Too short.")
            values["ADMIN_PASSWORD"] = password
        values["ALLOW_REGISTRATION"] = "true" if yes_no("5. May people create their own accounts?", values.get("ALLOW_REGISTRATION", "true") == "true") else "false"
        values["EVALUATION_NOTICE"] = "false"
        values["OPENWEATHERMAP_API_KEY"] = ask("6. OpenWeatherMap API key (the weather service needs one; free at openweathermap.org)", values.get("OPENWEATHERMAP_API_KEY", ""))
        values["MAPBOX_TOKEN"] = ask("7. Mapbox public token (optional, for satellite pictures)", values.get("MAPBOX_TOKEN", ""))
        if (values["OPENWEATHERMAP_API_KEY"] and "weather" not in selected_services(values)
                and yes_no("   The weather service is off. Switch it on now?", True)):
            chosen = selected_services(values) + ["weather"]
            values["SERVICES"] = ",".join(s for s in OPTIONAL_SERVICES if s in chosen)

    if "weather" in selected_services(values) and not values.get("OPENWEATHERMAP_API_KEY"):
        print("\nNo OpenWeatherMap API key. The weather service can run without one, but its forecasts, spray and "
              "flight\nconditions come from OpenWeatherMap, so the dashboard would show them as unavailable until a key is added.")
        keep = False if use_defaults else yes_no("   Install the weather service anyway?", False)
        if not keep:
            remaining = [s for s in selected_services(values) if s != "weather"]
            values["SERVICES"] = ",".join(remaining) if remaining else "none"
            print(f"   Left out. To add it later, run  {RUN} setup  again and give the key (Enter keeps every other answer).")
    write_env(values)
    print(f"\nSettings written to {ENV_FILE}" + (" (readable by you only)." if sys.platform != "win32" else "."))
    print("Checking the settings:")
    if not check_settings(values):
        sys.exit("\nFix the problems above, then run setup again; your answers are kept in .env and offered as defaults.")
    print("Fetching the newest images (about 2 GB the first time)...\n")
    compose(["pull", "--quiet"], values, check=False)   # `up` alone would keep an older copy of :latest
    if not upgrade_gatekeeper_db(values):
        sys.exit(1)
    print("\nStarting OpenAgri...\n")
    result = compose(["up", "-d", "--remove-orphans"], values, check=False)
    if result.returncode != 0:
        print("\nNot everything has started yet (see above). Waiting, and starting the rest again when what it needs is ready:")
    if wait_until_ready(values):
        print_summary(values, show_password=True)
    else:
        print(f"Fix the cause (or report it), then run:  {RUN} up -d   to start the rest.")


# ----------------------------------------------------------------------------------------------- checks
# Run by setup (also when started by install.sh or install.ps1) and alone by `check`. Each line says "ok",
# "note", "WARNING" (setup goes on) or "PROBLEM" (to fix first), with how to fix it underneath.
ARCHITECTURES = {"amd64": "64-bit Intel/AMD", "arm64": "64-bit ARM"}   # the images are built for these two
DOCKER_HELP = {
    "linux": "Install Docker Engine: https://docs.docker.com/engine/install/  (./install.sh names the page for this system)",
    "darwin": "Install Docker Desktop: https://docs.docker.com/desktop/setup/install/mac-install/",
    "win32": "Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/  (it needs WSL 2)",
}
MEMORY_HELP = {
    "linux": "Or run fewer of the optional services (setup asks; SERVICES in .env).",
    "darwin": "Docker Desktop: Settings > Resources > Memory. Or run fewer of the optional services.",
    "win32": "Docker Desktop with WSL 2: memory=6GB under [wsl2] in %UserProfile%\\.wslconfig, then wsl --shutdown. "
             "Or run fewer of the optional services.",
}
WHICH_PROGRAM = {
    "linux": "To see which program: sudo ss -ltnp 'sport = :{port}'",
    "darwin": "To see which program: lsof -nP -iTCP:{port} -sTCP:LISTEN",
    "win32": "To see which program: netstat -ano | findstr :{port}  (the last number is the process ID, in Task Manager)",
}


def this_system():
    return sys.platform if sys.platform in ("win32", "darwin") else "linux"


def report(level, text, *hints):
    """Print one check line and its hints. Returns False for a problem, so callers can write good = report(...)."""
    label = {"ok": "ok", "note": "note", "warn": "WARNING", "stop": "PROBLEM"}[level]
    print(f"  {label:<8} {text}")
    for hint in hints:
        print(f"  {'':<8} {hint}")
    return level != "stop"


def run_docker(*args):
    """(output, error) of a docker command; output is None when the command failed or Docker is missing."""
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60, check=False)
    except FileNotFoundError:
        return None, "not found"
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if result.returncode != 0:
        return None, (result.stderr or result.stdout).strip()
    return result.stdout.strip(), ""


def docker_cmd(*args, timeout=120):
    """A docker command's result (text); exit code 1 with the reason when it couldn't run at all."""
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(["docker", *args], 1, "", str(e))


def compose_major(version):
    try:
        return int((version or "").strip().lstrip("v").split(".")[0])
    except ValueError:
        return 0


def docker_unreachable(system, error):
    """Why `docker` can't reach its engine, and what to do: the text and hints of a PROBLEM line."""
    said = f"(Docker said: {error.splitlines()[0]})" if error else ""
    if "permission denied" in error.lower() or "access is denied" in error.lower():
        if system == "win32":
            return ("This account may not use Docker",
                    "As administrator: net localgroup docker-users <your user name> /add , then sign out and in again", said)
        return "This account may not use Docker", "sudo usermod -aG docker $USER , then sign out and in again", said
    if system == "linux":
        return ("Docker is installed but not running",
                "sudo systemctl start docker   (to start it with the machine as well: sudo systemctl enable docker)", said)
    return "Docker is installed but not running", "Start Docker Desktop and wait until it shows that the engine is running.", said


def check_system():
    """Docker, Python, processor, memory and disk: what doesn't depend on the answers. False if something must be fixed first."""
    system = this_system()
    version, _ = run_docker("--version")
    if version is None:
        return report("stop", "Docker not found", DOCKER_HELP[system])
    compose_version, _ = run_docker("compose", "version", "--short")
    if compose_major(compose_version) < 2:
        return report("stop", "Docker's compose plugin (docker compose, version 2 or newer) not found"
                      + (f"; found {compose_version}" if compose_version else ""),
                      "Linux: https://docs.docker.com/compose/install/linux/ ; Docker Desktop includes it (update Docker Desktop).")
    server, error = run_docker("version", "--format", "{{.Server.Os}}/{{.Server.Arch}}")
    if server is None:
        return report("stop", *docker_unreachable(system, error))
    if os.environ.get("OPENAGRI_FROM_INSTALLER") != "1":   # install.sh / install.ps1 showed these already
        report("ok", f"{version.split(',')[0]}, compose {compose_version.lstrip('v')}, running and usable by this account")
        report("ok", f"Python {sys.version.split()[0]}")

    good = True
    engine_os, _, arch = server.partition("/")
    if engine_os != "linux":
        good = report("stop", f"Docker runs {engine_os.capitalize()} containers; OpenAgri's are Linux containers",
                      "Docker Desktop: right-click its icon and choose 'Switch to Linux containers'.")
    elif arch not in ARCHITECTURES:
        good = report("stop", f"Docker runs as {server}; OpenAgri's images exist for 64-bit Intel/AMD and 64-bit ARM only",
                      "On a Raspberry Pi (3, 4 or 5): install the 64-bit Raspberry Pi OS.")
    else:
        report("ok", f"Processor: {ARCHITECTURES[arch]} ({server})")

    info, _ = run_docker("info", "--format", "{{.MemTotal}}|{{.DockerRootDir}}")
    memory, _, root = (info or "").partition("|")
    if not memory.isdigit():
        report("note", "Memory available to Docker: not reported by Docker")
    elif int(memory) < 3.5 * 1024 ** 3:   # a machine with 4 GB reports a little less
        report("warn", f"Docker has {int(memory) / 1024 ** 3:.1f} GB of memory; 4 GB is advised for all the services together",
               MEMORY_HELP[system])
    else:
        report("ok", f"Memory available to Docker: {int(memory) / 1024 ** 3:.1f} GB")

    free = None
    if root and os.path.isdir(root):   # Docker Desktop keeps images inside its own disk, not on this machine's paths
        try:
            free = shutil.disk_usage(root).free / 1024 ** 3
        except OSError:
            pass
    if free is None:
        report("note", "Free disk space not checked: " + (
            f"this account can't look at {root}, where Docker keeps its images" if root and os.path.isdir(root)
            else "Docker keeps its images inside its own disk (Docker Desktop: Settings > Resources)"))
    elif free < 10:
        report("warn", f"{free:.0f} GB free where Docker keeps its images ({root}); 10 GB is advised",
               "The images take about 2 GB the first time; the data grows with use.")
    else:
        report("ok", f"Free disk where Docker keeps its images ({root}): {free:.0f} GB")
    return good


def published_ports(project):
    """Ports on this machine published by containers: ({port: name} of this installation, {port: name} of any other)."""
    output, _ = run_docker("ps", "--format", '{{.Label "com.docker.compose.project"}}\t{{.Names}}\t{{.Ports}}')
    ours, others = {}, {}
    for line in (output or "").splitlines():
        owner, name, ports = (line.split("\t") + ["", "", ""])[:3]
        for first, last in re.findall(r":(\d+)(?:-(\d+))?->", ports):
            for port in range(int(first), int(last or first) + 1):
                (ours if owner == project else others)[port] = name
    return ours, others


def port_taken(port):
    """None if the port is free on this machine; otherwise "in use" or "reserved" (Windows keeps some ranges)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform.startswith("linux"):   # still refused when something listens; only closing connections are ignored
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", port))
        return None
    except OSError as e:
        if (getattr(e, "winerror", None) or e.errno) not in (errno.EACCES, errno.EPERM, 10013):
            return "in use"
        if sys.platform == "win32":
            return "reserved"
        # below 1024 only an administrator may open a port: ask instead whether anything answers there
    finally:
        s.close()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return "in use" if probe.connect_ex(("127.0.0.1", port)) == 0 else None


def is_private(address):
    try:
        return ipaddress.ip_address(address.split("%")[0]).is_private
    except ValueError:
        return False


def check_domain(domain):
    """Both names must point at this server before Let's Encrypt is asked: failed attempts count against its limits."""
    try:
        ipaddress.ip_address(domain)
        return report("stop", f"DOMAIN={domain} is an address; certificates need a name, such as farm.example.org",
                      "Leave DOMAIN empty to run on this machine only.")
    except ValueError:
        pass
    if domain == "localhost" or domain.endswith(".localhost"):
        return report("stop", f"DOMAIN={domain} can't get certificates", "Leave DOMAIN empty to run on this machine only.")
    found, missing = {}, []
    for name in (domain, "gk." + domain):
        try:
            found[name] = {info[4][0] for info in socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)}
        except (socket.gaierror, UnicodeError):
            missing.append(name)
    if missing:
        return report("stop", f"No DNS record (yet) for {' and '.join(missing)}",
                      f"Both {domain} and gk.{domain} need a record pointing at this server's public address.",
                      "Add them, wait until they work, then run setup again.")
    if len(found) == 2:
        main, gk = found.values()
        private = sorted(a for a in main | gk if is_private(a))
        if not main & gk:
            report("warn", f"{domain} points at {', '.join(sorted(main))} but gk.{domain} at {', '.join(sorted(gk))}",
                   "Both must point at this server.")
        elif private:
            report("warn", f"{domain} points at a private address ({', '.join(private)})",
                   "Let's Encrypt must reach this server from the internet on port 80.")
        else:
            report("ok", f"{domain} and gk.{domain} both point at {', '.join(sorted(main & gk))}")
    return True


def check_settings(values):
    """The ports and, with a domain, its two names: what depends on the answers. False if something must be fixed first."""
    good = True
    domain = values.get("DOMAIN", "").strip().lower()
    wanted = {}
    if domain:
        good = check_domain(domain) and good
        wanted = {80: "web, for certificates", 443: "web"}
    else:
        for key, default, what in (("GATEKEEPER_PORT", "8001", "GateKeeper"), ("DASHBOARD_PORT", "8007", "dashboard")):
            if key == "DASHBOARD_PORT" and not dashboard_wanted(values):
                continue
            raw = values.get(key) or default
            if not raw.isdigit() or not 1 <= int(raw) <= 65535:
                good = report("stop", f"{key}={raw} in .env is not a port number (1 to 65535)")
            elif int(raw) in wanted:
                good = report("stop", f"The dashboard and the GateKeeper can't both use port {raw}",
                              "Change DASHBOARD_PORT or GATEKEEPER_PORT in .env.")
            else:
                wanted[int(raw)] = what
    change = ("OpenAgri's domain mode brings its own web server (Traefik) for ports 80 and 443: stop the other one first."
              if domain else "Stop it, or choose another port: DASHBOARD_PORT or GATEKEEPER_PORT in .env, then run setup again.")
    ours, others = published_ports(derived_environment(values)["COMPOSE_PROJECT_NAME"])
    for port, what in wanted.items():
        label = f"Port {port} ({what})"
        taken = None if port in ours or port in others else port_taken(port)
        if port in ours:
            report("ok", f"{label}: used by this OpenAgri installation already")
        elif port in others:
            good = report("stop", f"{label} is taken by the container {others[port]}", change)
        elif taken == "reserved":
            good = report("stop", f"{label} is reserved by Windows",
                          "See which: netsh interface ipv4 show excludedportrange protocol=tcp ; choose a port outside them in .env "
                          "(DASHBOARD_PORT, GATEKEEPER_PORT), then run setup again.")
        elif taken:
            good = report("stop", f"{label} is taken by another program", change,
                          WHICH_PROGRAM[this_system()].format(port=port))
        else:
            report("ok", f"{label}: free")
    check_registry(values)
    return good


def check_registry(values):
    """The AgStack Asset Registry is optional, and Farm Calendar falls back to local geo IDs without a word, so say it here."""
    url = values.get("AGSTACK_ASSET_REGISTY_API_URL", "").strip()
    if not url:
        report("note", "AgStack Asset Registry: not set up, so parcels get local geo IDs (README.md, Changing settings)")
        return
    if not (values.get("AGSTACK_USER", "").strip() and values.get("AGSTACK_PASS", "").strip()):
        report("warn", "AgStack Asset Registry: the address is set, but AGSTACK_USER or AGSTACK_PASS is empty in .env",
               "Without an account Farm Calendar gives parcels local geo IDs.")
    try:
        with urllib.request.urlopen(url, timeout=10):
            pass
        answered = True
    except urllib.error.HTTPError:
        answered = True   # any answer (401, 404, 405, ...) means the registry is there; signing in is Farm Calendar's part
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        answered = False
    if not answered:
        report("warn", f"AgStack Asset Registry at {url} doesn't answer from this machine",
               "Farm Calendar then gives parcels local geo IDs, without an error. Check the address in .env.")
    elif url.lower().startswith("http://"):
        report("warn", f"AgStack Asset Registry at {url} answers, but over plain HTTP",
               "The AgStack password travels unencrypted: use an https:// address if AgStack offers one.")
    else:
        report("ok", f"AgStack Asset Registry answers at {url}")


def check(values):
    """Everything setup checks, alone; changes nothing. Exit code 1 if something must be fixed."""
    print("This machine:")
    good = check_system()
    if good:
        print("\nThe settings" + (" in .env:" if values else " (no .env yet, so the defaults: this machine only, ports 8007 and 8001):"))
        good = check_settings(values)
    print("\nEverything needed is in place." if good else "\nFix the problems above first.")
    sys.exit(0 if good else 1)


# ----------------------------------------------------------------------------------------------- status
def service_states(values):
    """{service: (state, health)} of every container of this installation, also those not running."""
    result = compose(["ps", "--all", "--format", "{{.Service}} {{.State}} {{.Health}}"], values, check=False, capture=True)
    states = {}
    for line in (result.stdout or "").splitlines():
        parts = line.split()
        if parts:
            states[parts[0]] = (parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")
    return states


def expected_services(values):
    """The services this installation runs: the core, the dashboard if wanted, the chosen optional services."""
    result = compose(["config", "--services"], values, check=False, capture=True)
    return set((result.stdout or "").split())


def restart_counts(values):
    """{service: how often Docker has restarted its container after a crash}."""
    ids = compose(["ps", "--all", "-q"], values, check=False, capture=True).stdout.split()
    if not ids:
        return {}
    result = docker_cmd("inspect", "-f", '{{index .Config.Labels "com.docker.compose.service"}} {{.RestartCount}}', *ids)
    counts = {}
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            counts[parts[0]] = int(parts[1])
    return counts


def last_error(values, service):
    """The last line of the service's log that names an error, if any."""
    result = compose(["logs", "--no-color", "--no-log-prefix", "--tail", "60", service], values, check=False, capture=True)
    lines = [line.strip() for line in ((result.stdout or "") + (result.stderr or "")).splitlines()
             if re.search(r"error|exception|fatal", line, re.IGNORECASE)]
    return lines[-1][:300] if lines else ""


def wait_until_ready(values, timeout=900):
    """Wait until every service of this installation runs and is healthy (databases, GateKeeper, services,
    dashboard). When something a service needs became healthy too late (a slow first start), Docker leaves that
    service "created"; `up` then runs again, at most three times."""
    expected = expected_services(values)
    started = time.time()
    last = ""
    first_counts = restart_counts(values)
    starts_left = 3
    while time.time() - started < timeout:
        states = {s: v for s, v in service_states(values).items() if not expected or s in expected}
        for s in expected - set(states):
            states[s] = ("missing", "")
        counts = restart_counts(values)
        failing = sorted(s for s, (state, _) in states.items() if state in ("exited", "dead")
                         or counts.get(s, 0) - first_counts.get(s, 0) >= 3)
        if failing:
            print(f"\nThese services keep failing: {', '.join(failing)}.")
            for s in failing:
                said = last_error(values, s)
                if said:
                    print(f"  {s} said: {said}")
            print(f"Their log: {RUN} logs {failing[0]}")
            return False
        pending = sorted(s for s, (state, health) in states.items() if state != "running" or health not in ("healthy", ""))
        if states and not pending:
            print("\nEverything is running.")
            return True
        not_started = [s for s in pending if states[s][0] in ("created", "missing")]
        starting = [s for s in pending if s not in not_started]
        if not_started and not starting and starts_left:
            starts_left -= 1
            print("  starting: " + ", ".join(not_started))
            compose(["up", "-d"], values, check=False, capture=True)   # its own output would repeat the list
            last = ""
            continue
        text = "waiting for: " + ", ".join(pending)
        if text != last:
            print("  " + text)
            last = text
        time.sleep(5)
    print(f"\nStill not ready after {timeout // 60} minutes. See: {RUN} ps -a  /  {RUN} logs")
    return False


def print_summary(values, show_password=False):
    env = derived_environment(values)
    services = selected_services(values)
    print("\n" + "=" * 70)
    if dashboard_wanted(values):
        print(f"  Dashboard:   {env['PUBLIC_DASHBOARD_URL']}")
    print(f"  GateKeeper:  {env['PUBLIC_GATEKEEPER_URL']}  (admin pages at {env['PUBLIC_GATEKEEPER_URL']}admin/, API sign-in at {env['PUBLIC_GATEKEEPER_URL']}api/login/)")
    print(f"  Sign in as:  {values.get('ADMIN_USERNAME')}" + (f"  password: {values.get('ADMIN_PASSWORD')}" if show_password else ""))
    print("  Services:    gatekeeper, farmcalendar" + (", dashboard" if dashboard_wanted(values) else "") + (", " + ", ".join(services) if services else ""))
    if not dashboard_wanted(values):
        print("  No dashboard: sign in with POST " + env["PUBLIC_GATEKEEPER_URL"] + "api/login/ and call the services through the GateKeeper (see README.md).")
    if values.get("DOMAIN"):
        print("  Certificates come from Let's Encrypt; the first one takes up to a minute after start.")
    print("=" * 70)


def status(values):
    states = service_states(values)
    if not states:
        print(f"Nothing is running. Start with: {RUN} up -d   (or setup, the first time)")
        return
    width = max(len(s) for s in states)
    for service, (state, health) in sorted(states.items()):
        print(f"  {service.ljust(width)}  {state}  {health}")
    print_summary(values)


def update(values):
    if compose(["pull"], values, check=False).returncode != 0:
        sys.exit("\nThe newest images could not be fetched (see above); nothing was changed.")
    if not upgrade_gatekeeper_db(values):
        sys.exit(1)
    result = compose(["up", "-d", "--remove-orphans"], values, check=False)
    if result.returncode != 0:
        print("\nNot everything has started yet (see above). Waiting, and starting the rest again when what it needs is ready:")
    if wait_until_ready(values):
        print_summary(values)
    else:
        sys.exit(1)


# ----------------------------------------------------------------------------------------------- MySQL 8.0 to 8.4
# Installations set up before 11 December 2026 ran the GateKeeper's database on MySQL 8.0; the GateKeeper now needs
# 8.4. Before 8.4 starts on that data, the database is saved to backups/ and MySQL 8.0 shuts down slowly and
# cleanly (innodb_fast_shutdown=0, as MySQL's upgrade guide asks); 8.4 then upgrades the data when it starts.
# Commands run inside the container, so the password never leaves it.
AS_ROOT = 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" '


def upgrade_gatekeeper_db(values):
    """True when the start may go ahead (nothing to do, or 8.0 saved and cleanly stopped); False after a problem."""
    result = compose(["ps", "--all", "--format", "{{.Service}} {{.Image}} {{.ID}}"], values, check=False, capture=True)
    container = None
    for line in (result.stdout or "").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "gatekeeper_db" and parts[1].startswith("mysql:8.0"):
            container = parts[2]
    if not container:
        return True

    def sql(statement):
        return docker_cmd("exec", container, "sh", "-c", AS_ROOT + f'mysql -uroot -N -e "{statement}"')

    print("\nThe GateKeeper's database runs on MySQL 8.0; the GateKeeper now needs 8.4. Upgrading it:")
    if docker_cmd("inspect", "-f", "{{.State.Running}}", container).stdout.strip() != "true":
        docker_cmd("start", container)
    for _ in range(36):   # up to 3 minutes
        if sql("select 1").returncode == 0:
            break
        time.sleep(5)
    else:
        print("  PROBLEM  MySQL 8.0 doesn't answer, so it can't be saved first; nothing was changed.")
        print(f"           Its log: {RUN} logs gatekeeper_db")
        return False

    folder = os.path.join(HERE, "backups")
    os.makedirs(folder, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(folder, 0o700)
    path = os.path.join(folder, time.strftime("gatekeeper-before-mysql-8.4-%Y%m%d-%H%M%S.sql.gz"))
    dump = subprocess.run(["docker", "exec", container, "sh", "-c", AS_ROOT + "mysqldump -uroot --single-transaction "
                           "--routines --triggers --events --databases gatekeeper"], capture_output=True, check=False)
    if dump.returncode != 0 or b"-- Dump completed" not in dump.stdout[-300:]:   # mysqldump's last line
        said = dump.stderr.decode(errors="replace").strip()[-300:] or "the copy was incomplete"
        print("  PROBLEM  The GateKeeper's database could not be saved; nothing was changed.")
        print("           MySQL said: " + said)
        return False
    with gzip.open(path, "wb") as out:
        out.write(dump.stdout)
    if sys.platform != "win32":
        os.chmod(path, 0o600)
    print(f"  ok       Saved: {os.path.relpath(path, HERE)} ({len(dump.stdout) // 1024} KB before compression)")

    slow = sql("set global innodb_fast_shutdown = 0")
    stop = docker_cmd("stop", "-t", "600", container, timeout=660)
    code = docker_cmd("inspect", "-f", "{{.State.ExitCode}}", container).stdout.strip()
    tail = docker_cmd("logs", "--tail", "20", container)
    if not (slow.returncode == 0 and stop.returncode == 0 and code == "0"
            and "Shutdown complete" in tail.stdout + tail.stderr):
        print("  PROBLEM  MySQL 8.0 did not shut down cleanly, so 8.4 was not started on its data.")
        print(f"           The backup above has everything. Its log: docker logs {container}")
        return False
    print("  ok       MySQL 8.0 shut down cleanly; 8.4 upgrades the data when it starts (a minute or two)")
    return True


def examples(values, remove):
    """The example farms, created (or all farm data deleted) through the GateKeeper as the admin account."""
    env = derived_environment(values)
    env["GK_PASSWORD"] = values.get("ADMIN_PASSWORD", "")
    script = os.path.join(HERE, "examples", "seed.py")
    cmd = [sys.executable, script, "--user", values.get("ADMIN_USERNAME", "admin"),
           "--base-url", env["PUBLIC_GATEKEEPER_URL"] + "api/", "--log-dir", os.path.join(HERE, "examples")]
    if remove:
        print("This deletes ALL farms, parcels, crops, animals, machines, calendar entries, pests and datasets of this\n"
              "installation, not only the examples. It shows what it found and asks before deleting.\n", flush=True)
        cmd += ["--wipe"]
    else:
        print("Creating the example farms through the GateKeeper (about three minutes)...\n", flush=True)
        cmd += ["--seed", "--yes"]
    result = subprocess.run(cmd, cwd=os.path.join(HERE, "examples"), env=env)
    if result.returncode == 0 and not remove:
        print("\nOpen the dashboard, choose a parcel (for example FL-01 Kouter), and look around.")
    sys.exit(result.returncode)


# ----------------------------------------------------------------------------------------------- main
def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    command = argv[0]
    if command == "setup":
        setup(use_defaults="--defaults" in argv[1:])
        return
    if command == "check":
        check(read_env())
        return
    values = read_env()
    if not values:
        sys.exit(f"No .env yet. Run first:  {RUN} setup")
    if command == "status":
        status(values)
    elif command == "update":
        update(values)
    elif command == "examples":
        examples(values, remove="--remove" in argv[1:])
    else:
        if command == "up" and not upgrade_gatekeeper_db(values):
            sys.exit(1)
        try:
            compose(argv, values, check=False)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
