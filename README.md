# OpenAgri Installer

Install the OpenAgri platform with one command, on your own computer or on a server with a domain name.

OpenAgri is an open-source farm management platform. This repository starts all of it:

| Part | What it does |
|---|---|
| **User Dashboard** | The web application farmers use: today's weather, the farm calendar, farms and parcels on a map, crops, livestock, reports |
| **GateKeeper** | Accounts, sign-in and the single entrance to all services |
| **Farm Calendar** | Farms, parcels, crops, animals, machines and every activity recorded |
| **Weather** (optional) | Forecasts, spray and drone-flight conditions, heat stress for animals |
| **Pest and Disease** (optional) | Pest risk forecasts and growing degree days |
| **Irrigation** (optional) | Crop water need (ETo) and soil-moisture analysis |
| **Reporting** (optional) | PDF reports: field notebook, irrigation, compost, livestock |

Every part runs as a Docker container from the published images; nothing is built on your machine.

## What you need

- A 64-bit machine with **Docker** and its compose plugin (version 2 or newer):
  - Linux, also a Raspberry Pi 3, 4 or 5 with the 64-bit Raspberry Pi OS: Docker Engine, https://docs.docker.com/engine/install/
  - macOS or Windows: Docker Desktop (on Windows with WSL 2, in its usual Linux-containers mode; from the command
    line, see *On Windows, from PowerShell* below)
- **Python 3.8 or newer** for the `openagri.py` command (present on most Linux systems and on macOS with the
  developer tools; on Windows from https://www.python.org/downloads/windows/).
- **git**, to download the installer and later update it with one command (recommended; without it, see
  *Without git* under *Install*). `git --version` prints a version when it is there. To install it:
  - Windows, in PowerShell: `winget install --id Git.Git -e --source winget`, then close PowerShell and open a
    new window (the one already open doesn't find git yet); or the installer from https://git-scm.com/download/win
  - Ubuntu or Debian: `sudo apt install git`; Fedora: `sudo dnf install git`
  - macOS: `xcode-select --install`, which brings git and python3 with Apple's developer tools
- 4 GB of memory and 10 GB of free disk.
- For a public installation: a **domain name** with two DNS records pointing at the server, `your-domain`
  and `gk.your-domain`, and ports **80 and 443** open. Certificates come from Let's Encrypt automatically.

The installer checks all of this before it changes anything, and says how to install what is missing.

**On Windows, from PowerShell.** Docker Desktop, WSL 2 (which Docker Desktop needs), Python and git can all be
installed with `winget`, in this order, in a PowerShell window opened with *Run as administrator*:

1. WSL 2, then restart Windows:
   ```powershell
   wsl --install --no-distribution
   ```
   (If that option isn't recognised, `wsl --install`.)
2. Docker Desktop (about 600 MB), then sign out of Windows and back in, so that the account's new membership of
   the `docker-users` group takes effect; then start Docker Desktop once from the Start menu and accept its terms
   (a Docker account isn't needed):
   ```powershell
   winget install -e --id Docker.DockerDesktop
   ```
3. Python and git:
   ```powershell
   winget install -e --id Python.Python.3.12
   winget install --id Git.Git -e --source winget
   ```
4. Open a new PowerShell window (it needn't be an administrator's): only a new window finds the programs just
   installed. Continue with *Install*.

WSL 2 needs virtualisation: on a PC it is switched on in the BIOS (usually already); in a virtual machine the host
must allow nested virtualisation, or Docker Desktop doesn't start. Docker Desktop is free for personal use,
education, non-commercial open source and businesses with fewer than 250 employees and less than $10 million in
annual revenue; larger companies and government bodies need a paid Docker subscription
(https://docs.docker.com/subscription-billing/desktop-license/). On Linux, Docker Engine has no such terms.

**Where it has been tested:**

| System | What was tested | When | Versions |
|---|---|---|---|
| Kubuntu 24.04.5 LTS (x86_64, Linux 6.8) | The full installation in localhost mode | 6 December 2026 | Docker Engine 29.10.1, Docker Compose 5.8.1, Python 3.12.3 |
| Kubuntu 24.04.5 LTS (x86_64, Linux 6.8) | The installer and its checks, including the failure cases | 9 December 2026 | Docker Engine 29.10.1, Docker Compose 5.8.1, Python 3.12.3 |
| Windows 11 26H2 (x86_64) | The full installation in localhost mode with all services, including the installer's offer to start Docker Desktop; Docker Desktop, Python and git installed with `winget` as described above | 14 December 2026 | Docker Desktop 4.102.0, Docker Engine 29.10.1, Docker Compose 5.8.1, Python 3.12.10 |
| macOS 27.2.1 (arm64, Apple silicon) | The full installation in localhost mode with all services | 11 December 2026 | Docker Desktop 4.51.0, Docker Engine 28.5.2, Docker Compose 2.40.3, Python 3.9.10 |

Other current Linux systems of that kind (Ubuntu, Debian, Fedora and their relatives) should work the same. The
images are published for both x86_64 and arm64, so Apple silicon and a 64-bit Raspberry Pi run them without
emulation. The macOS run above used the oldest Python and Docker of the three machines, which is why its versions
are the lowest ones seen to work. The domain mode with certificates has been checked as configuration only, not
yet on a live domain.

## Install

There are two ways to get the installer, with git or without it; both install the same. With git, updating later
is one command.

### With git

If `git --version` doesn't print a version, install git first (see *What you need*) or use *Without git* below.

On Linux or macOS:

```bash
git clone https://github.com/agstack/OpenAgri-Installer.git
cd OpenAgri-Installer
./install.sh
```

On Windows, in PowerShell:

```powershell
git clone https://github.com/agstack/OpenAgri-Installer.git
cd OpenAgri-Installer
powershell -ExecutionPolicy Bypass -File install.ps1
```

### Without git

Download the installer as a ZIP file and unpack it; the folder it unpacks to is called `OpenAgri-Installer-main`.
On Windows, in PowerShell:

```powershell
Invoke-WebRequest https://github.com/agstack/OpenAgri-Installer/archive/refs/heads/main.zip -OutFile OpenAgri-Installer.zip -UseBasicParsing
Expand-Archive OpenAgri-Installer.zip -DestinationPath .
cd OpenAgri-Installer-main
powershell -ExecutionPolicy Bypass -File install.ps1
```

On Linux or macOS, download it from https://github.com/agstack/OpenAgri-Installer (*Code*, *Download ZIP*),
unpack it, and start `sh install.sh` in the `OpenAgri-Installer-main` folder.

The folder's name doesn't matter: the installation is always called `openagri`, and its data is kept by Docker,
not in the folder. Updating works a little differently without git (see *Updating*).

### What the installer does

(`-ExecutionPolicy Bypass` applies to this one run: Windows runs no downloaded scripts otherwise. On Windows,
every command below is `py openagri.py ...` instead of `python3 openagri.py ...`.)

The installer installs nothing itself. It checks this machine first and stops with a hint when something is
missing, then starts `python3 openagri.py setup`, which checks the rest:

| Checked | When it fails |
|---|---|
| A 64-bit system | Stops: the images exist for 64-bit Intel/AMD and 64-bit ARM only |
| Docker installed, with the compose plugin 2 or newer | Stops, with the install page for this system. On Windows, a window opened before Docker Desktop was installed doesn't find it yet: the installer then uses it from Docker Desktop's folder for that run and says to open a new window before using `py openagri.py` |
| Docker running, and usable by this account | Not running: asks whether to start it (Docker Desktop, or `sudo systemctl start docker`) and waits up to 3 minutes; otherwise stops with the command that starts it. No access: stops with the command that gives the account access |
| Python 3.8 or newer | Stops, with how to install it |
| Docker runs 64-bit Linux containers | Stops (a 32-bit Docker; Docker Desktop in Windows-containers mode) |
| Memory for Docker (4 GB), free disk where Docker keeps its images (10 GB) | Warns and goes on |
| After the questions: the ports are free (8007 and 8001 on this machine; 80 and 443 with a domain) | Stops, naming the container that has the port, or how to find the program |
| With a domain: both names have DNS records, pointing at the same public address | Stops without records; warns about different or private addresses |

`python3 openagri.py check` runs the same checks at any time and changes nothing. `python3 openagri.py setup`
also works without the installer (it can't report a missing Python, though).

`setup` asks seven questions, each with a default you accept with Enter:

1. A domain name, or nothing to run on this machine only.
2. Whether to run the dashboard (yes, by default; no gives an installation that only offers the APIs), and
   which optional services: weather, pest and disease, irrigation, reporting (all, by default).
3. The username of the first account, which has full rights.
4. Its password (or let one be generated).
5. Whether people may create their own accounts.
6. An OpenWeatherMap API key (free at https://openweathermap.org/api): the weather service's forecasts come
   from OpenWeatherMap. It can be left empty and added later in the dashboard (see Changing settings); until then
   the weather pages say the key is missing.
7. A Mapbox token for satellite pictures, optional; it too can be added later in the dashboard.

It writes the answers and the generated secrets to `.env`, starts everything, waits until every part is healthy,
and prints the address to open and the sign-in. The first start downloads about 2 GB of images.

`python3 openagri.py setup --defaults` asks nothing: everything on this machine, all services, user `admin`
with a generated password (printed at the end and kept in `.env`).

Afterwards: open the dashboard, sign in, and add your first farm and parcel (the dashboard guides you).

## Try it with example farms

```bash
python3 openagri.py examples
```

adds four invented farms in Greece, Italy and Belgium (16 parcels traced on real fields from satellite imagery, 14 crops, 45 animals,
20 machines, a year of calendar entries, 5 pests with their development stages and a soil-moisture dataset),
created through the GateKeeper as the admin account in about three minutes. Choose a parcel in the dashboard
afterwards, for example "FL-01 Kouter", and every page has something to show. `examples/README.md` describes
the farms. `python3 openagri.py examples --remove` deletes **all** farm data of the installation again (it
shows what it found and asks first); `python3 openagri.py down -v` removes the whole installation.

## Everyday commands

| Command | Does |
|---|---|
| `python3 openagri.py status` | What runs, and the addresses |
| `python3 openagri.py check` | Check this machine and the settings again (Docker, ports, domain names); changes nothing |
| `python3 openagri.py update` | Pull the newest images and restart what changed |
| `python3 openagri.py logs -f gatekeeper` | Follow a service's log (`gatekeeper`, `farmcalendar`, `userdashboard`, `weathersrv`, `pdm`, `irrigation`, `reporting`) |
| `python3 openagri.py down` | Stop everything (data is kept) |
| `python3 openagri.py up -d` | Start again, or apply a changed `.env` |
| `python3 openagri.py setup` | Change the answers, or add a key later; existing values are the defaults (see Changing settings) |

Anything after `openagri.py` that it doesn't know is passed to `docker compose` with the right files, so every
compose command works (`ps`, `restart pdm`, `exec farmcalendar_db psql -U openagri farmcalendar`, ...).

## Updating

With git, in the installer's folder:

```bash
git pull
python3 openagri.py update
```

`git pull` brings the newest installer, `update` the newest images; it restarts what changed and waits until
everything is healthy. New images are published a few minutes after each change, when GitHub has built them.

Without git, download the newest ZIP and unpack it over the old folder, replacing its files, then run `update`
in it. What `setup` wrote (`.env` with your settings and passwords, and `backups`) isn't in the ZIP, so it stays.
On Windows, in PowerShell, in the folder that holds `OpenAgri-Installer-main`:

```powershell
Invoke-WebRequest https://github.com/agstack/OpenAgri-Installer/archive/refs/heads/main.zip -OutFile OpenAgri-Installer.zip -UseBasicParsing
Expand-Archive OpenAgri-Installer.zip -DestinationPath . -Force
cd OpenAgri-Installer-main
py openagri.py update
```

On Linux or macOS, `unzip -o OpenAgri-Installer.zip` replaces the files the same way. Unpack it over the old
folder rather than into a new one: a new folder has no `.env`, and `setup` there would start an installation
with new passwords that don't open the existing databases.

Platform admins see in the dashboard when a newer version is available: a notice in the bell, and under
*Settings*, *Installation* the version each part runs. The dashboard only says so; updating stays here, on the
server (the GateKeeper asks GitHub for the latest builds at most every 6 hours; `CHECK_FOR_UPDATES=false` in
`.env` switches that off).

Installations set up before 11 December 2026 run the GateKeeper's database on MySQL 8.0; the GateKeeper now
needs 8.4. The first `update` (or `setup`, or `up`) with the newest installer saves that database to
`backups/gatekeeper-before-mysql-8.4-<time>.sql.gz`, shuts MySQL 8.0 down cleanly and starts 8.4, which
upgrades the data (a minute or two). If the copy or the shutdown fails, it stops and changes nothing.

## Changing settings

**Keys** (an OpenWeatherMap API key, a Mapbox public token): sign in to the dashboard with the first account (or
any platform administrator) and open *Settings*, *Installation*. Paste a key and save: the weather service uses it
within 5 minutes and the maps at once, without a restart. A saved key is never shown again, only its last four
characters; the GateKeeper keeps the OpenWeatherMap key encrypted and gives it only to the services' account. A key
saved there takes precedence over the one in `.env`; *Remove* returns to that one.

Everything else, the easy way: run `python3 openagri.py setup` again. Every current answer is offered as the
default (Enter keeps it), and setup restarts what changed. Given an OpenWeatherMap key while the weather service is
off, it offers to switch the service on.

Once the installation has started, setup no longer asks for the first account's username and password: the
GateKeeper makes that account from `.env` only once, so new answers would change nothing. To change its password,
sign in at the GateKeeper's `admin/password_change/` page (http://localhost:8001/admin/password_change/ on this
machine, `https://gk.your-domain/admin/password_change/` with a domain) and put the new one in `.env` as
`ADMIN_PASSWORD`, which `python3 openagri.py examples` uses to sign in.

`.env` holds the few values that are specific to your installation. Change one and run
`python3 openagri.py up -d`. Every other setting of every service has a default inside the service; to change
one, add a line to `.env`; `setup` keeps such lines when it runs again. The common ones:

| Line in `.env` | Default | Meaning |
|---|---|---|
| `DASHBOARD=false` | `true` | An API-only installation: the GateKeeper, Farm Calendar and the chosen services, without the web application |
| `SERVICES=weather,pdm` | `all` | Which optional services run (`all`, `none`, or a list of `weather`, `pdm`, `irrigation`, `reporting`); weather needs `OPENWEATHERMAP_API_KEY`. Change it and run `python3 openagri.py update`: a new service registers itself with the GateKeeper at start, a removed one's data stays in its volume |
| `ALLOW_REGISTRATION=false` | `true` | Only the admin creates accounts; the dashboard hides "Register" |
| `SAMPLE_FARM_FOR_NEW_ACCOUNTS=true` | `false` | Give every new account an example farm and parcel |
| `EVALUATION_NOTICE=true` | `false` | Show the "evaluation service" notice and a privacy page (for demos) |
| `DEMO_USERNAME`, `DEMO_PASSWORD` | empty | A demo account offered on the sign-in page |
| `CHECK_FOR_UPDATES=false` | `true` | The GateKeeper no longer asks GitHub for newer builds; *Settings*, *Installation* still shows the versions running |
| `OPERATOR_MESSAGE=Maintenance on Friday 18:00` | empty | A short message shown to everyone signed in, in the dashboard's notices (the bell); `update` applies a change |
| `IMAGE_TAG=v1.2.0` | `latest` | Run a specific release of the images |
| `LOG_LEVEL=DEBUG` | `INFO` | Log level of the services |
| `MAX_UPLOAD_MB=25` | `10` | Largest upload the GateKeeper accepts |
| `DASHBOARD_PORT`, `GATEKEEPER_PORT` | `8007`, `8001` | Localhost mode: the ports on this machine |
| `PUSH_THI_TO_FARMCALENDAR=true` | off | Weather writes heat-stress (THI) entries into the farm calendar; likewise `PUSH_THI_ALERTS_TO_FARMCALENDAR`, `PUSH_SPRAY_F_TO_FARMCALENDAR`, `PUSH_FLIGHT_FORECAST_TO_FARMCALENDAR` |
| `AGSTACK_ASSET_REGISTY_API_URL`, `AGSTACK_USER`, `AGSTACK_PASS` | empty | Give parcels geo IDs from the AgStack Asset Registry (https://github.com/agstack/asset-registry): an ID worked out from the field boundary itself, so the same field gets the same ID. Farm Calendar registers a boundary when it is drawn or changed; parcels drawn before keep their local ID until their boundary changes. Without these lines, or when the registry doesn't answer, Farm Calendar gives a local ID instead, without an error; `check` and `setup` say whether the registry answers. The address and an account come from AgStack. (`REGISTY` is spelled as Farm Calendar reads it.) |

Each service's own README lists all of its settings; a line with the setting's name in `.env` reaches the
service only if `docker-compose.yml` passes it, so for anything not listed above add it there as
`NAME: ${NAME:-default}` under the service.

Inside the installation the services are reached by name: `gatekeeper:8001`, `farmcalendar:8002`, `pdm:8003`,
`weathersrv:8004`, `irrigation:8005`, `reporting:8006`, `userdashboard:8007`. From outside, only the dashboard
and the GateKeeper are reachable; the dashboard talks to every service through the GateKeeper.

## Using only the APIs

Every service is reached through the GateKeeper, with or without the dashboard. Sign in with
`POST <gatekeeper>/api/login/` (JSON `username` and `password`; the answer holds `access` and `refresh` tokens),
then call a service with the header `Authorization: Bearer <access>` at `<gatekeeper>/api/proxy/<service>/…`,
where `<service>` is `farmcalendar`, `weather_data`, `pdm`, `irrigation` or `reporting`. The service READMEs
list the endpoints, and each service serves its own API documentation at `/docs` (Farm Calendar: `/api/v1/schema/swagger-ui/`).

## Backups

All data lives in Docker volumes (`openagri_*`). To back up the databases while running:

```bash
python3 openagri.py exec -T farmcalendar_db pg_dump -U openagri farmcalendar | gzip > farmcalendar-$(date +%F).sql.gz
python3 openagri.py exec -T gatekeeper_db sh -c 'mysqldump --single-transaction -uopenagri -p"$MYSQL_PASSWORD" gatekeeper' | gzip > gatekeeper-$(date +%F).sql.gz
```

(the same with `pdm_db pdm`, `irrigation_db irrigation` and `reportingdb reporting`; the weather service keeps
only cached forecasts). Keep `.env` with the backups: it holds the passwords the data needs.

## Remove

`python3 openagri.py down -v` stops everything and deletes all data. Delete the folder afterwards.

To remove the downloaded images as well, use `python3 openagri.py down -v --rmi all` instead. Docker keeps an
image that another project on the machine still uses; the next installation downloads the others again.

## Where the parts come from

The code of every part is at AgStack on GitHub (https://github.com/agstack#openagri-platform); the images are
built from it and published at `ghcr.io/openagri-eu/`. This repository replaces
the earlier `OpenAgri-Bootstrap-Deployment`, which needed about ninety settings to be filled in by hand.

## Licence

Apache License 2.0, like the OpenAgri services.
