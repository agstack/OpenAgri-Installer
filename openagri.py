#!/usr/bin/env python3
"""
OpenAgri in one command.

    python3 openagri.py setup              ask a few questions, write .env, start everything
    python3 openagri.py setup --defaults   no questions: localhost, all services, generated passwords
    python3 openagri.py up -d              (and any other docker compose command: down, logs, ps, pull, ...)
    python3 openagri.py status             what runs, and the addresses to open
    python3 openagri.py update             pull the newest images and restart what changed
    python3 openagri.py examples           add four example farms with a year of data (see examples/README.md)
    python3 openagri.py examples --remove  delete ALL farm data of the installation

The few values in .env are the only ones a deployment needs; openagri.py works out the rest (public addresses,
which compose files to use, which services are on) and passes it to docker compose. Everything else has a
default inside the services and can still be changed by adding a line to .env (see README.md).

Needs Python 3.8+ and Docker with the compose plugin. No other dependencies.
"""
import getpass
import os
import secrets
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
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
        "# OpenAgri deployment settings, written by `python3 openagri.py setup`.\n"
        "# Change a value, then run `python3 openagri.py up -d`. Any setting of any service can be added here too;\n"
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
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o600)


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


def setup(use_defaults):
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

    if "weather" in selected_services(values) and not values.get("OPENWEATHERMAP_API_KEY"):
        print("\nNo OpenWeatherMap API key. The weather service can run without one, but its forecasts, spray and "
              "flight\nconditions come from OpenWeatherMap, so the dashboard would show them as unavailable until a key is added.")
        keep = False if use_defaults else yes_no("   Install the weather service anyway?", False)
        if not keep:
            remaining = [s for s in selected_services(values) if s != "weather"]
            values["SERVICES"] = ",".join(remaining) if remaining else "none"
            print("   Left out. To add it later: put the key in .env as OPENWEATHERMAP_API_KEY, add weather to SERVICES, "
                  "and run  python3 openagri.py update")
    write_env(values)
    print(f"\nSettings written to {ENV_FILE} (readable by you only).")
    check_docker()
    print("Fetching the newest images (about 2 GB the first time)...\n")
    compose(["pull", "--quiet"], values, check=False)   # `up` alone would keep an older copy of :latest
    print("\nStarting OpenAgri...\n")
    result = compose(["up", "-d", "--remove-orphans"], values, check=False)
    if result.returncode != 0:
        print("\nSome services could not start. The ones that did are still running; the failing ones are listed below.")
    if wait_until_ready(values):
        print_summary(values, show_password=True)
    else:
        print("Fix the cause (or report it), then run:  python3 openagri.py up -d   to start the rest.")


# ----------------------------------------------------------------------------------------------- status
def check_docker():
    try:
        subprocess.run(["docker", "compose", "version"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        sys.exit("Docker with the compose plugin is needed: https://docs.docker.com/engine/install/")


def service_states(values):
    result = compose(["ps", "--format", "{{.Service}} {{.State}} {{.Health}}"], values, check=False, capture=True)
    states = {}
    for line in (result.stdout or "").splitlines():
        parts = line.split()
        if parts:
            states[parts[0]] = (parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")
    return states


def wait_until_ready(values, timeout=600):
    """Wait until every started service is healthy (databases, GateKeeper, services, dashboard)."""
    started = time.time()
    last = ""
    restarting_since = {}
    while time.time() - started < timeout:
        states = service_states(values)
        pending = [s for s, (state, health) in states.items() if health not in ("healthy", "") or state != "running"]
        stopped = [s for s, (state, _) in states.items() if state in ("exited", "dead")]
        for s, (state, _) in states.items():   # a service that keeps crashing shows as "restarting"
            if state == "restarting":
                restarting_since.setdefault(s, time.time())
                if time.time() - restarting_since[s] > 45:
                    stopped.append(s)
            else:
                restarting_since.pop(s, None)
        if stopped:
            print(f"\nThese services keep failing: {', '.join(sorted(set(stopped)))}. Their log: python3 openagri.py logs {sorted(set(stopped))[0]}")
            return False
        if states and not pending:
            print("\nEverything is running.")
            return True
        text = "waiting for: " + ", ".join(pending)
        if text != last:
            print("  " + text)
            last = text
        time.sleep(5)
    print("\nStill not ready after 10 minutes. See: python3 openagri.py ps  /  python3 openagri.py logs")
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
        print("Nothing is running. Start with: python3 openagri.py up -d   (or setup, the first time)")
        return
    width = max(len(s) for s in states)
    for service, (state, health) in sorted(states.items()):
        print(f"  {service.ljust(width)}  {state}  {health}")
    print_summary(values)


def update(values):
    compose(["pull"], values)
    compose(["up", "-d", "--remove-orphans"], values)
    wait_until_ready(values)
    print_summary(values)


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
    values = read_env()
    if not values:
        sys.exit("No .env yet. Run first:  python3 openagri.py setup")
    if command == "status":
        status(values)
    elif command == "update":
        update(values)
    elif command == "examples":
        examples(values, remove="--remove" in argv[1:])
    else:
        try:
            compose(argv, values, check=False)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
