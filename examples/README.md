# Example farms

`python3 openagri.py examples` (from the folder above) creates these four invented farms in the installation,
through the GateKeeper, as the admin account. Together they show every part of OpenAgri with believable data.

| Farm | Where | Parcels | What it shows |
|---|---|---|---|
| Kampos Arable Farm | Kileler, Greece | 4 (cotton, durum wheat, tomato, alfalfa) | Field crops, irrigation, fertilisation, pest traps |
| Messini Olive Grove Farm | Messini, Greece | 4 (olive groves, a sheepfold) | Perennials, olive fruit fly, sheep, compost |
| Tre Terre Farm | Manduria, Italy | 3 (wine and table grapes, durum wheat) | Vineyard work, soil-moisture sensors, grapevine moth |
| Hooglede Dairy Farm | Hooglede, Belgium | 5 (potato, sugar beet, grass, maize, farmyard) | Dairy cattle and milk records, potato late blight, Colorado beetle |

In numbers: 16 parcels traced on real fields from satellite imagery, 14 crops with growth stages, 45 animals (34 cattle, 11 sheep),
20 machines, 262 calendar entries over a year (fertilisation, crop protection, irrigation, harvests, observations,
milk records, compost, a few planned ones), 8 custom activity types, 5 pests with development stages from published sources (olive fruit
fly, European grapevine moth, tomato leaf miner, codling moth, Colorado potato beetle), 7 irrigation locations and
one dataset of 8,553 hourly soil-moisture readings (a pilot recording from Puglia, moved two years later).
Fertilisers and pesticides are looked up by name in the catalogue the installation ships with.

The files: `seed.py` (the script; Python standard library only), `seed_data.py` (the farms and entries),
`pilot_sensor_recording.csv` (the readings). Every run writes `created-<time>.json` here, listing what it made.

## Removing

`python3 openagri.py examples --remove` deletes **all** farm data of the installation, not only the examples:
farms, parcels, crops, animals, machines, calendar entries and custom activity types (the built-in types stay),
pests and risk models, irrigation locations, datasets and custom soil types. It prints what it found and asks
you to type YES. Accounts, the product catalogue and the built-in reference data are kept.

## On its own

`python3 seed.py --user admin` shows the plan for this machine's installation and changes nothing;
`--seed` creates, `--wipe` deletes, `--base-url https://gk.your-domain/api/` points it at another installation,
`--yes` skips the confirmation. The GateKeeper password is asked for, or taken from `GK_PASSWORD`.
