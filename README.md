# OpenAgri Deployment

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

- A Linux machine (also a Raspberry Pi 4 or newer with a 64-bit system) or a Mac, with **Docker** and its
  compose plugin: https://docs.docker.com/engine/install/ . 4 GB of memory and 10 GB of disk are enough.
- **Python 3.8 or newer** (present on most systems) for the `openagri.py` command.
- For a public installation: a **domain name** with two DNS records pointing at the server, `your-domain`
  and `gk.your-domain`, and ports **80 and 443** open. Certificates come from Let's Encrypt automatically.
  Note: as of December 2026 the installation has been tested end to end on a laptop (localhost mode); the
  domain mode with certificates has been checked as configuration only, not yet on a live domain.

## Install

```bash
git clone https://github.com/openagri-eu/OpenAgri-Deployment.git
cd OpenAgri-Deployment
python3 openagri.py setup
```

`setup` asks seven questions, each with a default you accept with Enter:

1. A domain name, or nothing to run on this machine only.
2. Whether to run the dashboard (yes, by default; no gives an installation that only offers the APIs), and
   which optional services: weather, pest and disease, irrigation, reporting (all, by default).
3. The username of the first account, which has full rights.
4. Its password (or let one be generated).
5. Whether people may create their own accounts.
6. An OpenWeatherMap API key (free at https://openweathermap.org/api): the weather service's forecasts come
   from OpenWeatherMap. Without a key you are asked whether to install that service anyway; it can be added later.
7. A Mapbox token for satellite pictures, optional.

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
| `python3 openagri.py update` | Pull the newest images and restart what changed |
| `python3 openagri.py logs -f gatekeeper` | Follow a service's log (`gatekeeper`, `farmcalendar`, `userdashboard`, `weathersrv`, `pdm`, `irrigation`, `reporting`) |
| `python3 openagri.py down` | Stop everything (data is kept) |
| `python3 openagri.py up -d` | Start again, or apply a changed `.env` |
| `python3 openagri.py setup` | Change the answers; existing values are the defaults |

Anything after `openagri.py` that it doesn't know is passed to `docker compose` with the right files, so every
compose command works (`ps`, `restart pdm`, `exec farmcalendar_db psql -U openagri farmcalendar`, ...).

## Changing settings

`.env` holds the few values that are specific to your installation. Change one and run
`python3 openagri.py up -d`. Every other setting of every service has a default inside the service; to change
one, add a line to `.env`. The common ones:

| Line in `.env` | Default | Meaning |
|---|---|---|
| `DASHBOARD=false` | `true` | An API-only installation: the GateKeeper, Farm Calendar and the chosen services, without the web application |
| `SERVICES=weather,pdm` | `all` | Which optional services run (`all`, `none`, or a list of `weather`, `pdm`, `irrigation`, `reporting`); weather needs `OPENWEATHERMAP_API_KEY`. Change it and run `python3 openagri.py update`: a new service registers itself with the GateKeeper at start, a removed one's data stays in its volume |
| `ALLOW_REGISTRATION=false` | `true` | Only the admin creates accounts; the dashboard hides "Register" |
| `SAMPLE_FARM_FOR_NEW_ACCOUNTS=true` | `false` | Give every new account an example farm and parcel |
| `EVALUATION_NOTICE=true` | `false` | Show the "evaluation service" notice and a privacy page (for demos) |
| `DEMO_USERNAME`, `DEMO_PASSWORD` | empty | A demo account offered on the sign-in page |
| `OPERATOR_MESSAGE=Maintenance on Friday 18:00` | empty | A short message shown to everyone signed in, in the dashboard's notices (the bell); `update` applies a change |
| `IMAGE_TAG=v1.2.0` | `latest` | Run a specific release of the images |
| `LOG_LEVEL=DEBUG` | `INFO` | Log level of the services |
| `MAX_UPLOAD_MB=25` | `10` | Largest upload the GateKeeper accepts |
| `DASHBOARD_PORT`, `GATEKEEPER_PORT` | `8007`, `8001` | Localhost mode: the ports on this machine |
| `PUSH_THI_TO_FARMCALENDAR=true` | off | Weather writes heat-stress (THI) entries into the farm calendar; likewise `PUSH_THI_ALERTS_TO_FARMCALENDAR`, `PUSH_SPRAY_F_TO_FARMCALENDAR`, `PUSH_FLIGHT_FORECAST_TO_FARMCALENDAR` |
| `AGSTACK_ASSET_REGISTY_API_URL`, `AGSTACK_USER`, `AGSTACK_PASS` | empty | Register parcel boundaries in the AgStack asset registry to get their geo IDs |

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

The images are built from the OpenAgri repositories on GitHub (https://github.com/openagri-eu and
https://github.com/agstack#openagri-platform), published at `ghcr.io/openagri-eu/`. This repository replaces
the earlier `OpenAgri-Bootstrap-Deployment`, which needed about ninety settings to be filled in by hand.

## Licence

Apache License 2.0, like the OpenAgri services.
