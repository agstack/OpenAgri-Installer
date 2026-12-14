"""
What seed.py creates on an OpenAgri installation: four fictional farms with a
2026 crop season, written for 4 December 2026 (earlier entries are history, later ones are
planned, so the Today page has something "coming up").

Everything here is plain data plus a few small generators (the animal list, milk records); the
parcel boundaries are real fields traced on satellite imagery. Nothing in this file talks to a
server; seed.py checks all of it offline before the first request.

All farm names, administrators, contact persons, animal names and ear tags are fictional.
Addresses stop at municipality or region level. Crop names and crop coefficients (Kc) come from
the dashboard's crop catalogue (src/data/cropCatalogue.ts, FAO-56 Table 12); growth stages use
its BBCH codes; species and breeds its animal catalogue; machine types Farm Calendar's list.
"""

import datetime
import math
import random
import re

# The date the data was written for. Activities before it are in the past, after it planned.
RUN_DATE = datetime.date(2026, 12, 4)

# Radius OpenLayers uses for areas on the sphere (the dashboard measures parcels with it).
SPHERE_RADIUS = 6371008.8


# ---------------------------------------------------------------------------------------------
# Reference lists (copied from the dashboard and Farm Calendar so the checks can run offline)
# ---------------------------------------------------------------------------------------------

# Built-in Farm Calendar activity types: fixed IDs 00000000-0000-0000-0000-0000000000NN
# (farm_calendar/settings.py DEFAULT_CALENDAR_ACTIVITY_TYPES; dashboard activityTypeGroups.ts).
BUILT_IN_TYPES = {
    1: 'Fertilization',
    2: 'Irrigation',
    3: 'Crop Protection',
    4: 'Crop Stress Indicator',
    5: 'Crop Growth Stage Observation',
    6: 'Compost Operation',
    7: 'Add Raw Material Operation',
    8: 'Compost Turning Operation',
    9: 'Yield Prediction Observation',
    10: 'Disease Detection Observation',
    11: 'Vigor Estimation Observation',
    12: 'Spraying Recommendation Observation',
    13: 'Animal Activity',
    14: 'Animal Lactating Activity',
    15: 'Crop Planting',
    16: 'Crop Harvest',
    17: 'Start Cultivation',
    18: 'End Cultivation',
}


def built_in_type_id(number):
    return '00000000-0000-0000-0000-%012d' % number


# Types the Weather service creates and writes to by itself (dashboard activityTypeGroups.ts).
WEATHER_AUTOMATIC_TYPES = [
    'Flight_Forecast_Observation',
    'Spray_Forecast_Observation',
    'THI_Observation',
    'THI_Alert_Minor',
    'THI_Alert_Moderate',
    'THI_Alert_Severe',
    'THI_Alert_Critical',
]

# Farm Calendar AgriculturalMachine.MachineType codes.
MACHINE_TYPES = [
    'unspecified', 'tractor', 'harvester', 'sprayer', 'seeder_planter', 'fertiliser_spreader',
    'tillage_implement', 'irrigation_equipment', 'uav', 'milking_robot', 'feeding_equipment',
    'trailer_transport', 'utility_vehicle', 'loader_handler', 'manure_spreader', 'mechanical_weeder',
    'forage_equipment', 'orchard_vineyard_equipment', 'post_harvest_equipment', 'milking_equipment',
    'barn_equipment', 'field_robot', 'compost_equipment', 'other',
]

# Drones the Weather service knows (OpenAgri-Bootstrap-Deployment/data/drone_registrations.csv).
# A drone's manufacturer and model must match one of these for its flight forecast.
WEATHER_DRONES = [
    ('DJI', 'Mavic Pro'), ('DJI', 'Mavic Pro Platinum'), ('DJI', 'Mavic Air'), ('DJI', 'Mavic 2'),
    ('DJI', 'Mavic 2 Pro'), ('DJI', 'Mavic 2 Zoom'), ('DJI', 'Mavic 2 Enterprise'),
    ('DJI', 'Mavic 2 Enterprise Dual'), ('DJI', 'Mavic Mini'), ('DJI', 'Phantom 3 Standard'),
    ('DJI', 'Phantom 3 Advanced'), ('DJI', 'Phantom 3 Professional'), ('DJI', 'Phantom 4'),
    ('DJI', 'Phantom 4 Advanced'), ('DJI', 'Phantom 4 Pro'), ('DJI', 'Phantom 4 Pro+'),
    ('DJI', 'Phantom 4 Pro V2.0'), ('DJI', 'Spark'), ('DJI', 'Inspire 1'), ('DJI', 'Inspire 2'),
    ('Parrot', 'Bebop 2'), ('Parrot', 'Anafi'), ('3DR', 'Solo'), ('DJI', 'Matrice 200'),
    ('DJI', 'Matrice 210'), ('DJI', 'Matrice 210 RTK'), ('DJI', 'Matrice 200 V2'),
    ('DJI', 'Matrice 210 V2'), ('DJI', 'Matrice 210 RTK V2'), ('DJI', 'M350 RTK'),
    ('Lockheed Martin', 'Indago 3.1'), ('Zipline', 'Zip'), ('DJI', 'Matrice 30'), ('DJI', 'Matrice 30T'),
]

# Dashboard crop catalogue entries used here: name -> (Kc init, mid, end) or None (no FAO-56 row).
CROP_CATALOGUE = {
    'Cotton': (0.35, 1.18, 0.6),
    'Durum wheat': (0.7, 1.15, 0.33),
    'Tomato': (0.6, 1.15, 0.8),
    'Alfalfa (lucerne)': (0.4, 0.95, 0.9),
    'Olive': (0.65, 0.7, 0.7),
    'Grapes (wine)': (0.3, 0.7, 0.45),
    'Grapes (table or raisin)': (0.3, 0.85, 0.45),
    'Potato': (0.5, 1.15, 0.75),
    'Sugar beet': (0.35, 1.2, 0.7),
    'Ryegrass': (0.95, 1.05, 1.0),
    'Maize (silage)': None,
}

# Dashboard BBCH_STAGES (general scale, Meier 2001).
BBCH_STAGES = {
    'BBCH 00': 'Dry seed', 'BBCH 09': 'Emergence', 'BBCH 10': 'First leaf (cotyledons) unfolded',
    'BBCH 12': 'Two true leaves unfolded', 'BBCH 19': 'Nine or more leaves unfolded',
    'BBCH 21': 'First side shoot or tiller', 'BBCH 29': 'Nine or more side shoots or tillers',
    'BBCH 30': 'Beginning of stem elongation', 'BBCH 39': 'Maximum stem length',
    'BBCH 41': 'Harvestable parts begin to develop', 'BBCH 49': 'Harvestable parts fully developed',
    'BBCH 51': 'Inflorescence or flower buds visible', 'BBCH 59': 'First flower petals visible',
    'BBCH 61': 'Beginning of flowering (10% of flowers open)', 'BBCH 65': 'Full flowering (50% of flowers open)',
    'BBCH 69': 'End of flowering', 'BBCH 71': 'Fruit development begins',
    'BBCH 79': 'Nearly all fruits at final size', 'BBCH 81': 'Beginning of ripening',
    'BBCH 85': 'Advanced ripening', 'BBCH 89': 'Fully ripe', 'BBCH 91': 'Shoot growth completed',
    'BBCH 93': 'Beginning of leaf fall', 'BBCH 97': 'End of leaf fall, or plant dead',
    'BBCH 99': 'Harvested product',
}

# Dashboard animal catalogue entries used here: species -> breeds.
ANIMAL_CATALOGUE = {'Cattle': ['Holstein-Friesian'], 'Sheep': ['Chios']}


# ---------------------------------------------------------------------------------------------
# Farms
# ---------------------------------------------------------------------------------------------

FARMS = [
    {
        'key': 'thessaly',
        'name': 'Kampos Arable Farm',
        'description': ('Family arable farm on the Larissa plain growing cotton, durum wheat, processing '
                        'tomato and alfalfa. Fictional demonstration farm for OpenAgri.'),
        'administrator': 'Dimitris Karalis',
        'contact': ('Eleni', 'Karali'),
        'address': {'adminUnitL1': 'Greece', 'adminUnitL2': 'Thessaly', 'addressArea': 'Larissa regional unit',
                    'municipality': 'Kileler'},
        'region': {'lat': (39.55, 39.70), 'long': (22.25, 22.55)},
    },
    {
        'key': 'messinia',
        'name': 'Messini Olive Grove Farm',
        'description': ('Koroneiki olive groves in the Kalamata olive oil area, with a small flock of Chios '
                        'sheep and a compost pile made from olive pomace. Fictional demonstration farm.'),
        'administrator': 'Giorgos Antonopoulos',
        'contact': ('Maria', 'Antonopoulou'),
        'address': {'adminUnitL1': 'Greece', 'adminUnitL2': 'Peloponnese', 'addressArea': 'Messinia regional unit',
                    'municipality': 'Messini'},
        'region': {'lat': (37.0, 37.15), 'long': (21.75, 22.0)},
    },
    {
        'key': 'puglia',
        'name': 'Tre Terre Farm',
        'description': ('Family farm between Manduria and Maruggio growing Primitivo wine grapes, Italia table '
                        'grapes and durum wheat. Fictional demonstration farm.'),
        'administrator': 'Francesca De Santis',
        'contact': ('Luca', 'Morelli'),
        'address': {'adminUnitL1': 'Italy', 'adminUnitL2': 'Puglia', 'addressArea': 'Province of Taranto',
                    'municipality': 'Manduria'},
        'region': {'lat': (40.30, 40.45), 'long': (17.52, 17.76)},
    },
    {
        'key': 'flanders',
        'name': 'Hooglede Dairy Farm',
        'description': ('Dairy farm with about 35 Holstein-Friesian cattle and a milking robot, growing silage maize, '
                        'grass, potatoes and sugar beet; most of the forage comes from rented grassland. '
                        'Fictional demonstration farm.'),
        'administrator': 'Pieter Vandenberghe',
        'contact': ('An', 'Vandenberghe'),
        'address': {'adminUnitL1': 'Belgium', 'adminUnitL2': 'West Flanders',
                    'addressArea': 'Arrondissement of Roeselare', 'municipality': 'Hooglede'},
        'region': {'lat': (50.9, 51.0), 'long': (3.0, 3.2)},
    },
]


# ---------------------------------------------------------------------------------------------
# Parcels: every boundary is a real field traced on the satellite view (with the dashboard's drawing
# tool), given as WKT with longitude first and sent exactly as written. The area (m², on the sphere)
# and the location (centroid) are measured from it.
# ---------------------------------------------------------------------------------------------

# Common flags; each parcel lists only what differs. irrigation_flow is in m³/h for the whole field.
_PARCEL_DEFAULTS = {
    'is_nitro_area': False, 'is_natura2000_area': False, 'is_pdopg_area': False, 'is_irrigated': False,
    'is_cultivated_in_levels': False, 'is_ground_slope': False, 'irrigation_flow': None,
}

PARCELS = [
    # Thessaly, Larissa plain (south-east of Larissa)
    dict(key='th1', farm='thessaly', identifier='TH-01 North field', category='Arable', toponym='Pigadi',
         region_name='Larissa plain, Thessaly', is_irrigated=True, irrigation_flow=40, is_nitro_area=True,
         description='Deep alluvial loam, irrigated from the farm borehole with a travelling sprinkler.',
         polygon=('POLYGON((22.51179101 39.58940398,22.51523277 39.58791811,22.51413357 39.58569618,'
                 '22.51200725 39.58587672,22.5109621 39.5870849,22.51179101 39.58940398))')),
    dict(key='th2', farm='thessaly', identifier='TH-02 Mill field', category='Arable', toponym='Mylos',
         region_name='Larissa plain, Thessaly', is_nitro_area=True, description='Clay loam, rain-fed winter cereals.',
         polygon=('POLYGON((22.52839994 39.5792515,22.53083351 39.57924072,22.5308475 39.57759141,'
                 '22.52839994 39.57758063,22.52839994 39.5792515))')),
    dict(key='th3', farm='thessaly', identifier='TH-03 Lakka field', category='Arable', toponym='Lakka',
         region_name='Larissa plain, Thessaly', is_irrigated=True, irrigation_flow=18, is_nitro_area=True,
         description='Light loam with drip irrigation for vegetables.',
         polygon=('POLYGON ((22.535499 39.596047, 22.537304 39.596049, 22.536513 39.593072, 22.535430 39.593049,'
                 ' 22.535499 39.596047))')),
    dict(key='th4', farm='thessaly', identifier='TH-04 Pefka field', category='Arable', toponym='Pefka',
         region_name='Larissa plain, Thessaly', is_irrigated=True, irrigation_flow=25, is_nitro_area=True,
         description='Sandy loam under a travelling sprinkler.',
         polygon=('POLYGON((22.50492531 39.58142826,22.50623738 39.58225853,22.50870958 39.58066184,'
                 '22.50674839 39.57990607,22.50492531 39.58142826))')),
    # Messinia, olive belt west of Messini
    dict(key='me1', farm='messinia', identifier='ME-01 Upper grove', category='Olive grove', toponym='Pano Elies',
         region_name='Messinia, Peloponnese', is_irrigated=True, irrigation_flow=5, is_pdopg_area=True,
         is_ground_slope=True, is_cultivated_in_levels=True,
         description='Terraced grove, about 240 trees per hectare, drip irrigated.',
         polygon=('POLYGON((21.89225736 37.0918695,21.89271664 37.09259487,21.89317592 37.09232378,'
                 '21.89389239 37.09164969,21.89358008 37.0911661,21.892487 37.09096827,21.89225736 37.0918695))')),
    dict(key='me2', farm='messinia', identifier='ME-02 Lower grove', category='Olive grove', toponym='Kato Elies',
         region_name='Messinia, Peloponnese', is_irrigated=True, irrigation_flow=4, is_pdopg_area=True,
         description='Flat grove on the valley floor, about 260 trees per hectare.',
         polygon=('POLYGON((21.90299027 37.08671919,21.90373492 37.08660272,21.90419486 37.08604945,'
                 '21.90397584 37.08507103,21.90309977 37.08519916,21.90309977 37.08573496,21.90299027 37.08625911,'
                 '21.90299027 37.08671919))')),
    dict(key='me3', farm='messinia', identifier='ME-03 Ridge grove', category='Olive grove', toponym='Rachi',
         region_name='Messinia, Peloponnese', is_pdopg_area=True, is_ground_slope=True,
         description='Rain-fed hillside grove, older trees.',
         polygon=('POLYGON((21.90487732 37.10017134,21.90574296 37.10032144,21.90639533 37.09982113,'
                 '21.90655843 37.09902063,21.90586842 37.09842025,21.90519096 37.09852031,21.90481459 37.09927079,'
                 '21.90487732 37.10017134))')),
    dict(key='me4', farm='messinia', identifier='ME-04 Farmyard and sheepfold', category='Farmyard', toponym='Mandri',
         region_name='Messinia, Peloponnese',
         description='The farmstead: house, sheepfold for the small flock, machinery shed and a corner for the compost piles.',
         polygon=('POLYGON((21.90057413 37.09103112,21.9008048 37.09106536,21.90106766 37.09095838,'
                 '21.90108375 37.09060322,21.90083163 37.09057326,21.90068142 37.09077438,21.90057413 37.09103112))')),
    # Puglia, south of Manduria towards Maruggio
    dict(key='pu1', farm='puglia', identifier='PU-01 Primitivo vineyard', category='Vineyard', toponym='Contrada La Macchia',
         region_name='Manduria, Taranto', is_irrigated=True, irrigation_flow=4, is_pdopg_area=True,
         description='Espalier-trained Primitivo on red soil, drip irrigation for dry summers; soil-moisture sensors.',
         polygon=('POLYGON((17.67493644 40.38426258,17.67612467 40.38426258,17.67612467 40.38334644,'
                 '17.67493644 40.38334644,17.67493644 40.38426258))')),
    dict(key='pu2', farm='puglia', identifier='PU-02 Italia table grapes', category='Vineyard', toponym='Contrada Pozzo',
         region_name='Manduria, Taranto', is_irrigated=True, irrigation_flow=6,
         description='Overhead "tendone" trellis under hail netting, drip irrigated.',
         polygon=('POLYGON((17.63956521 40.34993976,17.64098682 40.35014401,17.64112666 40.34972663,'
                 '17.64137136 40.349327,17.63990313 40.3490517,17.63956521 40.34993976))')),
    dict(key='pu3', farm='puglia', identifier='PU-03 Piana wheat field', category='Arable', toponym='Piana',
         region_name='Manduria-Maruggio, Taranto',
         description='Rain-fed red clay soil around a clump of trees; durum wheat in rotation with fallow and legumes.',
         polygon=('POLYGON((17.59742324 40.35699014,17.60069079 40.35600273,17.60024009 40.35542316,'
                 '17.59967672 40.35573441,17.59871899 40.35573441,17.59871899 40.35510118,17.59985982 40.35505825,'
                 '17.59967672 40.35460747,17.59756409 40.35442501,17.59742324 40.35699014))')),
    # Flanders, between Staden and Hooglede
    dict(key='fl1', farm='flanders', identifier='FL-01 Kouter', category='Arable', toponym='Kouter',
         region_name='Staden and Hooglede area, West Flanders', is_nitro_area=True,
         description='Sandy loam, potatoes in a four-year rotation.',
         polygon=('POLYGON ((3.031672 50.955884, 3.034407 50.956421, 3.034453 50.957346, 3.033809 50.957711,'
                 ' 3.031385 50.956149, 3.031672 50.955884))')),
    dict(key='fl2', farm='flanders', identifier='FL-02 Hoogveld', category='Arable', toponym='Hoogveld',
         region_name='Staden and Hooglede area, West Flanders', is_nitro_area=True,
         description='Loam, sugar beet after winter wheat.',
         polygon=('POLYGON ((3.035679 50.957389, 3.037606 50.957649, 3.038347 50.955900, 3.036827 50.954542,'
                 ' 3.035733 50.954381, 3.035679 50.957389))')),
    dict(key='fl3', farm='flanders', identifier='FL-03 Meersen', category='Grassland', toponym='Meersen',
         region_name='Staden and Hooglede area, West Flanders', is_nitro_area=True,
         description='Permanent grassland cut for silage and grazed by the heifers.',
         polygon=('POLYGON((3.05006494 50.96833561,3.05128748 50.9685896,3.05142612 50.96825624,3.05162777 50.96820068,'
                 '3.05193026 50.96730379,3.05046825 50.96714504,3.05006494 50.96833561))')),
    dict(key='fl4', farm='flanders', identifier='FL-04 Bosveld', category='Arable', toponym='Bosveld',
         region_name='Staden and Hooglede area, West Flanders', is_nitro_area=True,
         description='Sandy loam, silage maize.',
         polygon=('POLYGON ((3.031488 50.955787, 3.034661 50.956325, 3.035376 50.954116, 3.031996 50.953913,'
                 ' 3.031488 50.955787))')),
    dict(key='fl5', farm='flanders', identifier='FL-05 Farmyard and dairy barn', category='Farmyard', toponym='Hof',
         region_name='Staden and Hooglede area, West Flanders', is_nitro_area=True,
         description='The farmstead: cubicle barn with the milking robot, silo and silage clamps.',
         polygon=('POLYGON ((3.037710 50.955189, 3.039191 50.955525, 3.039924 50.954923, 3.039601 50.954387,'
                 ' 3.038017 50.954319, 3.037710 50.955189))')),
]
for _p in PARCELS:
    for _k, _v in _PARCEL_DEFAULTS.items():
        _p.setdefault(_k, _v)

# The validity period of every parcel record (the whole 2026 season and beyond).
PARCEL_VALID_FROM = '2025-10-01T00:00:00Z'


def ring_area_m2(ring):
    """Area of a ring of (longitude, latitude) points on the sphere, as OpenLayers getArea measures it."""
    points = ring[:-1] if ring[0] == ring[-1] else ring
    total = 0.0
    lon1, lat1 = points[-1]
    for lon2, lat2 in points:
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
        lon1, lat1 = lon2, lat2
    return abs(total * SPHERE_RADIUS * SPHERE_RADIUS / 2.0)


def wkt_ring(wkt):
    """The (longitude, latitude) points of a single-ring POLYGON written in WKT, as given (closed or not)."""
    match = re.fullmatch(r'\s*POLYGON\s*\(\(\s*(.*?)\s*\)\)\s*', wkt, re.IGNORECASE)
    if not match:
        raise ValueError('not a single-ring POLYGON: %s' % wkt[:60])
    ring = []
    for pair in match.group(1).split(','):
        values = pair.split()
        if len(values) != 2:
            raise ValueError('a point is not "longitude latitude": %r' % pair.strip())
        ring.append((float(values[0]), float(values[1])))
    return ring


def parcel_boundary(parcel):
    """The parcel's traced boundary as a ring of (longitude, latitude), exactly as written in its WKT."""
    if not parcel.get('polygon'):
        raise ValueError('no traced polygon')
    return wkt_ring(parcel['polygon'])


def ring_centroid(ring):
    """Centroid of the ring (planar, in degrees; fine at field size): (latitude, longitude)."""
    points = ring[:-1] if ring[0] == ring[-1] else ring
    a = cx = cy = 0.0
    for i in range(len(points)):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % len(points)]
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    a /= 2.0
    if abs(a) < 1e-15:  # no area (a line or repeated points): the mean point; the checks report the ring
        return (round(sum(y for _, y in points) / len(points), 6), round(sum(x for x, _ in points) / len(points), 6))
    return round(cy / (6 * a), 6), round(cx / (6 * a), 6)


# ---------------------------------------------------------------------------------------------
# Crops (one per cropped parcel)
# ---------------------------------------------------------------------------------------------

CROPS = [
    dict(key='cotton', parcel='th1', name='Cotton', variety='ST 402', stage='BBCH 99', season='2026',
         description='Upland cotton for ginning; delinted seed sown in April.'),
    dict(key='wheat_th', parcel='th2', name='Durum wheat', variety='Simeto', stage='BBCH 99', season='2025-2026',
         description='Autumn-sown durum wheat for pasta semolina.'),
    dict(key='tomato', parcel='th3', name='Tomato', variety='H 1015', stage='BBCH 99', season='2026',
         description='Processing tomato grown on contract for a paste factory; transplanted seedlings.'),
    dict(key='alfalfa', parcel='th4', name='Alfalfa (lucerne)', variety='Ypsilanti', stage='BBCH 91', season='2026',
         description='Third year of the stand, sown in October 2023; cut for hay five to six times a year.'),
    dict(key='olive1', parcel='me1', name='Olive', variety='Koroneiki', stage='BBCH 91', season='2026',
         description='Koroneiki trees for extra virgin olive oil (Kalamata PDO area).'),
    dict(key='olive2', parcel='me2', name='Olive', variety='Koroneiki', stage='BBCH 91', season='2026',
         description='Koroneiki trees for extra virgin olive oil.'),
    dict(key='olive3', parcel='me3', name='Olive', variety='Koroneiki', stage='BBCH 89', season='2026',
         description='Older Koroneiki trees, harvested last each year.'),
    dict(key='primitivo', parcel='pu1', name='Grapes (wine)', variety='Primitivo', stage='BBCH 97', season='2026',
         description='Primitivo di Manduria wine grapes, espalier-trained.'),
    dict(key='italia', parcel='pu2', name='Grapes (table or raisin)', variety='Italia', stage='BBCH 97',
         season='2026', description='Italia table grapes under hail netting.'),
    dict(key='wheat_pu', parcel='pu3', name='Durum wheat', variety='Svevo', stage='BBCH 99', season='2025-2026',
         description='Durum wheat for pasta, sown in early December 2025.'),
    dict(key='potato', parcel='fl1', name='Potato', variety='Fontane', stage='BBCH 99', season='2026',
         description='Processing potatoes for chips and fries.'),
    dict(key='beet', parcel='fl2', name='Sugar beet', variety='Rhizomania-tolerant hybrid', stage='BBCH 99',
         season='2026', description='Sugar beet delivered to the sugar factory in November.'),
    dict(key='grass', parcel='fl3', name='Ryegrass', variety='Perennial ryegrass and white clover mix',
         stage='BBCH 29', season='2026', description='Permanent grassland cut four times for silage.'),
    dict(key='maize', parcel='fl4', name='Maize (silage)', variety='Early silage hybrid (FAO 200)',
         stage='BBCH 99', season='2026', description='Whole-plant silage for the dairy cows.'),
]


# ---------------------------------------------------------------------------------------------
# Machines. Farm Calendar needs a parcel for each one, and an activity may only use machines on
# its own parcel, so each machine sits on the parcel where it is used most.
# ---------------------------------------------------------------------------------------------

MACHINES = [
    # Thessaly
    dict(key='th_tractor', parcel='th1', name='John Deere 6R 150 tractor', machine_type='tractor',
         manufacturer='John Deere', model='6R 150', serial='TH6R150-00417', purchase_date='2022-03-15'),
    dict(key='th_sprayer', parcel='th1', name='Amazone boom sprayer', machine_type='sprayer',
         manufacturer='Amazone', model='UX 4201 Super', serial='UX42-188352', purchase_date='2021-02-10'),
    dict(key='th_drone', parcel='th1', name='DJI M350 RTK drone', machine_type='uav', manufacturer='DJI',
         model='M350 RTK', serial='M350-TH-0091', purchase_date='2024-05-06',
         description='Multispectral camera for vigour maps.'),
    dict(key='th_spreader', parcel='th2', name='Kuhn fertiliser spreader', machine_type='fertiliser_spreader',
         manufacturer='Kuhn', model='Axis 30.2', serial='AX302-55107', purchase_date='2019-09-20'),
    dict(key='th_drill', parcel='th2', name='Väderstad seed drill', machine_type='seeder_planter',
         manufacturer='Väderstad', model='Rapid A 400S', serial='RA400-21986', purchase_date='2018-08-30'),
    dict(key='th_drip', parcel='th3', name='Drip irrigation system', machine_type='irrigation_equipment',
         manufacturer='Netafim', model='Streamline 16 mm drip line', serial='', purchase_date='2023-04-01',
         description='Drip lines every 1.5 m with a sand filter and fertigation pump.'),
    # Messinia
    dict(key='me_tractor', parcel='me1', name='Compact orchard tractor', machine_type='tractor',
         manufacturer='Antonio Carraro', model='Tigre 3800', serial='AC38-07713', purchase_date='2017-11-03'),
    dict(key='me_sprayer', parcel='me1', name='Air-blast sprayer', machine_type='sprayer',
         manufacturer='Hardi', model='Mercury 1000', serial='HM1000-3321', purchase_date='2020-03-12'),
    dict(key='me_shaker', parcel='me1', name='Electric olive shaker', machine_type='orchard_vineyard_equipment',
         manufacturer='Pellenc', model='Olivion', serial='OLV-118204', purchase_date='2021-10-25'),
    dict(key='me_trailer', parcel='me1', name='Farm trailer 3 t', machine_type='trailer_transport',
         manufacturer='', model='', serial='', purchase_date=None,
         description='Second-hand tipping trailer; no make or serial number known.'),
    # Puglia
    dict(key='pu_tractor', parcel='pu1', name='Narrow vineyard tractor', machine_type='tractor',
         manufacturer='New Holland', model='T4.100F', serial='T4F-662045', purchase_date='2020-02-18'),
    dict(key='pu_sprayer', parcel='pu1', name='Vineyard air-blast sprayer', machine_type='sprayer',
         manufacturer='Hardi', model='Zaturn', serial='HZ-24518', purchase_date='2019-04-02'),
    dict(key='pu_weeder', parcel='pu1', name='Under-vine mechanical weeder', machine_type='mechanical_weeder',
         manufacturer='Clemens', model='Radius SL', serial='CR-SL-8841', purchase_date='2022-01-20'),
    dict(key='pu_harvester', parcel='pu1', name='Grape harvester', machine_type='harvester',
         manufacturer='New Holland', model='Braud 9070L', serial='B9070-10372', purchase_date='2018-07-15',
         description='Owned jointly with neighbouring growers of the wine cooperative.'),
    dict(key='pu_drone', parcel='pu1', name='DJI Matrice 30T drone', machine_type='uav', manufacturer='DJI',
         model='Matrice 30T', serial='M30T-PU-0204', purchase_date='2024-03-11',
         description='Thermal and wide camera for canopy and water-stress checks.'),
    # Flanders
    dict(key='fl_tractor', parcel='fl1', name='Fendt 724 Vario tractor', machine_type='tractor',
         manufacturer='Fendt', model='724 Vario', serial='F724-913377', purchase_date='2021-06-01'),
    dict(key='fl_slurry', parcel='fl3', name='Slurry tanker with trailing shoe', machine_type='manure_spreader',
         manufacturer='Joskin', model='Modulo2 11000', serial='JM2-41086', purchase_date='2019-02-14'),
    dict(key='fl_forage', parcel='fl4', name='Self-propelled forage harvester', machine_type='harvester',
         manufacturer='Claas', model='Jaguar 960', serial='JAG960-50213', purchase_date='2016-08-09',
         description='Shared with the neighbouring farm.'),
    dict(key='fl_mixer', parcel='fl5', name='Feed mixer wagon', machine_type='feeding_equipment',
         manufacturer='Trioliet', model='Solomix 2 1600', serial='TS2-77140', purchase_date='2020-11-23'),
    dict(key='fl_robot', parcel='fl5', name='Milking robot', machine_type='milking_robot', manufacturer='Lely',
         model='Astronaut A5', serial='A5-BE-30941', purchase_date='2022-09-05'),
]


# ---------------------------------------------------------------------------------------------
# Animals (generated with a fixed seed, so every run creates the same herd)
# ---------------------------------------------------------------------------------------------

_COW_NAMES = [
    'Bella', 'Roosje', 'Mona', 'Fien', 'Lotte', 'Nora', 'Saar', 'Mira', 'Tess', 'Kaat', 'Flor', 'Jet', 'Lena',
    'Pien', 'Wanda', 'Hilde', 'Greet', 'Anke', 'Bertha', 'Dora', 'Elsje', 'Frida', 'Hanne', 'Ilse', 'Juul',
    'Klara', 'Lieve', 'Marie', 'Nele', 'Odette', 'Paula', 'Rita', 'Sofie', 'Trui',
]

# The ten cows with monthly milk records: (lactation number, calving date in 2026).
_RECORDED_COWS = [
    (1, '2026-06-18'), (1, '2026-07-09'), (2, '2026-03-02'), (2, '2026-04-27'), (2, '2026-05-30'),
    (3, '2026-02-14'), (3, '2026-06-03'), (4, '2026-03-21'), (5, '2026-04-08'), (6, '2026-05-12'),
]


def _ear_tag(rng, used):
    """A fictional Belgian-style ear tag: BE, a check digit and eight digits."""
    while True:
        tag = 'BE %d %04d %04d' % (rng.randint(1, 9), rng.randint(3000, 3999), rng.randint(0, 9999))
        if tag not in used:
            used.add(tag)
            return tag


def _birth_for_lactation(rng, lactation, calving):
    """A birth date that fits a cow in her nth lactation calving on `calving` (first calf at about 24 months)."""
    calving = datetime.date.fromisoformat(calving)
    days = int(730 + 395 * (lactation - 1) + rng.randint(-40, 40))
    return calving - datetime.timedelta(days=days)


def build_animals():
    rng = random.Random(2026)
    used = set()
    animals = []
    names = iter(_COW_NAMES)
    # Lactating cows: the ten recorded ones first, then twelve more.
    for i, (lactation, calving) in enumerate(_RECORDED_COWS):
        birth = _birth_for_lactation(rng, lactation, calving)
        animals.append(dict(key='cow%02d' % (i + 1), parcel='fl5', species='Cattle', breed='Holstein-Friesian',
                            sex=1, name=next(names), national_id=_ear_tag(rng, used), group='Lactating cows',
                            birth=birth.isoformat(), lactation=lactation, calving=calving,
                            description='Lactation %d, calved on %s.' % (lactation, calving)))
    for i in range(12):
        lactation = rng.choice([1, 2, 2, 3, 3, 4])
        calving = (datetime.date(2026, 1, 10) + datetime.timedelta(days=rng.randint(0, 260))).isoformat()
        birth = _birth_for_lactation(rng, lactation, calving)
        animals.append(dict(key='cow%02d' % (len(animals) + 1), parcel='fl5', species='Cattle',
                            breed='Holstein-Friesian', sex=1, name=next(names), national_id=_ear_tag(rng, used),
                            group='Lactating cows', birth=birth.isoformat(),
                            description='Lactation %d, calved on %s.' % (lactation, calving)))
    for i in range(5):
        birth = datetime.date(2018 + i % 4, rng.randint(1, 12), rng.randint(1, 28))
        animals.append(dict(key='cow%02d' % (len(animals) + 1), parcel='fl5', species='Cattle',
                            breed='Holstein-Friesian', sex=1, name=next(names), national_id=_ear_tag(rng, used),
                            group='Dry cows', birth=birth.isoformat(),
                            description='Dried off in the autumn; calving due in the new year.'))
    for i in range(7):
        birth = datetime.date(2023, 3, 1) + datetime.timedelta(days=rng.randint(0, 470))
        animals.append(dict(key='cow%02d' % (len(animals) + 1), parcel='fl5', species='Cattle',
                            breed='Holstein-Friesian', sex=1, name=next(names), national_id=_ear_tag(rng, used),
                            group='Heifers', birth=birth.isoformat(),
                            description='Replacement heifer, grazes FL-03 Meersen in summer.'))
    # Chios sheep: ten ewes and a ram, on the farmyard parcel.
    for i in range(10):
        birth = datetime.date(2019 + i % 6, rng.randint(1, 3), rng.randint(1, 28))
        tag = 'GR %04d %06d' % (4100 + i % 3, rng.randint(100000, 999999))
        animals.append(dict(key='ewe%02d' % (i + 1), parcel='me4', species='Sheep', breed='Chios', sex=1,
                            name='Ewe %d' % (101 + i), national_id=tag, group='Ewes', birth=birth.isoformat(),
                            description='Milking ewe.'))
    animals.append(dict(key='ram01', parcel='me4', species='Sheep', breed='Chios', sex=2, name='Ram 1',
                        national_id='GR 4102 %06d' % rng.randint(100000, 999999), group='Ram',
                        birth='2021-02-11', description='Breeding ram.'))
    return animals


ANIMALS = build_animals()


# ---------------------------------------------------------------------------------------------
# Custom activity types (looked up by name first, so a seed-only run reuses them)
# ---------------------------------------------------------------------------------------------

CUSTOM_TYPES = [
    dict(key='pruning', name='Pruning', category='activity', description='Winter and green pruning of trees and vines.',
         colours=('#E8DCC8', '#7A5C3E', '#3B2A1A')),
    dict(key='soil_sampling', name='Soil sampling', category='activity',
         description='Soil samples taken for laboratory analysis.', colours=('#EADBC8', '#8D6E63', '#3E2723')),
    dict(key='mowing', name='Mowing', category='activity', description='Mowing cover crops, verges and inter-rows.',
         colours=('#DCEDC8', '#558B2F', '#1B3A0F')),
    dict(key='weeding', name='Mechanical weeding', category='activity',
         description='Weed control with a mechanical weeder instead of herbicides.',
         colours=('#E6EE9C', '#827717', '#33300A')),
    dict(key='trap_count', name='Pest trap count', category='observation',
         description='Insects counted in pheromone or food-bait traps.', colours=('#FFE0B2', '#E65100', '#4E2600')),
    dict(key='compost_check', name='Compost measurement', category='observation',
         description='Temperature and moisture readings in a compost pile.', colours=('#D7CCC8', '#5D4037', '#2B1D17')),
    dict(key='frost', name='Frost warning', category='alert', description='Frost expected at crop level.',
         colours=('#E1F5FE', '#0277BD', '#01304F')),
    dict(key='late_blight', name='Late blight risk', category='alert',
         description='Weather favours late blight (Phytophthora infestans) infection.',
         colours=('#FCE4EC', '#AD1457', '#4A0624')),
]


# ---------------------------------------------------------------------------------------------
# Catalogue products, found at run time by searching the Fertilisers and Pesticides catalogues.
# Only imported registry entries are used, never invented ones.
#
# Fertilisers come from the Italian register: the name is the trade name ("AUREA 46"), the active
# substance holds the legal type in Italian after " - " ("All. 1.2.1.17 - Urea") and the N-P-K text is
# always "0.00". So a role is matched on the type: `type` must match it, `avoid` (type or name) makes
# an entry a last resort, an `exact` type is preferred, then a name matching `prefer`. All the role's
# terms are searched and the best entry over all of them wins. Double quotes keep a phrase together in
# Farm Calendar's search. When nothing fits, `fallback` names the role whose product is used instead
# (its rate times `fallback_rate`).
#
# Pesticides: the active substance is the substance itself ("COPPER OXYCHLORIDE", several joined by
# "|"); the first term that finds an entry containing `must` wins, single-substance entries first.
# ---------------------------------------------------------------------------------------------

# Active substances not approved in the EU by 2026 (non-renewed); products containing them are skipped.
BANNED_SUBSTANCES = [
    'MANCOZEB', 'MANEB', 'METIRAM', 'PROPINEB', 'CHLOROTHALONIL', 'CHLORPYRIFOS', 'DIMETHOATE', 'IMIDACLOPRID',
    'THIACLOPRID', 'CLOTHIANIDIN', 'THIAMETHOXAM', 'DIQUAT', 'GLUFOSINATE', 'IPRODIONE', 'LINURON',
    'METHIOCARB', 'INDOXACARB', 'FAMOXADONE', 'BENTHIAVALICARB', 'TRIFLUSULFURON',
]

_LIQUID = r'sospension|soluzion|fluid|liquid'

PRODUCT_ROLES = {
    # Fertilisers (Italian register types)
    'urea': dict(catalogue='Fertilizers', label='urea 46 %',
                 terms=['"1.2.1.17 - Urea"', '"- Urea"', 'Urea 46'],
                 type=r'^urea\b', exact=['urea'], prefer=r'46',
                 avoid=r'formaldeid|butil|inibitor|' + _LIQUID),
    'npk': dict(catalogue='Fertilizers', label='NPK compound (mineral)',
                terms=['"Concime NPK" 15-15-15', '"Concime NPK" 20-10-10', '"Concime NPK" 12-12-17',
                       '"Concime NPK" 10-5-5', '"- Concime NPK"'],
                type=r'\bNPK\b', exact=['concime npk'], prefer=r'\b\d{1,2}-\d{1,2}-\d{1,2}\b',
                avoid=r'organo|CDU|IBDU|contenente|fogliar|idrosolubil|' + _LIQUID),
    'dap': dict(catalogue='Fertilizers', label='diammonium phosphate 18-46-0',
                terms=['"Fosfato biammonico"', '"Fosfato diammonico"', '"Concimi NP"', '"Concime NP"', '18-46', '18.46'],
                type=r'^fosfato (bi|di)ammonico|^concim[ei] NP(?!K)\b', exact=['fosfato biammonico', 'fosfato diammonico'],
                prefer=r'18[-.]46', avoid=r'organo|' + _LIQUID, fallback='npk', fallback_rate=1.0),
    'can': dict(catalogue='Fertilizers', label='calcium ammonium nitrate',
                terms=['"Nitrato ammonico calcareo"', '"- Nitrato ammonico"', '"Nitrato ammoniacale"',
                       '"Nitrato di calcio e ammonio"', 'nitrato calcio ammonio'],
                type=r'^nitrato (ammonico|ammoniacale|di ammonio|di calcio e (di )?ammonio)',
                exact=['nitrato ammonico calcareo', 'nitrato di calcio e ammonio'], prefer=r'\b2[67]\b|CAN',
                avoid=r'urea|solfo|organo|' + _LIQUID,
                fallback='urea', fallback_rate=0.6),  # 27 % N instead of 46 %: 0.6 times the rate
    'k_sulphate': dict(catalogue='Fertilizers', label='potassium sulphate',
                       terms=['"- Solfato di potassio"', '"Solfato di potassio"'],
                       type=r'^solfato di potassio\b', exact=['solfato di potassio'], prefer=r'0-0-5\d|\bSOP\b',
                       avoid=r'magnesio|organo|' + _LIQUID),
    'k_nitrate': dict(catalogue='Fertilizers', label='potassium nitrate',
                      terms=['"- Nitrato potassico"', '"Nitrato potassico"', '"Nitrato di potassio"'],
                      type=r'^nitrato (potassico|di potassio)\b', exact=['nitrato potassico', 'nitrato di potassio'],
                      prefer=r'13-0-4\d', avoid=r'sodico|magnesio|calcio|organo|' + _LIQUID,
                      fallback='k_sulphate', fallback_rate=1.0),
    # Pesticides, by active substance.
    'sulphur': dict(catalogue='Pesticides', label='sulphur (powdery mildew)', terms=['SULPHUR', 'ZOLFO', 'SULFUR'],
                    must=[r'SULPHUR|SULFUR|\bZOLFO\b']),
    'copper': dict(catalogue='Pesticides', label='copper (downy mildew, olive leaf spot)',
                   terms=['COPPER OXYCHLORIDE', 'OSSICLORURO', 'COPPER HYDROXIDE', 'COPPER'], must=[r'COPPER|\bRAME\b']),
    'glyphosate': dict(catalogue='Pesticides', label='glyphosate (pre-sowing)', terms=['GLYPHOSATE', 'GLIFOSATE'],
                       must=['GLYPHOSATE|GLIFOSATE']),
    'late_blight': dict(catalogue='Pesticides', label='late blight fungicide',
                        terms=['FLUAZINAM', 'MANDIPROPAMID', 'CYAZOFAMID', 'AMETOCTRADIN'],
                        must=['FLUAZINAM|MANDIPROPAMID|CYAZOFAMID|AMETOCTRADIN']),
    'fly_bait': dict(catalogue='Pesticides', label='olive fruit fly bait', terms=['SPINOSAD', 'DELTAMETHRIN'],
                     must=['SPINOSAD|DELTAMETHRIN']),
    'caterpillar': dict(catalogue='Pesticides', label='caterpillar insecticide (Tuta absoluta, bollworm)',
                        terms=['CHLORANTRANILIPROLE', 'EMAMECTIN', 'SPINOSAD'],
                        must=['CHLORANTRANILIPROLE|EMAMECTIN|SPINOSAD']),
    'cereal_fungicide': dict(catalogue='Pesticides', label='cereal fungicide (rusts, Septoria)',
                             terms=['TEBUCONAZOLE', 'PROTHIOCONAZOLE', 'AZOXYSTROBIN'],
                             must=['TEBUCONAZOLE|PROTHIOCONAZOLE|AZOXYSTROBIN']),
    'beet_fungicide': dict(catalogue='Pesticides', label='sugar beet fungicide (Cercospora)',
                           terms=['DIFENOCONAZOLE', 'AZOXYSTROBIN', 'TEBUCONAZOLE'],
                           must=['DIFENOCONAZOLE|AZOXYSTROBIN|TEBUCONAZOLE']),
}

# Rates for crop protection when the product found is in another formulation than usual.
SUBSTANCE_RATES = {
    'FLUAZINAM': (0.4, 'l/ha'), 'MANDIPROPAMID': (0.6, 'l/ha'), 'CYAZOFAMID': (0.5, 'l/ha'),
    'EMAMECTIN': (1.5, 'kg/ha'), 'CHLORANTRANILIPROLE': (0.15, 'l/ha'),
}


# ---------------------------------------------------------------------------------------------
# Activities. Times are UTC; "planned" ones lie after RUN_DATE.
# ---------------------------------------------------------------------------------------------

ACTIVITIES = []


def _ts(day, hm):
    return '%sT%s:00Z' % (day, hm)


def add(kind, parcel, day, title, start='06:30', hours=3.0, end_day=None, **fields):
    """One calendar entry. `end_day` makes it span several days (ending at the same time of day + hours)."""
    begin = datetime.datetime.fromisoformat('%s %s' % (day, start))
    finish = datetime.datetime.fromisoformat('%s %s' % (end_day or day, start)) + datetime.timedelta(hours=hours)
    entry = dict(kind=kind, parcel=parcel, title=title, start=begin.strftime('%Y-%m-%dT%H:%M:00Z'),
                 end=finish.strftime('%Y-%m-%dT%H:%M:00Z'), **fields)
    entry.setdefault('key', 'a%03d' % (len(ACTIVITIES) + 1))
    ACTIVITIES.append(entry)
    return entry


def season(parcel, crop, start_day, end_day, who, season_name):
    add('start', parcel, start_day, 'Start of cultivation: %s' % season_name, hours=1, crop=crop, season=season_name,
        responsible=who, details='Cultivation cycle opened for the %s season.' % season_name)
    return lambda: add('end', parcel, end_day, 'End of cultivation: %s' % season_name, hours=1, crop=crop,
                       season=season_name, responsible=who, details='Cultivation cycle closed after harvest.')


def stage(parcel, crop, day, code, note=''):
    add('growth', parcel, day, 'Growth stage %s' % code, start='08:00', hours=0.5, crop=crop, stage=code,
        details=('%s. %s' % (BBCH_STAGES[code], note)).strip())


# Thessaly ------------------------------------------------------------------------------------
TH_OWNER, TH_WORKER, TH_AGRONOMIST = 'Dimitris Karalis', 'Eleni Karali', 'Farm agronomist'

# TH-01 cotton
end_cotton = season('th1', 'cotton', '2026-03-24', '2026-10-21', TH_OWNER, '2026')
add('protect', 'th1', '2026-04-06', 'Pre-sowing burn-down with glyphosate', product='glyphosate', rate=3.0,
    unit='l/ha', machines=['th_tractor', 'th_sprayer'], responsible=TH_WORKER,
    details='Stale seedbed treatment before sowing, 200 l/ha water.')
add('fert', 'th1', '2026-04-10', 'Basal NPK before sowing', product='npk', rate=300, unit='kg/ha',
    method='Broadcast and incorporated', machines=['th_tractor'], responsible=TH_WORKER)
add('planting', 'th1', '2026-04-22', 'Sowing cotton ST 402', hours=9, crop='cotton', planting_from='Seed',
    rate=22, unit='kg/ha', area=True, machines=['th_tractor'], responsible=TH_OWNER,
    details='Delinted seed, 96 cm rows, about 12 seeds per metre.')
stage('th1', 'cotton', '2026-05-18', 'BBCH 12')
add('fert', 'th1', '2026-06-04', 'Top dressing with urea', product='urea', rate=150, unit='kg/ha',
    method='Side-dressed before ridging', machines=['th_tractor'], responsible=TH_WORKER)
for d, mm in [('2026-06-18', 450), ('2026-07-06', 500), ('2026-07-24', 500), ('2026-08-12', 450)]:
    add('irrig', 'th1', d, 'Irrigation, travelling sprinkler', start='05:00', hours=20, amount=mm,
        system='sprinkler', responsible=TH_WORKER)
stage('th1', 'cotton', '2026-07-06', 'BBCH 61', 'First white flowers on the lower branches.')
add('vigour', 'th1', '2026-07-10', 'Drone vigour map (NDVI)', start='09:00', hours=1, area=True,
    property='NDVI', value='0.78', value_unit='index',
    details='Flight with the DJI M350 RTK; uniform canopy, slightly weaker strip along the east edge.')
add('obs', 'th1', '2026-07-14', 'Pink bollworm trap count', custom_type='trap_count', start='07:00', hours=0.5,
    property='Pectinophora gossypiella moths per trap per week', value='3', value_unit='moths/trap/week')
add('protect', 'th1', '2026-07-20', 'Bollworm control', product='caterpillar', rate=0.15, unit='l/ha',
    machines=['th_tractor', 'th_sprayer'], responsible=TH_WORKER,
    details='Helicoverpa armigera eggs above threshold on 6 of 20 plants checked.')
add('stress', 'th1', '2026-07-23', 'Water stress check', start='11:00', hours=1, crop='cotton',
    property='Midday leaf water potential', value='-1.9', value_unit='MPa',
    details='Mild stress before the next irrigation.')
add('obs', 'th1', '2026-08-04', 'Pink bollworm trap count', custom_type='trap_count', start='07:00', hours=0.5,
    property='Pectinophora gossypiella moths per trap per week', value='7', value_unit='moths/trap/week')
stage('th1', 'cotton', '2026-09-08', 'BBCH 85', 'About 60 % of bolls open.')
add('yieldpred', 'th1', '2026-09-10', 'Yield estimate before picking', start='09:00', hours=1, area=True,
    property='Expected seed cotton yield', value='4.0', value_unit='t/ha')
add('harvest', 'th1', '2026-09-28', 'Cotton picking', end_day='2026-10-02', hours=10, crop='cotton',
    yield_per_ha=4.1, area=True, responsible='Harvest contractor',
    details='Seed cotton picked by a contractor and delivered to the gin; 4.1 t/ha.')
add('generic', 'th1', '2026-11-12', 'Soil sampling after cotton', custom_type='soil_sampling', hours=4,
    responsible=TH_AGRONOMIST, details='20 cores per composite sample, 0-30 cm, for N, P, K and organic matter.')
end_cotton()

# TH-02 durum wheat (2025-2026 season)
end_wheat = season('th2', 'wheat_th', '2025-10-27', '2026-06-26', TH_OWNER, '2025-2026')
add('fert', 'th2', '2025-11-03', 'Basal phosphorus fertiliser before sowing', product='dap', rate=180, unit='kg/ha',
    method='Broadcast', machines=['th_spreader'], responsible=TH_WORKER)
add('planting', 'th2', '2025-11-10', 'Sowing durum wheat Simeto', hours=8, crop='wheat_th', planting_from='Seed',
    rate=200, unit='kg/ha', area=True, machines=['th_drill'], responsible=TH_OWNER,
    details='Certified seed, 15 cm rows.')
stage('th2', 'wheat_th', '2026-01-22', 'BBCH 21')
add('fert', 'th2', '2026-02-16', 'First top dressing with urea', product='urea', rate=180, unit='kg/ha',
    method='Broadcast', machines=['th_spreader'], responsible=TH_WORKER)
stage('th2', 'wheat_th', '2026-03-09', 'BBCH 30')
add('fert', 'th2', '2026-03-12', 'Second nitrogen top dressing', product='can', rate=150,
    unit='kg/ha', method='Broadcast', machines=['th_spreader'], responsible=TH_WORKER)
add('stress', 'th2', '2026-04-08', 'Yellow rust scouting', start='09:00', hours=1, crop='wheat_th',
    property='Yellow rust incidence on flag leaf minus one', value='5', value_unit='%',
    details='First pustules in the wetter south-west corner.')
add('protect', 'th2', '2026-04-14', 'Fungicide against rusts and Septoria', product='cereal_fungicide', rate=1.0,
    unit='l/ha', responsible='Spraying contractor', details='Contractor sprayer, 200 l/ha water.')
stage('th2', 'wheat_th', '2026-04-27', 'BBCH 65')
add('harvest', 'th2', '2026-06-18', 'Combining durum wheat', end_day='2026-06-19', hours=10, crop='wheat_th',
    yield_per_ha=4.6, area=True, responsible='Harvest contractor',
    details='4.6 t/ha at 12 % moisture, protein 13.8 %.')
end_wheat()

# TH-03 processing tomato
end_tomato = season('th3', 'tomato', '2026-03-20', '2026-08-31', TH_OWNER, '2026')
add('fert', 'th3', '2026-04-06', 'Basal NPK before transplanting', product='npk', rate=400, unit='kg/ha',
    method='Broadcast and incorporated', responsible=TH_WORKER)
add('planting', 'th3', '2026-04-23', 'Transplanting tomato H 1015', end_day='2026-04-24', hours=9, crop='tomato',
    planting_from='Seedlings', rate=30000, unit='plants/ha', area=True, responsible=TH_OWNER,
    details='Nursery plug plants in twin rows on 1.5 m beds.')
for d, m3 in [('2026-05-12', 250), ('2026-06-02', 380), ('2026-06-23', 450), ('2026-07-14', 480), ('2026-08-04', 400)]:
    add('irrig', 'th3', d, 'Drip irrigation', start='04:30', hours=8, amount=m3, system='drip',
        machines=['th_drip'], responsible=TH_WORKER)
stage('th3', 'tomato', '2026-06-01', 'BBCH 61')
add('fert', 'th3', '2026-06-05', 'Fertigation with nitrogen and potassium', product='k_nitrate', rate=100,
    unit='kg/ha', method='Fertigation through the drip lines', machines=['th_drip'], responsible=TH_WORKER)
add('alert', 'th3', '2026-06-09', 'Late blight risk after rain', custom_type='late_blight', hours=72,
    severity='moderate', details='Two wet days at 18-22 °C; check the lower leaves and protect the crop.')
add('protect', 'th3', '2026-06-11', 'Copper spray after the blight warning', product='copper', rate=2.0,
    unit='kg/ha', responsible=TH_WORKER, details='Preventive spray, 600 l/ha water.')
add('obs', 'th3', '2026-06-15', 'Tuta absoluta trap count', custom_type='trap_count', start='07:00', hours=0.5,
    property='Tuta absoluta moths per trap per week', value='18', value_unit='moths/trap/week')
add('protect', 'th3', '2026-06-18', 'Tomato leaf miner control', product='caterpillar', rate=0.15,
    unit='l/ha', responsible=TH_WORKER, details='Mines on 8 % of leaves; spray in the evening.')
add('fert', 'th3', '2026-06-26', 'Fertigation with potassium sulphate', product='k_sulphate', rate=120,
    unit='kg/ha', method='Fertigation through the drip lines', machines=['th_drip'], responsible=TH_WORKER)
add('obs', 'th3', '2026-07-06', 'Tuta absoluta trap count', custom_type='trap_count', start='07:00', hours=0.5,
    property='Tuta absoluta moths per trap per week', value='6', value_unit='moths/trap/week')
add('protect', 'th3', '2026-07-08', 'Sulphur against powdery mildew', product='sulphur', rate=3.0,
    unit='kg/ha', responsible=TH_WORKER, details='Leveillula taurica spots on older leaves.')
stage('th3', 'tomato', '2026-07-21', 'BBCH 81')
add('harvest', 'th3', '2026-08-10', 'Machine harvest of processing tomato', end_day='2026-08-14', hours=11,
    crop='tomato', yield_per_ha=92, area=True, responsible='Harvest contractor',
    details='Delivered to the factory; 92 t/ha, 5.1 °Brix.')
end_tomato()

# TH-04 alfalfa
end_alfalfa = season('th4', 'alfalfa', '2026-02-20', '2026-10-30', TH_OWNER, '2026')
add('fert', 'th4', '2026-02-25', 'Phosphorus and potassium dressing', product='npk', rate=250, unit='kg/ha',
    method='Broadcast', responsible=TH_WORKER, details='Low-nitrogen compound for the established stand.')
for i, (d, t) in enumerate([('2026-04-27', 2.8), ('2026-06-01', 3.1), ('2026-07-08', 2.9), ('2026-08-14', 2.6),
                            ('2026-09-28', 2.0)]):
    add('harvest', 'th4', d, 'Alfalfa hay, cut %d' % (i + 1), end_day=None, hours=10, crop='alfalfa',
        yield_per_ha=t, area=True, production_unit='t hay', responsible=TH_WORKER,
        details='Hay baled at 15 %% moisture; %.1f t/ha.' % t)
for d in ['2026-06-08', '2026-08-16']:
    add('irrig', 'th4', d, 'Irrigation after cutting', start='05:00', hours=22, amount=550, system='sprinkler',
        responsible=TH_WORKER)
stage('th4', 'alfalfa', '2026-05-28', 'BBCH 61', 'Cut at early flowering.')
end_alfalfa()

# Messinia -------------------------------------------------------------------------------------
ME_OWNER, ME_WORKER = 'Giorgos Antonopoulos', 'Maria Antonopoulou'

def olive_season(parcel, crop, trees_note, end_day):
    """The start of an olive season (pruning, fertiliser, spring copper); returns its end and the sprayer used."""
    end_olive = season(parcel, crop, '2026-01-12', end_day, ME_OWNER, '2026')
    add('generic', parcel, '2026-02-16', 'Winter pruning', custom_type='pruning', end_day='2026-02-20', hours=7,
        responsible=ME_OWNER, details='Opening the centre of the trees; prunings shredded in the grove.')
    machines = ['me_tractor', 'me_sprayer'] if parcel == 'me1' else []
    add('fert', parcel, '2026-02-26', 'Spring fertiliser', product='npk', rate=300, unit='kg/ha',
        method='Spread under the canopy', machines=['me_tractor'] if parcel == 'me1' else [],
        responsible=ME_WORKER, details=trees_note)
    add('protect', parcel, '2026-03-25', 'Copper spray against olive leaf spot', product='copper', rate=3.0,
        unit='kg/ha', machines=machines, responsible=ME_WORKER, details='Peacock spot (Venturia oleaginea) prevention.')
    return end_olive, machines

end_m1, _ = olive_season('me1', 'olive1', 'About 1.2 kg per tree.', '2026-11-27')
stage('me1', 'olive1', '2026-04-20', 'BBCH 51')
add('generic', 'me1', '2026-04-29', 'Mowing the cover crop', custom_type='mowing', hours=6,
    machines=['me_tractor'], responsible=ME_WORKER, details='Flail mower between the terraces.')
stage('me1', 'olive1', '2026-05-16', 'BBCH 65')
for d, n in [('2026-07-16', 3), ('2026-08-03', 9), ('2026-08-17', 14), ('2026-09-15', 22)]:
    add('obs', 'me1', d, 'Olive fruit fly trap count', custom_type='trap_count', start='06:30', hours=0.5,
        property='Bactrocera oleae adults per McPhail trap per week', value=str(n), value_unit='flies/trap/week')
for d in ['2026-07-08', '2026-07-29', '2026-08-19']:
    add('irrig', 'me1', d, 'Drip irrigation', start='04:00', hours=10, amount=180, system='drip',
        responsible=ME_WORKER)
add('protect', 'me1', '2026-08-20', 'Bait spray against olive fruit fly', product='fly_bait', rate=1.0,
    unit='l/ha', machines=['me_tractor', 'me_sprayer'], responsible=ME_WORKER,
    details='Spot bait spray on alternate rows after the catch rose above 10 per trap.')
stage('me1', 'olive1', '2026-09-02', 'BBCH 79')
add('protect', 'me1', '2026-09-18', 'Second bait spray against olive fruit fly', product='fly_bait', rate=1.0,
    unit='l/ha', machines=['me_tractor', 'me_sprayer'], responsible=ME_WORKER)
add('protect', 'me1', '2026-10-26', 'Autumn copper spray', product='copper', rate=3.0, unit='kg/ha',
    machines=['me_tractor', 'me_sprayer'], responsible=ME_WORKER, details='Before the autumn rains.')
add('harvest', 'me1', '2026-11-09', 'Olive harvest', end_day='2026-11-13', hours=8, crop='olive1', yield_per_ha=5.0,
    area=True, machines=['me_shaker', 'me_trailer'], responsible=ME_OWNER,
    details='Electric shakers onto nets; olives to the mill the same day. Oil yield about 21 %.')
end_m1()
add('animal', 'me1', '2026-12-15', 'Move the flock into the Upper grove (planned)', start='08:00', hours=2,
    responsible=ME_WORKER, planned=True, details='Planned: the ewes graze the understorey after the harvest.')

end_m2, _ = olive_season('me2', 'olive2', 'About 1.0 kg per tree.', '2026-12-01')
for d, n in [('2026-07-16', 2), ('2026-08-17', 12), ('2026-09-15', 18), ('2026-10-13', 6)]:
    add('obs', 'me2', d, 'Olive fruit fly trap count', custom_type='trap_count', start='07:00', hours=0.5,
        property='Bactrocera oleae adults per McPhail trap per week', value=str(n), value_unit='flies/trap/week')
add('stress', 'me2', '2026-08-12', 'Drought stress check', start='12:00', hours=1, crop='olive2',
    property='Midday stem water potential', value='-3.1', value_unit='MPa',
    details='Leaves curling on the south side; irrigation advanced.')
add('irrig', 'me2', '2026-08-13', 'Drip irrigation', start='04:00', hours=10, amount=200, system='drip',
    responsible=ME_WORKER)
add('protect', 'me2', '2026-08-21', 'Bait spray against olive fruit fly', product='fly_bait', rate=1.0,
    unit='l/ha', responsible=ME_WORKER)
add('protect', 'me2', '2026-10-27', 'Autumn copper spray', product='copper', rate=3.0, unit='kg/ha',
    responsible=ME_WORKER)
add('harvest', 'me2', '2026-11-23', 'Olive harvest', end_day='2026-11-26', hours=8, crop='olive2',
    yield_per_ha=4.3, area=True, responsible=ME_OWNER, details='Hand-held shakers; oil yield about 20 %.')
end_m2()

end_m3, _ = olive_season('me3', 'olive3', 'About 1.5 kg per tree.', '2026-12-18')
add('alert', 'me3', '2026-02-11', 'Frost on the ridge', custom_type='frost', hours=48, severity='minor',
    details='Down to -2 °C expected before dawn; little risk for dormant olives.')
for d, n in [('2026-08-17', 10), ('2026-09-15', 25)]:
    add('obs', 'me3', d, 'Olive fruit fly trap count', custom_type='trap_count', start='07:30', hours=0.5,
        property='Bactrocera oleae adults per McPhail trap per week', value=str(n), value_unit='flies/trap/week')
add('protect', 'me3', '2026-09-17', 'Bait spray against olive fruit fly', product='fly_bait', rate=1.0,
    unit='l/ha', responsible=ME_WORKER)
add('disease', 'me3', '2026-11-05', 'Olive leaf spot found', start='10:00', hours=2, area=True, area_share=0.15,
    property='Leaves with peacock spot lesions', value='12', value_unit='%',
    details='Mostly on the north-facing lower canopy; copper spray planned after harvest.')
stage('me3', 'olive3', '2026-11-06', 'BBCH 85')
add('harvest', 'me3', '2026-12-09', 'Olive harvest (planned)', end_day='2026-12-12', hours=8, crop='olive3',
    yield_per_ha=3.6, area=True, responsible=ME_OWNER, planned=True,
    details='Planned: hand-held shakers, about 3.6 t/ha expected.')
add('end', 'me3', '2026-12-18', 'End of cultivation: 2026 (planned)', hours=1, crop='olive3', season='2026',
    responsible=ME_OWNER, planned=True, details='Planned: close the 2026 cycle after the harvest.')

# Sheep (on the farmyard parcel)
add('animal', 'me4', '2026-03-10', 'Flock vaccination against enterotoxaemia', start='08:00', hours=2,
    responsible='Veterinarian', details='All ewes and the ram; booster due in September.')
add('animal', 'me4', '2026-05-19', 'Shearing', start='07:00', hours=4, responsible='Shearing team',
    details='Ten ewes and the ram shorn; wool sold to a cooperative.')
add('animal', 'me4', '2026-09-08', 'Vet visit and booster vaccination', start='08:00', hours=2,
    responsible='Veterinarian', details='Body condition scored before mating; booster given.')

# Compost from olive pomace (farmyard parcel)
add('compost', 'me4', '2026-01-14', 'Compost pile from 2025 olive pomace', key='pile1', end_day='2026-06-30',
    hours=1, pile='Pomace pile 2026-A', responsible=ME_OWNER,
    details='Two-phase olive mill pomace mixed with leaves, sheep manure and straw.')
add('compost_add', 'me4', '2026-01-14', 'Raw materials for the pomace pile', parent='pile1', hours=5,
    materials=[('Olive pomace', 8.0, 't'), ('Olive leaves', 1.0, 't'), ('Sheep manure', 3.0, 't')],
    responsible=ME_WORKER)
add('compost_add', 'me4', '2026-02-04', 'Straw added to the pomace pile', parent='pile1', hours=3,
    materials=[('Olive pomace', 4.0, 't'), ('Wheat straw', 1.0, 't')], responsible=ME_WORKER,
    details='Straw to open up the wet pomace.')
for d in ['2026-02-02', '2026-03-02', '2026-04-13', '2026-05-11']:
    add('compost_turn', 'me4', d, 'Turning the pomace pile', parent='pile1', hours=2, responsible=ME_WORKER)
for d, temp in [('2026-02-03', 63), ('2026-03-02', 57), ('2026-04-14', 42)]:
    add('compost_obs', 'me4', d, 'Pile temperature', parent='pile1', custom_type='compost_check', start='09:00',
        hours=0.25, property='Temperature at 50 cm depth', value=str(temp), value_unit='°C')
add('compost_irrig', 'me4', '2026-03-17', 'Watering the pomace pile', parent='pile1', hours=1, amount=6,
    amount_unit='m3', system='sprinkler', responsible=ME_WORKER, details='Moisture had dropped to 40 %.')
add('compost', 'me4', '2026-11-20', 'Compost pile from 2026 olive pomace', key='pile2', end_day='2027-05-31',
    hours=1, pile='Pomace pile 2026-B', responsible=ME_OWNER,
    details="New pile from this season's pomace.")
add('compost_add', 'me4', '2026-11-20', 'Raw materials for the new pile', parent='pile2', hours=5,
    materials=[('Olive pomace', 10.0, 't'), ('Olive leaves', 0.8, 't'), ('Sheep manure', 3.0, 't')],
    responsible=ME_WORKER)
add('compost_turn', 'me4', '2026-11-30', 'First turning of the new pile', parent='pile2', hours=2,
    responsible=ME_WORKER)
add('compost_obs', 'me4', '2026-12-01', 'Pile temperature', parent='pile2', custom_type='compost_check',
    start='09:00', hours=0.25, property='Temperature at 50 cm depth', value='61', value_unit='°C')
add('compost_turn', 'me4', '2026-12-11', 'Second turning of the new pile (planned)', parent='pile2', hours=2,
    responsible=ME_WORKER, planned=True)

# Puglia ----------------------------------------------------------------------------------------
PU_OWNER, PU_WORKER = 'Francesca De Santis', 'Luca Morelli'
PU_VINE = ['pu_tractor', 'pu_sprayer']

end_prim = season('pu1', 'primitivo', '2026-01-15', '2026-10-15', PU_OWNER, '2026')
add('generic', 'pu1', '2026-01-19', 'Winter pruning', custom_type='pruning', end_day='2026-01-30', hours=7,
    responsible=PU_WORKER, details='Spur pruning, two buds per spur.')
add('fert', 'pu1', '2026-03-04', 'Spring NPK', product='npk', rate=250, unit='kg/ha', method='Broadcast in the rows',
    machines=['pu_tractor'], responsible=PU_WORKER)
stage('pu1', 'primitivo', '2026-03-30', 'BBCH 09', 'Bud burst (BBCH 09 on the grapevine scale).')
add('generic', 'pu1', '2026-04-15', 'Under-vine weeding', custom_type='weeding', hours=7,
    machines=['pu_tractor', 'pu_weeder'], responsible=PU_WORKER)
for i, d in enumerate(['2026-04-21', '2026-05-06', '2026-05-26', '2026-06-16']):
    add('protect', 'pu1', d, 'Sulphur against powdery mildew', product='sulphur', rate=4.0, unit='kg/ha',
        machines=PU_VINE, responsible=PU_WORKER, details='Spray %d of the season.' % (i + 1))
for d in ['2026-05-13', '2026-06-04', '2026-06-24']:
    add('protect', 'pu1', d, 'Copper against downy mildew', product='copper', rate=2.0, unit='kg/ha',
        machines=PU_VINE, responsible=PU_WORKER)
stage('pu1', 'primitivo', '2026-05-21', 'BBCH 65')
add('disease', 'pu1', '2026-06-02', 'Downy mildew oil spots', start='08:30', hours=2, area=True, area_share=0.05,
    property='Leaves with downy mildew oil spots', value='2', value_unit='%',
    details='A few oil spots in the low corner after rain; copper interval shortened.')
add('generic', 'pu1', '2026-06-08', 'Under-vine weeding', custom_type='weeding', hours=7,
    machines=['pu_tractor', 'pu_weeder'], responsible=PU_WORKER)
add('vigour', 'pu1', '2026-06-20', 'Drone canopy vigour survey', start='09:30', hours=1, area=True,
    property='NDVI', value='0.62', value_unit='index', details='Flight with the DJI Matrice 30T.')
for d in ['2026-07-06', '2026-07-21', '2026-08-04']:
    add('irrig', 'pu1', d, 'Deficit drip irrigation', start='04:00', hours=8, amount=160, system='drip',
        responsible=PU_WORKER, details='Soil moisture below 18 % at 30 cm.')
stage('pu1', 'primitivo', '2026-07-16', 'BBCH 81', 'Veraison.')
add('yieldpred', 'pu1', '2026-07-30', 'Bunch count and yield estimate', start='08:00', hours=3, area=True,
    property='Expected grape yield', value='9.8', value_unit='t/ha')
add('harvest', 'pu1', '2026-08-28', 'Primitivo harvest', end_day='2026-09-02', hours=9, crop='primitivo',
    yield_per_ha=9.6, area=True, machines=['pu_tractor', 'pu_harvester'], responsible=PU_OWNER,
    details='Machine harvested at night; 24.5 °Brix.')
end_prim()
add('generic', 'pu1', '2026-12-14', 'Winter pruning (planned)', custom_type='pruning', end_day='2026-12-19',
    hours=7, responsible=PU_WORKER, planned=True, details='Planned: spur pruning of the Primitivo.')

end_italia = season('pu2', 'italia', '2026-01-20', '2026-11-10', PU_OWNER, '2026')
add('generic', 'pu2', '2026-02-09', 'Winter pruning', custom_type='pruning', end_day='2026-02-20', hours=7,
    responsible=PU_WORKER, details='Cane pruning on the tendone.')
add('fert', 'pu2', '2026-03-10', 'Spring NPK', product='npk', rate=300, unit='kg/ha', method='Broadcast',
    responsible=PU_WORKER)
add('alert', 'pu2', '2026-03-27', 'Late frost at bud burst', custom_type='frost', hours=60, severity='moderate',
    details='-1 °C forecast in the hollow; antifrost sprinklers on stand-by.')
stage('pu2', 'italia', '2026-04-02', 'BBCH 09')
for d in ['2026-04-28', '2026-05-20', '2026-06-15']:
    add('protect', 'pu2', d, 'Sulphur against powdery mildew', product='sulphur', rate=4.0, unit='kg/ha',
        responsible=PU_WORKER)
for d in ['2026-05-08', '2026-06-01']:
    add('protect', 'pu2', d, 'Copper against downy mildew', product='copper', rate=2.0, unit='kg/ha',
        responsible=PU_WORKER)
add('sprayrec', 'pu2', '2026-06-10', 'Spraying advice: powdery mildew', start='08:00', hours=1, area=True,
    product='sulphur', property='Powdery mildew risk index', value='High', value_unit=None,
    details='Warm nights and high humidity under the netting: keep the 14-day sulphur interval.')
add('fert', 'pu2', '2026-06-18', 'Potassium sulphate for berry colour and sugar', product='k_sulphate',
    rate=150, unit='kg/ha', method='Fertigation', responsible=PU_WORKER)
for d, m3 in [('2026-06-05', 350), ('2026-06-29', 450), ('2026-07-22', 480), ('2026-08-17', 400)]:
    add('irrig', 'pu2', d, 'Drip irrigation', start='03:30', hours=9, amount=m3, system='drip', responsible=PU_WORKER)
stage('pu2', 'italia', '2026-08-03', 'BBCH 81')
add('harvest', 'pu2', '2026-09-22', 'Table grape harvest', end_day='2026-10-09', hours=8, crop='italia',
    yield_per_ha=27, area=True, responsible=PU_OWNER, details='Hand picked and packed in the field; 27 t/ha.')
end_italia()
add('generic', 'pu2', '2027-01-11', 'Winter pruning (planned)', custom_type='pruning', end_day='2027-01-22',
    hours=7, responsible=PU_WORKER, planned=True, details='Planned: cane pruning on the tendone.')

end_wheat_pu = season('pu3', 'wheat_pu', '2025-11-14', '2026-06-30', PU_OWNER, '2025-2026')
add('protect', 'pu3', '2025-11-20', 'Pre-sowing glyphosate', product='glyphosate', rate=3.0, unit='l/ha',
    responsible='Spraying contractor', details='Weeds after the first autumn rains.')
add('fert', 'pu3', '2025-11-26', 'Basal phosphorus fertiliser', product='dap', rate=150, unit='kg/ha',
    method='Broadcast', responsible='Contractor')
add('planting', 'pu3', '2025-12-02', 'Sowing durum wheat Svevo', end_day='2025-12-03', hours=8, crop='wheat_pu',
    planting_from='Seed', rate=220, unit='kg/ha', area=True, responsible='Contractor')
stage('pu3', 'wheat_pu', '2026-02-10', 'BBCH 21')
add('fert', 'pu3', '2026-02-20', 'Top dressing with urea', product='urea', rate=200, unit='kg/ha',
    method='Broadcast', responsible='Contractor')
add('protect', 'pu3', '2026-04-10', 'Fungicide at flag leaf', product='cereal_fungicide', rate=1.0, unit='l/ha',
    responsible='Spraying contractor')
stage('pu3', 'wheat_pu', '2026-04-24', 'BBCH 65')
add('harvest', 'pu3', '2026-06-15', 'Combining durum wheat', end_day='2026-06-16', hours=10, crop='wheat_pu',
    yield_per_ha=4.3, area=True, responsible='Harvest contractor', details='4.3 t/ha, test weight 81 kg/hl.')
end_wheat_pu()

# Flanders --------------------------------------------------------------------------------------
FL_OWNER, FL_WORKER, FL_VET = 'Pieter Vandenberghe', 'An Vandenberghe', 'Herd veterinarian'

end_potato = season('fl1', 'potato', '2026-03-20', '2026-10-06', FL_OWNER, '2026')
add('fert', 'fl1', '2026-03-30', 'Cattle slurry before ploughing', product=None, rate=25, unit='m³/ha',
    method='Trailing shoe', responsible=FL_WORKER, details='Own cattle slurry from the dairy barn.')
add('fert', 'fl1', '2026-04-08', 'Mineral NPK in the seedbed', product='npk', rate=500, unit='kg/ha',
    method='Broadcast', machines=['fl_tractor'], responsible=FL_WORKER)
add('planting', 'fl1', '2026-04-16', 'Planting potatoes Fontane', hours=9, crop='potato', planting_from='Seed tubers',
    rate=2200, unit='kg/ha', area=True, machines=['fl_tractor'], responsible=FL_OWNER,
    details='Seed tubers 35-50 mm, 75 cm ridges.')
stage('fl1', 'potato', '2026-05-12', 'BBCH 09')
add('alert', 'fl1', '2026-06-17', 'Late blight infection period', custom_type='late_blight', hours=96,
    severity='severe', details='Warning service: infection conditions for three nights in a row.')
for i, d in enumerate(['2026-06-19', '2026-06-30', '2026-07-10', '2026-07-22', '2026-08-04']):
    add('protect', 'fl1', d, 'Late blight spray', product='late_blight', rate=0.5, unit='l/ha', machines=['fl_tractor'],
        responsible=FL_WORKER, details='Spray %d, 7-12 day interval depending on the warnings.' % (i + 1))
stage('fl1', 'potato', '2026-06-26', 'BBCH 65')
add('irrig', 'fl1', '2026-07-03', 'Irrigation with a hose reel', start='05:00', hours=18, amount=250,
    system='sprinkler', responsible=FL_WORKER, details='25 mm during tuber bulking in the July dry spell.')
add('alert', 'fl1', '2026-07-14', 'Late blight infection period', custom_type='late_blight', hours=72,
    severity='moderate', details='Infection conditions after thunderstorms.')
add('disease', 'fl1', '2026-07-24', 'Late blight lesions in the headland', start='09:00', hours=2, area=True,
    area_share=0.02, property='Plants with late blight lesions', value='0.5', value_unit='%',
    details='A few lesions next to the hedge; interval kept at 7 days.')
add('harvest', 'fl1', '2026-09-24', 'Potato harvest', end_day='2026-09-26', hours=10, crop='potato',
    yield_per_ha=48, area=True, machines=['fl_tractor'], responsible=FL_OWNER,
    details='48 t/ha, delivered to the processor under contract.')
end_potato()

end_beet = season('fl2', 'beet', '2026-03-10', '2026-11-06', FL_OWNER, '2026')
add('fert', 'fl2', '2026-03-16', 'Seedbed NPK', product='npk', rate=400, unit='kg/ha', method='Broadcast',
    responsible=FL_WORKER)
add('planting', 'fl2', '2026-03-26', 'Sowing sugar beet', hours=8, crop='beet', planting_from='Seed',
    rate=110000, unit='seeds/ha', area=True, responsible=FL_OWNER, details='Pelleted seed, 45 cm rows.')
stage('fl2', 'beet', '2026-04-20', 'BBCH 12')
add('protect', 'fl2', '2026-08-05', 'Fungicide against Cercospora leaf spot', product='beet_fungicide', rate=1.0,
    unit='l/ha', responsible=FL_WORKER, details='First spots found above the 5 % threshold.')
add('harvest', 'fl2', '2026-10-28', 'Sugar beet lifting', hours=10, crop='beet', yield_per_ha=80, area=True,
    responsible='Harvest contractor', details='80 t/ha clean beet, 17.6 % sugar.')
end_beet()

end_grass = season('fl3', 'grass', '2026-02-16', '2026-11-16', FL_OWNER, '2026')
for d in ['2026-03-05', '2026-05-20', '2026-07-08']:
    add('fert', 'fl3', d, 'Cattle slurry on grassland', product=None, rate=30, unit='m³/ha', method='Trailing shoe',
        machines=['fl_slurry'], responsible=FL_WORKER, details='Own cattle slurry.')
add('fert', 'fl3', '2026-03-24', 'First nitrogen on grassland', product='can', rate=200, unit='kg/ha',
    method='Broadcast', responsible=FL_WORKER)
for i, (d, t) in enumerate([('2026-05-11', 4.2), ('2026-06-24', 3.4), ('2026-08-18', 2.9), ('2026-10-01', 2.2)]):
    add('harvest', 'fl3', d, 'Grass silage, cut %d' % (i + 1), hours=10, crop='grass', yield_per_ha=t, area=True,
        production_unit='t dry matter', responsible=FL_WORKER,
        details='%.1f t dry matter per hectare, wilted and clamped.' % t)
add('animal', 'fl3', '2026-05-15', 'Heifers moved to pasture', start='07:30', hours=2, responsible=FL_WORKER,
    details='The seven heifers moved from the barn to FL-03 Meersen.')
add('animal', 'fl3', '2026-10-20', 'Heifers brought back to the barn', start='07:30', hours=2,
    responsible=FL_WORKER, details='End of the grazing season.')
end_grass()

end_maize = season('fl4', 'maize', '2026-04-10', '2026-10-05', FL_OWNER, '2026')
add('fert', 'fl4', '2026-04-15', 'Cattle slurry before sowing', product=None, rate=35, unit='m³/ha',
    method='Injected', responsible=FL_WORKER, details='Own cattle slurry.')
add('planting', 'fl4', '2026-04-28', 'Sowing silage maize', hours=8, crop='maize', planting_from='Seed',
    rate=95000, unit='seeds/ha', area=True, responsible=FL_OWNER, details='75 cm rows.')
stage('fl4', 'maize', '2026-07-20', 'BBCH 65')
add('harvest', 'fl4', '2026-09-28', 'Chopping silage maize', hours=10, crop='maize', yield_per_ha=52, area=True,
    machines=['fl_forage'], responsible=FL_OWNER, details='52 t/ha fresh at 33 % dry matter, clamped at the farm.')
end_maize()

add('generic', 'fl1', '2027-01-12', 'Soil sampling before the 2027 season (planned)', custom_type='soil_sampling',
    hours=4, responsible='Soil laboratory', planned=True,
    details='Planned: nitrate residue and pH sampling required under the manure decree.')

# Dairy herd (farmyard parcel)
add('animal', 'fl5', '2026-03-03', 'Herd health visit', start='09:00', hours=3, responsible=FL_VET,
    details='Fertility checks and lameness scoring.')
add('animal', 'fl5', '2026-04-08', 'BVD and IBR vaccination', start='09:00', hours=3, responsible=FL_VET,
    details='Whole herd vaccinated.')
add('animal', 'fl5', '2026-09-15', 'Herd health visit', start='09:00', hours=3, responsible=FL_VET,
    details='Pregnancy checks; five cows dried off.')
add('animal', 'fl5', '2026-12-10', 'Monthly milk recording (planned)', start='05:00', hours=24, planned=True,
    machines=['fl_robot'], responsible=FL_WORKER, details='Planned: next 24-hour milk recording by the robot.')
add('animal', 'fl5', '2026-12-17', 'Herd health visit (planned)', start='09:00', hours=3, planned=True,
    responsible=FL_VET, details='Planned: fertility and pregnancy checks.')


def _lactation_value(rng, dim, lactation):
    """Typical Holstein test-day values for a cow `dim` days in milk."""
    # A Wood-type curve kept within 28-38 kg/day; later lactations give a little more.
    peak = 36.5 if lactation > 1 else 33.0
    milk = peak * (dim / 55.0) ** 0.12 * math.exp(-0.0022 * (dim - 55))
    milk = min(38.0, max(28.0, milk + rng.uniform(-1.0, 1.0)))
    fat = min(4.4, max(3.8, 3.75 + dim * 0.0022 + rng.uniform(-0.05, 0.05)))
    protein = min(3.6, max(3.2, 3.15 + dim * 0.0016 + rng.uniform(-0.04, 0.04)))
    cells = rng.randint(100, 250)
    urea = round(rng.uniform(20, 30), 1)
    # Total solids: fat, protein and about 5.5 % lactose and minerals.
    dry_matter = round(5.5 + fat + protein + rng.uniform(-0.1, 0.1), 2)
    # Lactation yield so far: the curve's average over the days in milk.
    total = sum(min(38.0, max(28.0, peak * (d / 55.0) ** 0.12 * math.exp(-0.0022 * (d - 55))))
                for d in range(1, dim + 1))
    return round(milk, 1), round(fat, 2), round(protein, 2), cells, urea, dry_matter, round(total)


def build_milk_records():
    rng = random.Random(14)
    for animal in ANIMALS:
        if 'calving' not in animal:
            continue
        calving = datetime.date.fromisoformat(animal['calving'])
        for month in (9, 10, 11):
            day = datetime.date(2026, month, 5)
            dim = (day - calving).days
            if dim < 5:
                continue
            milk, fat, protein, cells, urea, dm, total = _lactation_value(rng, dim, animal['lactation'])
            add('lactation', 'fl5', day.isoformat(), 'Milk record: %s' % animal['name'], start='05:00', hours=24,
                animal=animal['key'], machines=['fl_robot'], responsible=FL_WORKER,
                days_in_milk=dim, lactation=animal['lactation'], control='24-hour robot recording',
                milk=milk, fat=fat, protein=protein, cells=cells, urea=urea, dry_matter=dm, total=total)


build_milk_records()


# ---------------------------------------------------------------------------------------------
# Pest and Disease: GDD pests (replace whatever is there)
# Stages from published sources, checked on 14 December 2026 (OpenAgri change records); each pest names its
# sources in its citation and says in its validation note what matches and what is rounded. They stay examples:
# "From the literature", not reviewed by an entomologist and not checked in the field. Each is sent with who made
# it and where its values come from (the service requires both); its model_uuid is the one the service gives these
# pests (uuid5 of "disease:<EPPO code>:<name>").
# ---------------------------------------------------------------------------------------------

EXAMPLE_SOURCE = dict(
    author='OpenAgri example data',
    citation=('Typical values from the literature, picked to show how the OpenAgri Pest and Disease service works '
              '(OpenAgri Installer example data); not a reviewed model.'),
    validation_status='unknown',
    validation_note='An example for demonstration, not for advice.',
)

NOT_FOR_ADVICE = 'An example for demonstration, not for advice.'

GDD_PESTS = [
    dict(name='Olive fruit fly', eppo_code='DACUOL', base_gdd=9,
         description=('Bactrocera oleae. Degree-days above 9 °C counted from the first eggs laid in the summer fruit '
                      '(the first catch of the summer generation in traps comes a little earlier); about 380 '
                      'degree-days from egg to adult (Petacchi et al. 2015).'),
         citation=('Petacchi R., Marchi S., Federici S., Ragaglini G. (2015). Large-scale simulation of '
                   'temperature-dependent phenology in wintering populations of Bactrocera oleae (Rossi). Journal of '
                   'Applied Entomology 139: 496-509. https://doi.org/10.1111/jen.12189; base temperature 8.99 °C as '
                   'given by Caselli A., Petacchi R. (2021). Insects 12: 802. https://doi.org/10.3390/insects12090802'),
         validation_status='literature',
         validation_note=('Checked 14 December 2026: 379 degree-days above 8.99 °C from egg laying to adult. The '
                          'later generations repeat the cycle and leave out the days before the females lay. '
                          + NOT_FOR_ADVICE),
         gdd_points=[(0, 380, 'First generation in the fruit: eggs, larvae, then pupae; adults emerge at about 380'),
                     (380, 760, 'Second generation, egg to adult'), (760, 1140, 'Third generation, egg to adult')]),
    dict(name='European grapevine moth', eppo_code='POLYBO', base_gdd=10,
         description=('Lobesia botrana. Degree-days above 10 °C counted from 1 January (the Touzeau model, as given '
                      'by Balduque-Gil et al. 2023).'),
         citation=('Balduque-Gil J., Lacueva-Pérez F. J., Labata-Lezaun G., del-Hoyo-Alonso R., Ilarri S., et al. '
                   '(2023). Big Data and Machine Learning to Improve European Grapevine Moth (Lobesia botrana) '
                   'Predictions. Plants 12: 633. https://doi.org/10.3390/plants12030633 (Touzeau model, Table S3); '
                   'Pavan F., Zandigiacomo P., Dalla Montà L. (2006). Influence of the grape-growing area on the '
                   'phenology of Lobesia botrana second generation. Bulletin of Insectology 59(2): 105-109.'),
         validation_status='literature',
         validation_note=('Checked 14 December 2026: the stage limits are the Touzeau model\'s sums (125, 200, 370, '
                          '500, 565, 820, 950); its authors find it not accurate enough in Aragón. In north-east '
                          'Italy half of the second-flight catches came at 500-694 and of the third at 1031-1400 '
                          'degree-days (Pavan et al.). ' + NOT_FOR_ADVICE),
         gdd_points=[(0, 125, 'Overwintering pupae; the first moths fly before the flight peak at about 125'),
                     (125, 200, 'First flight and egg laying on the flower clusters'),
                     (200, 370, 'First-generation larvae in the flower clusters'),
                     (370, 500, 'First-generation pupae'),
                     (500, 565, 'Second flight and egg laying on the berries'),
                     (565, 820, 'Second-generation larvae in the bunches'),
                     (820, 950, 'Second-generation pupae'),
                     (950, 1400, 'Third flight (from about 950) and third-generation larvae, in warm seasons')]),
    dict(name='Tomato leaf miner', eppo_code='GNORAB', base_gdd=8,
         description=('Tuta absoluta. Degree-days above 8 °C per generation: egg about 104, larva about 239, '
                      'pupa about 117 (Barrientos et al. 1998).'),
         citation=('Barrientos R., Apablaza J., Norero A., Estay P. (1998). Threshold temperature and thermal '
                   'constant for development of the South American tomato moth, Tuta absoluta (Lepidoptera: '
                   'Gelechiidae). Ciencia e Investigación Agraria 25(3): 133-137. '
                   'https://doi.org/10.7764/rcia.v25i3.659'),
         validation_status='literature',
         validation_note=('Checked 14 December 2026: egg 103.8, larva 238.5 and pupa 117.3 degree-days; lower '
                          'threshold 8.14 °C from egg to adult (laboratory, Chile). The second and third generations '
                          'repeat the cycle and leave out the days before the adults lay. ' + NOT_FOR_ADVICE),
         gdd_points=[(0, 104, 'Eggs'), (104, 343, 'Larvae mining leaves and fruit'),
                     (343, 460, 'Pupae; next generation emerges at about 460'),
                     (460, 920, 'Second generation'), (920, 1380, 'Third generation')]),
    dict(name='Codling moth', eppo_code='CARPPO', base_gdd=10,
         description=('Cydia pomonella. Degree-days above 10 °C counted from 1 January (Juszczak et al. 2012, after '
                      'Brunner and Hoyt).'),
         citation=('Juszczak R., Kuchar L., Leśny J., Olejnik J. (2012). Climate change impact on development rates '
                   'of the codling moth (Cydia pomonella L.) in the Wielkopolska region, Poland. International '
                   'Journal of Biometeorology 57: 31-44. https://doi.org/10.1007/s00484-012-0531-0 (Table 1, after '
                   'Brunner and Hoyt).'),
         validation_status='literature',
         validation_note=('Checked 14 December 2026: 110, 250, 650 and 1200 degree-days above 10 °C from 1 January '
                          'as in the source\'s Table 1. The source counts with a sine method and a 31.1 °C cut-off; '
                          'this service averages the day\'s maximum and minimum, which gives fewer degree-days on '
                          'cool spring days, so the stages come a little later. The end at 1400 only closes the last '
                          'stage. ' + NOT_FOR_ADVICE),
         gdd_points=[(0, 110, 'Overwintering generation; no moths caught yet'),
                     (110, 250, 'First moth flight: first moths in pheromone traps at about 110'),
                     (250, 650, 'First-generation larvae hatch (from about 250) and enter the fruit'),
                     (650, 1200, 'Second flight and second-generation egg hatch'),
                     (1200, 1400, 'Second-generation larvae in the fruit; nearly all hatched by about 1200')]),
    dict(name='Colorado potato beetle', eppo_code='LPTNDE', base_gdd=10,
         description=('Leptinotarsa decemlineata. Degree-days above 10 °C counted from 1 January (EFSA 2020; '
                      'Walgenbach and Wyman 1984).'),
         citation=('EFSA Panel on Plant Health (2020). Pest categorisation of Leptinotarsa decemlineata. EFSA Journal '
                   '18(12): 6359. https://doi.org/10.2903/j.efsa.2020.6359; Walgenbach J. F., Wyman J. A. (1984). '
                   'Colorado potato beetle (Coleoptera: Chrysomelidae) development in relation to temperature in '
                   'Wisconsin. Annals of the Entomological Society of America 77: 604-609. '
                   'https://doi.org/10.1093/aesa/77.5.604'),
         validation_status='literature',
         validation_note=('Checked 14 December 2026: adults emerge at 60-90 degree-days, then 51-70 for feeding, '
                          'mating and egg laying, and about 300 from egg to adult (EFSA); egg 67, larva 224, pupa 86 '
                          'degree-days above 11 °C (Walgenbach and Wyman). The stage limits are rounded from these. '
                          + NOT_FOR_ADVICE),
         gdd_points=[(0, 150, 'Overwintered adults emerge (from about 60-90) and feed'),
                     (150, 260, 'Egg laying and first egg hatch'),
                     (260, 420, 'Larvae: main feeding damage'),
                     (420, 600, 'Pupation in the soil; summer adults emerge')]),
]


# ---------------------------------------------------------------------------------------------
# Irrigation service
# ---------------------------------------------------------------------------------------------

IRRIGATION_DATASET = dict(
    name='Puglia_Primitivo_sensors',
    parcel='pu1',
    csv='pilot_sensor_recording.csv',
    # The recording runs from 26 September 2023 to 20 September 2024; 730 days later it covers
    # 25 September 2025 to 20 September 2026, the 2026 season up to the harvest.
    shift_days=730,
    rows_per_request=3000,
)

# Parcels registered as Irrigation locations (from their boundary; the service keeps the centroid).
IRRIGATION_LOCATION_PARCELS = ['th1', 'th2', 'th3', 'th4', 'pu1', 'pu2', 'pu3']
