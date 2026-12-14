#!/usr/bin/env python3
"""
Example farms for an OpenAgri installation: four invented farms in Greece, Italy and Belgium with parcels,
crops, animals, machines, a year of calendar entries, pests and a soil-moisture dataset.

Normally run through the installation's own command, which supplies the account and the address:

    python3 openagri.py examples             # create the example farms
    python3 openagri.py examples --remove    # delete ALL farm data of the installation (see README.md)

On its own: python3 seed.py --user <admin> --seed  (the GateKeeper password is asked for, or taken from
GK_PASSWORD). It signs in through the GateKeeper and reaches Farm Calendar, Irrigation and Pest and Disease
through its proxy. Before any change it prints a summary and asks for confirmation, unless --yes is given.
Python 3 standard library only.
"""

import argparse
import csv
import datetime
import getpass
import json
import math
import os
import re
import sys
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request

import seed_data as data

REQUIRED_SCHEME = 'http'
# Where the script may run, and what must be typed before it changes anything there.
# its data belongs to people using it, so the wipe never runs there.
TARGETS = {
    # The installation this script lives in: its GateKeeper on this machine, or the address given with --base-url.
    'local': {'host': 'localhost', 'port': 8001, 'scheme': 'http', 'confirm': 'YES', 'wipe': True,
              'label': 'this installation'},
}

FC = 'proxy/farmcalendar/api/v1/'
IRR = 'proxy/irrigation/api/v1/'
PDM = 'proxy/pdm/api/v1/'
SERVICES = ('farmcalendar', 'irrigation', 'pdm')

MIN_INTERVAL = 0.2          # seconds between requests (GateKeeper allows 10,000 a day per user)
LOCATION_INTERVAL = 1.5     # Irrigation asks opentopodata.org for each new location (about 1 request a second)
RETRY_STATUSES = (429, 502, 503)
MAX_RETRIES = 5
TIMEOUT = 180

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# =============================================================================================
# Errors and the run log
# =============================================================================================

class StopRun(Exception):
    """Stops the run with a message for the person running it."""


class ApiError(StopRun):
    def __init__(self, status, method, path, what, body):
        self.status, self.method, self.path, self.what, self.body = status, method, path, what, body
        self.problems = field_problems(body)
        lines = ['%s failed: %s %s answered HTTP %s.' % (what or 'A request', method, path, status)]
        if status in (400, 409, 413, 422):
            lines.append('The service refused the data:' if status != 409 else 'The service refused it:')
        for field, message in self.problems[:25]:
            lines.append('  - %s: %s' % (field, message))
        if len(self.problems) > 25:
            lines.append('  ... and %d more' % (len(self.problems) - 25))
        super().__init__('\n'.join(lines))


def field_problems(body):
    """(field, message) pairs from an error body: Django REST framework, FastAPI or GateKeeper."""
    out = []
    if isinstance(body, dict) and isinstance(body.get('detail'), list) and all(
            isinstance(d, dict) and 'msg' in d for d in body['detail']):
        for d in body['detail']:
            loc = '.'.join(str(x) for x in d.get('loc', []) if x != 'body')
            out.append((loc or '(request)', str(d['msg'])))
        return out

    def walk(prefix, value):
        if isinstance(value, dict):
            for key, inner in value.items():
                walk('%s.%s' % (prefix, key) if prefix else str(key), inner)
        elif isinstance(value, list):
            if all(not isinstance(x, (dict, list)) for x in value):
                for x in value:
                    out.append((prefix or '(request)', str(x)))
            else:
                for i, x in enumerate(value):
                    walk('%s[%d]' % (prefix, i), x)
        elif value is not None:
            out.append((prefix or '(request)', str(value)))

    if isinstance(body, (dict, list)):
        walk('', body)
    elif body:
        out.append(('(response)', str(body)[:500]))
    return out


class RunLog:
    """created-<timestamp>.json: every item created or deleted, written after each change."""

    def __init__(self, folder, base_url, user, modes):
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        self.path = os.path.join(folder, 'created-%s.json' % stamp)
        self.doc = {'started': datetime.datetime.now().isoformat(timespec='seconds'), 'base_url': base_url,
                    'user': user, 'modes': modes, 'status': 'running', 'step': '', 'error': None,
                    'requests': 0, 'deleted': [], 'created': []}

    def step(self, name):
        self.doc['step'] = name
        self.save()

    def created(self, service, kind, key, obj_id, name, **extra):
        self.doc['created'].append(dict(service=service, kind=kind, key=key, id=obj_id, name=name, **extra))
        self.save()

    def deleted(self, service, kind, obj_id, name, note=None):
        entry = dict(service=service, kind=kind, id=obj_id, name=name)
        if note:
            entry['note'] = note
        self.doc['deleted'].append(entry)
        self.save()

    def finish(self, status, error=None, requests=0):
        self.doc.update(status=status, error=error, requests=requests,
                        finished=datetime.datetime.now().isoformat(timespec='seconds'))
        self.save()

    def save(self):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.doc, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)


# =============================================================================================
# HTTP client (GateKeeper sign-in, proxy, pacing, retries, token refresh)
# =============================================================================================

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # a redirect comes back as an HTTP error instead of being followed


def _parse_body(raw):
    if not raw:
        return None
    text = raw.decode('utf-8', errors='replace')
    try:
        return json.loads(text)
    except ValueError:
        return text


def _retry_after(headers):
    value = headers.get('Retry-After') if headers else None
    if not value:
        return None
    try:
        return max(1.0, float(value))
    except ValueError:
        pass
    try:
        when = datetime.datetime.strptime(value, '%a, %d %b %Y %H:%M:%S GMT').replace(tzinfo=datetime.timezone.utc)
        return max(1.0, (when - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
    except ValueError:
        return None


class Client:
    def __init__(self, base_url, username, verbose=False):
        self.base_url = base_url if base_url.endswith('/') else base_url + '/'
        self.username = username
        self.verbose = verbose
        self.count = 0
        self._access = None
        self._refresh = None
        self._last = 0.0
        self._opener = urllib.request.build_opener(_NoRedirect())

    # -- plumbing --------------------------------------------------------------------------
    def url(self, path, params=None):
        bare = path.split('?')[0]
        if not bare.endswith('/'):
            raise StopRun('Internal error: %s has no trailing slash (GateKeeper would redirect and drop the query).' % path)
        url = self.base_url + path
        if params:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
        return url

    def _pace(self, interval):
        wait = self._last + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def _send(self, method, url, body, auth=True):
        headers = {'Accept': 'application/json'}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        if auth and self._access:
            headers['Authorization'] = 'Bearer ' + self._access
        req = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=TIMEOUT) as resp:
                return resp.status, resp.headers, _parse_body(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, e.headers, _parse_body(e.read())

    # -- sign-in -----------------------------------------------------------------------------
    def login(self, password):
        self._pace(MIN_INTERVAL)
        try:
            status, headers, body = self._send('POST', self.url('login/'),
                                               {'username': self.username, 'password': password}, auth=False)
        except (urllib.error.URLError, OSError) as e:
            raise StopRun('Could not reach GateKeeper at %s: %s' % (self.base_url, getattr(e, 'reason', e)))
        self.count += 1
        if status == 200 and isinstance(body, dict) and body.get('access'):
            self._access, self._refresh = body['access'], body.get('refresh')
            return
        if status == 401:
            raise StopRun('GateKeeper refused the sign-in for "%s": wrong username or password, or the account is '
                          'not active. (After 5 failed attempts in 10 minutes GateKeeper locks the account for a '
                          'while.)' % self.username)
        if status == 429:
            wait = _retry_after(headers)
            raise StopRun('GateKeeper is refusing sign-ins for now (too many attempts)%s.'
                          % (': try again in %d seconds' % wait if wait else ''))
        detail = '; '.join('%s: %s' % p for p in field_problems(body)) or ''
        raise StopRun('Sign-in failed with HTTP %s. %s' % (status, detail))

    def _renew(self):
        """New access token from the refresh token; asks for the password again if that fails."""
        if self._refresh:
            self._pace(MIN_INTERVAL)
            status, _, body = self._send('POST', self.url('token/refresh/'), {'refresh': self._refresh}, auth=False)
            self.count += 1
            if status == 200 and isinstance(body, dict) and body.get('access'):
                self._access = body['access']
                if body.get('refresh'):
                    self._refresh = body['refresh']
                print('  (session renewed)')
                return
        if not sys.stdin.isatty():
            raise StopRun('The session expired and could not be renewed.')
        print('The session expired and could not be renewed; sign in again.')
        self.login(getpass.getpass('GateKeeper password for %s: ' % self.username))

    # -- requests ----------------------------------------------------------------------------
    def request(self, method, path, body=None, params=None, what='', ok=(200, 201, 204), interval=MIN_INTERVAL):
        url = self.url(path, params)
        shown = path + ('?' + urllib.parse.urlencode(params) if params else '')
        attempt = 0
        renewed = False
        while True:
            self._pace(interval)
            try:
                status, headers, payload = self._send(method, url, body)
            except (urllib.error.URLError, OSError) as e:
                # Only reads are retried after a network failure: a write may have arrived.
                if method == 'GET' and attempt < 3:
                    attempt += 1
                    print('  network problem (%s); trying again in %d s' % (getattr(e, 'reason', e), 2 ** attempt))
                    time.sleep(2 ** attempt)
                    continue
                raise StopRun('%s failed: %s %s got no answer (%s).' % (what or 'A request', method, shown,
                                                                        getattr(e, 'reason', e)))
            self.count += 1
            if self.verbose:
                print('    %s %s -> %s' % (method, shown, status))
            if status in ok:
                return status, payload
            if status == 401 and not renewed:
                renewed = True
                self._renew()
                continue
            if status in RETRY_STATUSES and attempt < MAX_RETRIES:
                attempt += 1
                wait = _retry_after(headers) or min(60, 2 ** attempt)
                print('  HTTP %s for %s %s; waiting %d s before trying again (%d/%d)'
                      % (status, method, shown, wait, attempt, MAX_RETRIES))
                time.sleep(wait)
                continue
            if 300 <= status < 400:
                payload = {'redirect': 'Redirected to %s; the URL needs a trailing slash.' % headers.get('Location')}
            raise ApiError(status, method, shown, what, payload)

    def get(self, path, params=None, what=''):
        return self.request('GET', path, params=params, what=what)[1]

    def post(self, path, body, params=None, what='', interval=MIN_INTERVAL):
        return self.request('POST', path, body=body, params=params, what=what, interval=interval)[1]

    def delete(self, path, what=''):
        """True when deleted, False when it was already gone."""
        try:
            self.request('DELETE', path, what=what)
            return True
        except ApiError as e:
            text = json.dumps(e.body) if e.body is not None else ''
            # GateKeeper answers 403 "could not be verified" when the record no longer exists.
            if e.status == 404 or (e.status == 403 and 'could not be verified' in text):
                return False
            raise


# =============================================================================================
# Small helpers
# =============================================================================================

def ref(kind, obj_id, urn_kind=None):
    return {'@type': kind, '@id': 'urn:farmcalendar:%s:%s' % (urn_kind or kind, obj_id)}


def id_of(item):
    """The UUID at the end of a Farm Calendar "@id" such as urn:farmcalendar:Farm:<uuid>."""
    value = item.get('@id') if isinstance(item, dict) else item
    return str(value).split(':')[-1] if value else None


def dec(value):
    """A number as Farm Calendar's decimal fields want it: text with at most two decimals."""
    text = '%.2f' % round(float(value), 2)
    return text.rstrip('0').rstrip('.') if '.' in text else text


def as_list(payload, key=None):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in ([key] if key else []) + ['results', '@graph']:
            if k and isinstance(payload.get(k), list):
                return payload[k]
    raise StopRun('Unexpected list response: %s' % (str(payload)[:200]))


def normalise_type_name(name):
    return re.sub(r'[\s_]+', '', (name or '').lower())


def names(items, limit=None):
    shown = items if limit is None else items[:limit]
    text = ', '.join(shown)
    if limit is not None and len(items) > limit:
        text += ', ... (%d more)' % (len(items) - limit)
    return text or '(none)'


def wrap(text, indent='      ', width=100):
    words, lines, line = text.split(' '), [], indent
    for w in words:
        if len(line) + len(w) + 1 > width and line.strip():
            lines.append(line.rstrip())
            line = indent
        line += w + ' '
    lines.append(line.rstrip())
    return '\n'.join(lines)


def parse_ts(text):
    return datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M:%SZ')


ENDPOINTS = {
    # kind: (Farm Calendar endpoint, built-in type number or None for a custom type)
    'start': ('StartCultivationActivities', 17), 'end': ('EndCultivationActivities', 18),
    'planting': ('CropPlantingActivities', 15), 'harvest': ('CropHarvestActivities', 16),
    'fert': ('FertilizationOperations', 1), 'irrig': ('IrrigationOperations', 2),
    'protect': ('CropProtectionOperations', 3), 'stress': ('CropStressIndicatorObservations', 4),
    'growth': ('CropGrowthStageObservations', 5), 'compost': ('CompostOperations', 6),
    'compost_add': ('AddRawMaterialOperations', 7), 'compost_turn': ('CompostTurningOperations', 8),
    'yieldpred': ('YieldPrediction', 9), 'disease': ('DiseaseDetection', 10), 'vigour': ('VigorEstimation', 11),
    'sprayrec': ('SprayingRecommendation', 12), 'animal': ('AnimalActivities', 13),
    'lactation': ('AnimalLactatingActivities', 14), 'compost_irrig': ('IrrigationOperations', 2),
    'obs': ('Observations', None), 'compost_obs': ('Observations', None), 'alert': ('Alerts', None),
    'generic': ('FarmCalendarActivities', None),
}

KIND_LABELS = {
    'start': 'start of cultivation', 'end': 'end of cultivation', 'planting': 'crop planting',
    'harvest': 'crop harvest', 'fert': 'fertilisation', 'irrig': 'irrigation', 'protect': 'crop protection',
    'stress': 'crop stress observation', 'growth': 'growth stage observation', 'compost': 'compost operation',
    'compost_add': 'add raw material', 'compost_turn': 'compost turning', 'yieldpred': 'yield prediction',
    'disease': 'disease detection', 'vigour': 'vigour estimation', 'sprayrec': 'spraying recommendation',
    'animal': 'animal activity', 'lactation': 'milk record (lactation)', 'compost_irrig': 'compost watering',
    'obs': 'observation (custom type)', 'compost_obs': 'compost measurement', 'alert': 'alert',
    'generic': 'activity (custom type)',
}

CROP_WORK = ('planting', 'harvest', 'fert', 'irrig', 'protect', 'growth', 'stress')

TYPICAL_YIELDS = {  # t/ha the user agreed on (fresh weight; grass in dry matter, alfalfa hay per cut)
    'Cotton': (3.5, 4.5), 'Durum wheat': (4.0, 5.0), 'Tomato': (80, 100), 'Olive': (3.0, 6.0),
    'Grapes (wine)': (8, 12), 'Grapes (table or raisin)': (25, 30), 'Potato': (45, 50), 'Sugar beet': (75, 85),
    'Maize (silage)': (45, 55), 'Alfalfa (lucerne)': (1.5, 3.5), 'Ryegrass': (2.0, 4.5),
}


# =============================================================================================
# Offline checks of the seed data (run before any request)
# =============================================================================================

def _segments_cross(p1, p2, p3, p4):
    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return 0 if abs(v) < 1e-18 else (1 if v > 0 else -1)
    o1, o2, o3, o4 = orient(p1, p2, p3), orient(p1, p2, p4), orient(p3, p4, p1), orient(p3, p4, p2)
    return o1 * o2 < 0 and o3 * o4 < 0


def _point_in_ring(point, ring):
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def ring_problems(ring, min_corners=4, max_corners=8):
    """Why a closed (longitude, latitude) ring isn't a usable parcel boundary; empty when fine."""
    problems = []
    if len(ring) < 4:
        return ['%d points (a closed ring needs at least 4)' % len(ring)]
    if ring[0] != ring[-1]:
        problems.append('the ring is not closed')
    corners = ring[:-1]
    if not min_corners <= len(corners) <= max_corners:
        problems.append('%d corners (%d to %d wanted)' % (len(corners), min_corners, max_corners))
    if len(set(corners)) != len(corners):
        problems.append('repeated corner')
    for lon, lat in corners:
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            problems.append('coordinate out of range: %s %s' % (lon, lat))
    edges = list(zip(ring, ring[1:]))
    for i in range(len(edges)):
        for j in range(i + 1, len(edges)):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            if _segments_cross(edges[i][0], edges[i][1], edges[j][0], edges[j][1]):
                problems.append('edges %d and %d cross' % (i + 1, j + 1))
    return problems


def _rings_overlap(a, b):
    for e1 in zip(a, a[1:]):
        for e2 in zip(b, b[1:]):
            if _segments_cross(e1[0], e1[1], e2[0], e2[1]):
                return True
    return _point_in_ring(a[0], b) or _point_in_ring(b[0], a)


EPPO_CODE = re.compile(r'[A-Z0-9]{5,6}')
# The Pest and Disease service's namespace for model_uuid (models/provenance.py there): shipped and example models get
# uuid5(MODEL_NAMESPACE, "<kind>:<names>"), the same on every installation.
MODEL_NAMESPACE = uuid.UUID('ab8e2243-6d95-5903-a748-56706d079807')
MAX_FARM_SPREAD_KM = 15
HEX_COLOUR = re.compile(r'#[0-9A-Fa-f]{6}')
DATASET_NAME = re.compile(r'[\w -]+')
RESERVED_DATASET_NAMES = ('weights', 'soil-types', 'soil-moisture')


def build_parcel_geometry():
    """
    Boundary, WKT, area (m²) and centre of every parcel, keyed by parcel key. The traced polygon is sent
    exactly as written; the area (on the sphere) and the centroid are measured from it.
    """
    out = {}
    for p in data.PARCELS:
        try:
            ring = data.parcel_boundary(p)
        except ValueError as e:
            raise StopRun('Parcel %s: its polygon cannot be read (%s); nothing was sent.' % (p['identifier'], e))
        out[p['key']] = dict(ring=ring, wkt=p['polygon'].strip(), area=round(data.ring_area_m2(ring), 2),
                             centre=data.ring_centroid(ring))
    return out


def load_sensor_rows():
    """The pilot recording as Irrigation dataset rows, dates moved to the 2026 season."""
    cfg = data.IRRIGATION_DATASET
    path = os.path.join(SCRIPT_DIR, cfg['csv'])
    if not os.path.exists(path):
        raise StopRun('The sensor file %s is missing.' % path)
    patterns = [r'date|time', r'(^|\D)10(\D|$)', r'(^|\D)20(\D|$)', r'(^|\D)30(\D|$)', r'(^|\D)40(\D|$)',
                r'(^|\D)50(\D|$)', r'(^|\D)60(\D|$)', r'rain|precip', r'temp', r'hum|\brh\b']
    keys = ['date', 'soil_moisture_10', 'soil_moisture_20', 'soil_moisture_30', 'soil_moisture_40',
            'soil_moisture_50', 'soil_moisture_60', 'rain', 'temperature', 'humidity']
    shift = datetime.timedelta(days=cfg['shift_days'])
    rows, problems = [], []
    with open(path, newline='', encoding='utf-8') as f:
        reader = csv.reader(f)
        header = next(reader)
        if len(header) != 10:
            problems.append('the header has %d columns, 10 expected' % len(header))
        for i, (cell, pattern) in enumerate(zip(header, patterns)):
            if not re.search(pattern, cell.strip(), re.IGNORECASE):
                problems.append('column %d "%s" does not look like %s' % (i + 1, cell.strip(), keys[i]))
        for n, line in enumerate(reader, start=2):
            if not line:
                continue
            if len(line) != 10:
                problems.append('line %d has %d fields' % (n, len(line)))
                continue
            try:
                when = datetime.datetime.strptime(line[0].strip(), '%Y-%m-%d %H:%M:%S') + shift
                values = [float(x) for x in line[1:]]
            except ValueError as e:
                problems.append('line %d: %s' % (n, e))
                continue
            row = {'date': when.strftime('%Y-%m-%d %H:%M:%S')}
            row.update(zip(keys[1:], values))
            for k in keys[1:7]:
                if not 0 <= row[k] <= 100:
                    problems.append('line %d: %s %s is outside 0-100' % (n, k, row[k]))
            if row['rain'] < 0 or not -90 <= row['temperature'] <= 70 or not 0 <= row['humidity'] <= 100:
                problems.append('line %d: rain, temperature or humidity out of range' % n)
            if any(math.isnan(v) or math.isinf(v) for v in values):
                problems.append('line %d: a value is not a finite number' % n)
            rows.append(row)
    rows.sort(key=lambda r: r['date'])
    return rows, problems


def validate_seed(geometry, sensor_rows, sensor_problems):
    """Every problem with the seed data, as text; empty when it is all within the APIs' rules."""
    problems = []
    bad = problems.append
    farms = {f['key']: f for f in data.FARMS}
    parcels = {p['key']: p for p in data.PARCELS}
    crops = {c['key']: c for c in data.CROPS}
    machines = {m['key']: m for m in data.MACHINES}
    animals = {a['key']: a for a in data.ANIMALS}
    custom = {t['key']: t for t in data.CUSTOM_TYPES}
    run_end = datetime.datetime.combine(data.RUN_DATE, datetime.time(0))
    today = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    for f in data.FARMS:
        if not f['name'] or len(f['name']) > 255:
            bad('farm %s: name must be 1-255 characters' % f['key'])
        for k, v in list(f['address'].items()) + [('administrator', f['administrator'])] + \
                [('contact', x) for x in f['contact']]:
            if v and len(v) > 255:
                bad('farm %s: %s longer than 255 characters' % (f['key'], k))

    for key, p in parcels.items():
        g = geometry[key]
        where = 'parcel %s' % p['identifier']
        if p['farm'] not in farms:
            bad('%s: unknown farm %s' % (where, p['farm']))
            continue
        # A traced boundary: at least 4 points (3 corners and the closing one), as many as the field needs.
        for problem in ring_problems(g['ring'], 3, 200):
            bad('%s: %s' % (where, problem))
        if len(p['identifier']) > 255 or len(p['category']) > 50:
            bad('%s: identifier over 255 or category over 50 characters' % where)
        if not 1000 <= g['area'] <= 500000:
            bad('%s: %.2f ha is not a field size (0.1-50 ha)' % (where, g['area'] / 10000))
        region = p.get('region') or farms[p['farm']]['region']
        lat, lon = g['centre']
        if not (region['lat'][0] <= lat <= region['lat'][1] and region['long'][0] <= lon <= region['long'][1]):
            bad('%s: centre %.5f, %.5f is outside the area agreed for it' % (where, lat, lon))
        if not _point_in_ring((lon, lat), g['ring']):
            bad('%s: the location (centroid) is not inside the boundary' % where)
        if p['irrigation_flow'] is not None:
            # m³/h for the whole field: drip and sprinklers deliver about 1-15 m³/h per hectare.
            per_hectare = p['irrigation_flow'] / (g['area'] / 10000)
            if not p['is_irrigated'] or not 1 <= per_hectare <= 15:
                bad('%s: irrigation flow %s m³/h is %.1f m³/h per hectare (1-15 expected, irrigated parcels only)'
                    % (where, p['irrigation_flow'], per_hectare))
    for role_key, role in data.PRODUCT_ROLES.items():
        stand_in = role.get('fallback')
        if stand_in and (stand_in not in data.PRODUCT_ROLES or data.PRODUCT_ROLES[stand_in]['catalogue'] != role['catalogue']
                         or data.PRODUCT_ROLES[stand_in].get('fallback') or not 0 < role.get('fallback_rate', 1.0) <= 2):
            bad('product role %s: its fallback must be another role of the same catalogue, without a fallback' % role_key)
        for pattern in [role.get(k) for k in ('type', 'avoid', 'prefer')] + role.get('must', []):
            try:
                re.compile(pattern or '')
            except re.error as e:
                bad('product role %s: bad pattern %s (%s)' % (role_key, pattern, e))
    for f in data.FARMS:  # a farm's parcels lie close together
        mine = [geometry[p['key']]['centre'] for p in data.PARCELS if p['farm'] == f['key']]
        for a_ in mine:
            for b_ in mine:
                distance = math.hypot((a_[0] - b_[0]) * 111.2, (a_[1] - b_[1]) * 111.2 * math.cos(math.radians(a_[0])))
                if distance > MAX_FARM_SPREAD_KM:
                    bad('farm %s: parcels %.0f km apart (at most %d km)' % (f['name'], distance, MAX_FARM_SPREAD_KM))
                    break
            else:
                continue
            break
    # No two parcels may overlap: within a farm (traced fields often share a hedge line) and across farms.
    keys = list(parcels)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            if _rings_overlap(geometry[keys[i]]['ring'], geometry[keys[j]]['ring']):
                a_, b_ = parcels[keys[i]], parcels[keys[j]]
                bad('parcels %s and %s overlap%s' % (a_['identifier'], b_['identifier'],
                                                     ' (same farm)' if a_['farm'] == b_['farm'] else ''))

    for c in data.CROPS:
        where = 'crop %s' % c['key']
        if c['parcel'] not in parcels:
            bad('%s: unknown parcel' % where)
        if c['name'] not in data.CROP_CATALOGUE:
            bad('%s: "%s" is not in the crop catalogue' % (where, c['name']))
        if not c['variety'] or len(c['variety']) > 255 or len(c['name']) > 100:
            bad('%s: name (max 100) or variety (1-255) length' % where)
        if c['stage'] not in data.BBCH_STAGES:
            bad('%s: growth stage %s is not a BBCH code from the list' % (where, c['stage']))
        kc = data.CROP_CATALOGUE.get(c['name'])
        if kc and not all(0 <= v <= 2 for v in kc):
            bad('%s: Kc outside 0-2' % where)

    drones = set(data.WEATHER_DRONES)
    for m in data.MACHINES:
        where = 'machine %s' % m['name']
        if m['parcel'] not in parcels:
            bad('%s: unknown parcel' % where)
        if m['machine_type'] not in data.MACHINE_TYPES:
            bad('%s: unknown machine type %s' % (where, m['machine_type']))
        if len(m['name']) > 100:
            bad('%s: name longer than 100 characters' % where)
        if m['purchase_date'] and datetime.date.fromisoformat(m['purchase_date']) > today.date():
            bad('%s: purchase date in the future' % where)
        if m['machine_type'] == 'uav' and (m['manufacturer'], m['model']) not in drones:
            bad('%s: %s %s is not in the Weather service drone list' % (where, m['manufacturer'], m['model']))

    tags = set()
    for a in data.ANIMALS:
        where = 'animal %s' % a['key']
        if a['parcel'] not in parcels:
            bad('%s: unknown parcel' % where)
        if a['breed'] not in data.ANIMAL_CATALOGUE.get(a['species'], []):
            bad('%s: %s %s not in the animal catalogue' % (where, a['species'], a['breed']))
        birth = datetime.date.fromisoformat(a['birth'])
        if not datetime.date(2018, 1, 1) <= birth <= datetime.date(2024, 12, 31) or birth > today.date():
            bad('%s: birth date %s outside 2018-2024' % (where, birth))
        if a['sex'] not in (0, 1, 2) or len(a['name']) > 100:
            bad('%s: sex or name' % where)
        if a['national_id'] in tags:
            bad('%s: ear tag %s used twice' % (where, a['national_id']))
        tags.add(a['national_id'])
        if 'calving' in a and datetime.date.fromisoformat(a['calving']) <= birth + datetime.timedelta(days=640):
            bad('%s: calving too soon after birth' % where)
    if not 30 <= sum(1 for a in data.ANIMALS if a['species'] == 'Cattle') <= 40:
        bad('the dairy herd should have 30-40 cows')

    names_seen = set()
    for t in data.CUSTOM_TYPES:
        if t['category'] not in ('activity', 'observation', 'alert'):
            bad('type %s: category %s' % (t['name'], t['category']))
        if len(t['name']) > 100 or t['name'].lower() in names_seen:
            bad('type %s: name too long or repeated' % t['name'])
        names_seen.add(t['name'].lower())
        if normalise_type_name(t['name']) in {normalise_type_name(n) for n in
                                               list(data.BUILT_IN_TYPES.values()) + data.WEATHER_AUTOMATIC_TYPES}:
            bad('type %s: clashes with a built-in or Weather service type' % t['name'])
        if not all(HEX_COLOUR.fullmatch(c) for c in t['colours']):
            bad('type %s: colours must be #RRGGBB' % t['name'])

    # Activities
    keys_seen = {}
    by_crop = {}
    crop_of_parcel = {c['parcel']: c['key'] for c in data.CROPS}
    for a in data.ACTIVITIES:
        where = 'activity "%s" (%s, %s)' % (a['title'], a['parcel'], a['start'][:10])
        if a['key'] in keys_seen:
            bad('%s: key %s repeated' % (where, a['key']))
        keys_seen[a['key']] = a
        if a['kind'] not in ENDPOINTS:
            bad('%s: unknown kind %s' % (where, a['kind']))
            continue
        if a['parcel'] not in parcels:
            bad('%s: unknown parcel' % where)
            continue
        if not a['title'] or len(a['title']) > 200:
            bad('%s: title must be 1-200 characters' % where)
        start, end = parse_ts(a['start']), parse_ts(a['end'])
        if end < start:
            bad('%s: ends before it starts' % where)
        if a.get('planned'):
            if start <= run_end + datetime.timedelta(days=1):
                bad('%s: marked as planned but not after %s' % (where, data.RUN_DATE))
            if start > run_end + datetime.timedelta(days=60):
                bad('%s: planned more than 60 days ahead' % where)
        elif start >= run_end:
            bad('%s: in the future but not marked as planned' % where)
        if ENDPOINTS[a['kind']][1] is None:
            t = custom.get(a.get('custom_type'))
            wanted = {'obs': 'observation', 'compost_obs': 'observation', 'alert': 'alert', 'generic': 'activity'}
            if not t or t['category'] != wanted[a['kind']]:
                bad('%s: needs a custom type of category %s' % (where, wanted[a['kind']]))
        for m in a.get('machines', []):
            if m not in machines:
                bad('%s: unknown machine %s' % (where, m))
            elif machines[m]['parcel'] != a['parcel']:
                bad('%s: machine "%s" is on another parcel (Farm Calendar refuses that)' % (where, machines[m]['name']))
        if a.get('crop'):
            if a['crop'] not in crops:
                bad('%s: unknown crop' % where)
            elif crops[a['crop']]['parcel'] != a['parcel']:
                bad('%s: the crop is on another parcel' % where)
            else:
                by_crop.setdefault(a['crop'], []).append(a)
        elif a['kind'] in ('start', 'end', 'planting', 'harvest', 'growth', 'stress'):
            bad('%s: needs a crop' % where)
        elif a['kind'] in CROP_WORK and a['parcel'] in crop_of_parcel:
            by_crop.setdefault(crop_of_parcel[a['parcel']], []).append(a)
        if a.get('animal'):
            if a['animal'] not in animals or animals[a['animal']]['parcel'] != a['parcel']:
                bad('%s: unknown animal or animal on another parcel' % where)
        if a['kind'] == 'lactation' and not a.get('animal'):
            bad('%s: a milk record needs a cow' % where)
        for k in ('rate', 'amount'):
            if k in a and not 0 <= a[k] < 1e8:
                bad('%s: %s %s outside 0-99,999,999.99' % (where, k, a[k]))
        for k in ('unit', 'value', 'value_unit', 'property', 'method', 'planting_from', 'season', 'amount_unit'):
            if a.get(k) is not None and len(str(a[k])) > 255:
                bad('%s: %s longer than 255 characters' % (where, k))
        if a['kind'] in ('fert', 'protect', 'planting') and not (a.get('unit') and 'rate' in a):
            bad('%s: needs a rate and a unit' % where)
        if a.get('product') and a['product'] not in data.PRODUCT_ROLES:
            bad('%s: unknown product role %s' % (where, a['product']))
            continue
        if a['kind'] in ('fert', 'protect', 'sprayrec') and a.get('product'):
            want = 'Fertilizers' if a['kind'] == 'fert' else 'Pesticides'
            if data.PRODUCT_ROLES[a['product']]['catalogue'] != want:
                bad('%s: product role %s is not a %s entry' % (where, a['product'], want))
        if a['kind'] in ('irrig', 'compost_irrig') and a.get('system') not in (
                'sprinkler', 'drip', 'centre_pivot', 'furrow', 'terraced'):
            bad('%s: irrigation system %s' % (where, a.get('system')))
        if a['kind'] == 'irrig' and not 50 <= a['amount'] <= 800:
            bad('%s: %s m³/ha is not a typical irrigation' % (where, a['amount']))
        if a['kind'] == 'alert' and a.get('severity') not in ('minor', 'moderate', 'severe', 'major', 'critical'):
            bad('%s: severity %s' % (where, a.get('severity')))
        if a['kind'] in ('obs', 'compost_obs', 'stress', 'vigour', 'disease', 'yieldpred', 'sprayrec'):
            if not a.get('property') or a.get('value') in (None, ''):
                bad('%s: an observation needs a property and a value' % where)
        if a['kind'] == 'growth' and a.get('stage') not in data.BBCH_STAGES:
            bad('%s: unknown BBCH stage' % where)
        if a['kind'] == 'harvest':
            low, high = TYPICAL_YIELDS[crops[a['crop']]['name']]
            if not low <= a['yield_per_ha'] <= high:
                bad('%s: %s t/ha outside the typical %s-%s' % (where, a['yield_per_ha'], low, high))
        if a['kind'] == 'compost':
            if ':' in a['pile'] or len(a['pile']) > 355:
                bad('%s: compost pile name must have no colon and at most 355 characters' % where)
        if a['kind'].startswith('compost_'):
            parent = keys_seen.get(a.get('parent'))
            if not parent or parent['kind'] != 'compost':
                bad('%s: its compost operation must come earlier in the list' % where)
            elif parent['parcel'] != a['parcel'] or not parse_ts(parent['start']) <= start <= parse_ts(parent['end']):
                bad('%s: outside its compost operation (parcel or dates)' % where)
        if a['kind'] == 'compost_add':
            for name, qty, unit in a['materials']:
                if not name or len(name) > 100 or not 0 < qty < 1e8 or not unit:
                    bad('%s: material %s' % (where, name))
        if a['kind'] == 'lactation':
            checks = [('days_in_milk', 0, 400), ('lactation', 1, 12), ('milk', 28, 38), ('fat', 3.8, 4.4),
                      ('protein', 3.2, 3.6), ('cells', 100, 250), ('urea', 20, 30), ('dry_matter', 11, 15),
                      ('total', 0, 20000)]
            for k, low, high in checks:
                if not low <= a[k] <= high:
                    bad('%s: %s %s outside %s-%s' % (where, k, a[k], low, high))
            if int(a['days_in_milk']) != a['days_in_milk'] or int(a['lactation']) != a['lactation']:
                bad('%s: days in milk and lactation number must be whole numbers' % where)

    # Season order per crop: start, then planting, the work, harvest, end; stages in order.
    for crop_key, items in by_crop.items():
        starts = [a for a in items if a['kind'] == 'start']
        ends = [a for a in items if a['kind'] == 'end']
        if len(starts) != 1 or len(ends) != 1:
            bad('crop %s: needs exactly one start and one end of cultivation' % crop_key)
            continue
        first, last = parse_ts(starts[0]['start']), parse_ts(ends[0]['start'])
        for a in items:
            if a['kind'] in CROP_WORK and not first <= parse_ts(a['start']) <= last:
                bad('crop %s: "%s" on %s is outside its season' % (crop_key, a['title'], a['start'][:10]))
        plantings = [parse_ts(a['start']) for a in items if a['kind'] == 'planting']
        harvests = [parse_ts(a['start']) for a in items if a['kind'] == 'harvest']
        if plantings and harvests and min(harvests) <= max(plantings):
            bad('crop %s: harvested before it was planted' % crop_key)
        stages = sorted((parse_ts(a['start']), int(a['stage'].split()[1])) for a in items if a['kind'] == 'growth')
        if [s for _, s in stages] != sorted(s for _, s in stages):
            bad('crop %s: growth stages go backwards in time' % crop_key)
    for c in data.CROPS:
        if c['key'] not in by_crop:
            bad('crop %s has no season' % c['key'])
    for a in data.ANIMALS:
        if 'calving' in a and not any(x.get('animal') == a['key'] for x in data.ACTIVITIES):
            bad('cow %s has no milk records' % a['key'])

    # Pest and Disease
    for p in data.GDD_PESTS:
        where = 'GDD pest %s' % p['name']
        if not p['name'].strip() or not (p.get('description') or '').strip():
            bad('%s: name and description must not be empty' % where)
        if not all(str(p.get(k, data.EXAMPLE_SOURCE.get(k)) or '').strip() for k in ('author', 'citation')):
            bad('%s: author and citation must not be empty (the service requires both)' % where)
        for k in ('citation', 'validation_note'):
            if len(str(p.get(k, data.EXAMPLE_SOURCE.get(k)) or '')) > 500:
                bad('%s: %s longer than 500 characters (the service\'s limit)' % (where, k))
        if not EPPO_CODE.fullmatch(p['eppo_code']):
            bad('%s: EPPO code %s must be 5-6 capitals or digits' % (where, p['eppo_code']))
        if not isinstance(p['base_gdd'], int) or not -10 <= p['base_gdd'] <= 40:
            bad('%s: base temperature must be a whole number from -10 to 40' % where)
        if not p['gdd_points']:
            bad('%s: needs at least one stage' % where)
        previous_end = 0
        for start, end, descriptor in p['gdd_points']:
            if not (isinstance(start, int) and isinstance(end, int)) or not 0 <= start < end <= 100000:
                bad('%s: stage %s-%s must be whole numbers 0-100,000 with end > start' % (where, start, end))
            if start != previous_end:
                bad('%s: stages should follow on from each other (%s after %s)' % (where, start, previous_end))
            if not descriptor.strip():
                bad('%s: empty stage description' % where)
            previous_end = end
    if len({p['name'] for p in data.GDD_PESTS}) != len(data.GDD_PESTS):
        bad('GDD pest names repeat')

    # Irrigation
    name = data.IRRIGATION_DATASET['name'].strip()
    if not name or len(name) > 64 or not DATASET_NAME.fullmatch(name) or name.lower() in RESERVED_DATASET_NAMES:
        bad('dataset name "%s" breaks the Irrigation rules (1-64 letters, digits, _, - or spaces; not reserved)' % name)
    if data.IRRIGATION_DATASET['parcel'] not in parcels or parcels[data.IRRIGATION_DATASET['parcel']]['category'] != 'Vineyard':
        bad('the sensor dataset must belong to a vineyard parcel')
    for problem in sensor_problems[:20]:
        bad('sensor file: %s' % problem)
    if sensor_rows:
        first, last = sensor_rows[0]['date'], sensor_rows[-1]['date']
        if not (first.startswith('2025') and last.startswith('2026')):
            bad('sensor dates should cover the 2026 season after the shift (%s to %s)' % (first, last))
    for key in data.IRRIGATION_LOCATION_PARCELS:
        if key not in parcels or parcels[key]['farm'] not in ('thessaly', 'puglia'):
            bad('irrigation location %s must be a Thessaly or Puglia parcel' % key)
    return problems


# =============================================================================================
# Reading what is there
# =============================================================================================

def read_catalogue(client, endpoint, label):
    items, page = [], 1
    while True:
        payload = client.get(FC + endpoint + '/', params={'format': 'json', 'search': '', 'page': page, 'page_size': 500},
                             what='Reading the %s catalogue (page %d)' % (label, page))
        if isinstance(payload, list):  # an older Farm Calendar without paging returns everything
            return payload
        results = as_list(payload, 'results')
        items.extend(results)
        if len(results) < 500 or len(items) >= int(payload.get('count') or 0):
            return items
        page += 1


def is_registry_entry(item):
    return all(str(item.get(k) or '').strip().lower() == 'n/d' for k in ('isTargetedTowards', 'isPricePer'))


def read_inventory(client, services):
    inv = {}
    if 'farmcalendar' in services:
        print('Reading Farm Calendar ...')
        lists = [('types', 'FarmCalendarActivityTypes', 'activity types'), ('farms', 'Farm', 'farms'),
                 ('parcels', 'FarmParcels', 'parcels'), ('crops', 'FarmCrops', 'crops'),
                 ('animals', 'FarmAnimals', 'animals'), ('machines', 'AgriculturalMachines', 'machines'),
                 ('assets', 'GenericFarmAssets', 'generic farm assets'),
                 ('activities', 'FarmCalendarActivities', 'activities')]
        for key, endpoint, label in lists:
            inv[key] = as_list(client.get(FC + endpoint + '/', params={'format': 'json'}, what='Reading ' + label))
        inv['fertilisers'] = read_catalogue(client, 'Fertilizers', 'fertiliser')
        inv['pesticides'] = read_catalogue(client, 'Pesticides', 'pesticide')
    if 'irrigation' in services:
        print('Reading Irrigation ...')
        inv['datasets'] = as_list(client.get(IRR + 'dataset/', what='Reading Irrigation datasets'))
        inv['locations'] = as_list(client.get(IRR + 'location/', what='Reading Irrigation locations'), 'locations')
        try:  # only for the "kept" line; not worth stopping for
            inv['soil_types'] = as_list(client.get(IRR + 'dataset/soil-types/', what='Reading soil types'))
        except StopRun:
            inv['soil_types'] = None
    if 'pdm' in services:
        print('Reading Pest and Disease ...')
        inv['diseases'] = as_list(client.get(PDM + 'disease/', what='Reading GDD pests'), 'diseases')
    return inv


def refresh_list(client, inv, key):
    endpoint = {'farms': 'Farm', 'parcels': 'FarmParcels', 'crops': 'FarmCrops', 'animals': 'FarmAnimals',
                'machines': 'AgriculturalMachines', 'activities': 'FarmCalendarActivities', 'assets': 'GenericFarmAssets',
                'types': 'FarmCalendarActivityTypes'}[key]
    inv[key] = as_list(client.get(FC + endpoint + '/', params={'format': 'json'}, what='Reading ' + endpoint))
    return inv[key]


# =============================================================================================
# Wipe
# =============================================================================================

def classify_types(types):
    built_in_ids = {data.built_in_type_id(n) for n in data.BUILT_IN_TYPES}
    built_in_names = {normalise_type_name(n) for n in data.BUILT_IN_TYPES.values()}
    automatic = {normalise_type_name(n) for n in data.WEATHER_AUTOMATIC_TYPES}
    keep, delete = [], []
    for t in types:
        n = normalise_type_name(t.get('name'))
        if id_of(t) in built_in_ids or n in built_in_names or n in automatic:
            keep.append(t)
        else:
            delete.append(t)
    return keep, delete


def plan_wipe(inv, services):
    plan = {}
    if 'farmcalendar' in services:
        farm_ids = {id_of(f) for f in inv['farms']}
        under_farms = {id_of(p) for p in inv['parcels'] if id_of(p.get('farm')) in farm_ids}
        keep_types, delete_types = classify_types(inv['types'])
        plan.update(
            farms=inv['farms'],
            parcels_with_farms=[p for p in inv['parcels'] if id_of(p) in under_farms],
            parcels=[p for p in inv['parcels'] if id_of(p) not in under_farms],
            crops=inv['crops'], animals=inv['animals'], machines=inv['machines'],
            activities_with_farms=[a for a in inv['activities'] if id_of(a.get('hasAgriParcel')) in under_farms],
            activities=[a for a in inv['activities'] if id_of(a.get('hasAgriParcel')) not in under_farms],
            types=delete_types, kept_types=keep_types, assets=inv['assets'],
            fertilisers=[x for x in inv['fertilisers'] if not is_registry_entry(x)],
            pesticides=[x for x in inv['pesticides'] if not is_registry_entry(x)],
            registry=(sum(1 for x in inv['fertilisers'] if is_registry_entry(x)),
                      sum(1 for x in inv['pesticides'] if is_registry_entry(x))),
        )
    if 'irrigation' in services:
        plan.update(datasets=inv['datasets'], locations=inv['locations'], soil_types=inv['soil_types'])
    if 'pdm' in services:
        plan.update(diseases=inv['diseases'])
    return plan


def _type_names(inv):
    return {id_of(t): t.get('name') for t in inv.get('types', [])}


def print_wipe_plan(plan, inv, verbose):
    print('\n=== What the wipe deletes ===')
    if 'farms' in plan:
        types = _type_names(inv)
        print('Farm Calendar')
        print('  Farms (%d): %s' % (len(plan['farms']), names(sorted('"%s"' % f.get('name') for f in plan['farms']))))
        print('    removed with them: %d parcels, %d activities'
              % (len(plan['parcels_with_farms']), len(plan['activities_with_farms'])))
        if plan['parcels_with_farms']:
            print(wrap('parcels: ' + names(sorted('"%s"' % p.get('identifier') for p in plan['parcels_with_farms']))))
        print('  Other parcels (%d): %s' % (len(plan['parcels']), names(['"%s"' % p.get('identifier') for p in plan['parcels']])))
        print('  Crops (%d): %s' % (len(plan['crops']), names(sorted('%s (%s)' % (c.get('name'), (c.get('cropSpecies') or {}).get('variety') or '-') for c in plan['crops']), None if verbose else 40)))
        print('  Animals (%d): %s' % (len(plan['animals']), names(sorted(' '.join(x for x in (a.get('nationalID'), a.get('name') or a.get('species')) if x) for a in plan['animals']), None if verbose else 40)))
        print('  Machines (%d): %s' % (len(plan['machines']), names(sorted('"%s"' % m.get('name') for m in plan['machines']))))
        print('  Generic farm assets (%d): %s' % (len(plan['assets']), names(sorted('"%s"' % a.get('name') for a in plan['assets']))))
        counts = {}
        for a in plan['activities_with_farms'] + plan['activities']:
            n = types.get(id_of(a.get('activityType')), '(unknown type)')
            counts[n] = counts.get(n, 0) + 1
        print('  Activities of every type: %d in all (%d with the farms, %d on their own)'
              % (len(plan['activities_with_farms']) + len(plan['activities']), len(plan['activities_with_farms']),
                 len(plan['activities'])))
        for n, c in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
            print('      %5d  %s' % (c, n))
        if verbose:
            for a in sorted(plan['activities_with_farms'] + plan['activities'], key=lambda x: x.get('hasStartDatetime') or ''):
                print('      %s  %s' % ((a.get('hasStartDatetime') or '')[:10], a.get('title')))
        print('  Custom activity types (%d): %s' % (len(plan['types']), names(sorted('"%s"' % t.get('name') for t in plan['types']))))
        print('  Fertilisers typed by people (%d): %s' % (len(plan['fertilisers']), names(sorted('"%s" (%s)' % (x.get('hasCommercialName'), x.get('hasActiveSubstance')) for x in plan['fertilisers']))))
        print('  Pesticides typed by people (%d): %s' % (len(plan['pesticides']), names(sorted('"%s" (%s)' % (x.get('hasCommercialName'), x.get('hasActiveSubstance')) for x in plan['pesticides']))))
        print('  Kept: %d activity types (built-in, plus the Weather service\'s: %s); %d registry fertilisers and %d '
              'registry pesticides; compost materials'
              % (len(plan['kept_types']), names(sorted(t.get('name') for t in plan['kept_types'] if id_of(t) not in
                                                         {data.built_in_type_id(n) for n in data.BUILT_IN_TYPES})),
                 plan['registry'][0], plan['registry'][1]))
    if 'datasets' in plan:
        print('Irrigation')
        print('  Datasets (%d): %s' % (len(plan['datasets']), names(['"%s"' % d for d in plan['datasets']])))
        print('  Locations and their ETo rows (%d): %s' % (len(plan['locations']), names(
            ['#%s (%.4f, %.4f)' % (l.get('id'), l.get('latitude') or 0, l.get('longitude') or 0) for l in plan['locations']])))
        print('  Kept: %s soil types' % (len(plan['soil_types']) if plan['soil_types'] is not None else 'the'))
    if 'diseases' in plan:
        print('Pest and Disease')
        print('  GDD pests (%d): %s' % (len(plan['diseases']), names(['"%s" (%s)' % (d.get('name'), d.get('eppo_code')) for d in plan['diseases']])))
        print('  Kept: crops, risk models and the pest-model list')


def run_wipe(client, inv, services, log):
    def gone(service, kind, obj_id, name, deleted):
        log.deleted(service, kind, obj_id, name, None if deleted else 'already gone')

    if 'farmcalendar' in services:
        # Assets first, while their parcels still exist: GateKeeper hides items whose parcel is empty,
        # so after a farm is deleted its crops, animals, machines and other assets could no longer be found.
        for key, endpoint, kind, label in [('crops', 'FarmCrops', 'crop', 'name'), ('animals', 'FarmAnimals', 'animal', 'name'),
                                           ('machines', 'AgriculturalMachines', 'machine', 'name'),
                                           ('assets', 'GenericFarmAssets', 'generic farm asset', 'name')]:
            log.step('wipe: Farm Calendar %ss' % kind)
            items = inv[key]
            print('Deleting %d records: %s ...' % (len(items), kind))
            for item in items:
                name = item.get(label) or item.get('nationalID') or item.get('species')
                gone('farmcalendar', kind, id_of(item), name,
                     client.delete(FC + '%s/%s/' % (endpoint, id_of(item)), what='Deleting %s "%s"' % (kind, name)))
        # Activities that deleting a farm won't remove (no parcel, or a parcel outside the farms).
        log.step('wipe: Farm Calendar activities without a farm')
        refresh_list(client, inv, 'activities')
        farm_ids = {id_of(f) for f in inv['farms']}
        under_farms = {id_of(p) for p in inv['parcels'] if id_of(p.get('farm')) in farm_ids}
        loose = [a for a in inv['activities'] if id_of(a.get('hasAgriParcel')) not in under_farms]
        print('Deleting %d activities that are not on a farm ...' % len(loose))
        for a in loose:
            gone('farmcalendar', 'activity', id_of(a), a.get('title'),
                 client.delete(FC + 'FarmCalendarActivities/%s/' % id_of(a), what='Deleting activity "%s"' % a.get('title')))
        log.step('wipe: Farm Calendar farms')
        print('Deleting %d farms (with their parcels and activities) ...' % len(inv['farms']))
        for f in inv['farms']:
            gone('farmcalendar', 'farm', id_of(f), f.get('name'),
                 client.delete(FC + 'Farm/%s/' % id_of(f), what='Deleting farm "%s"' % f.get('name')))
        # Whatever is still visible now.
        log.step('wipe: Farm Calendar leftovers')
        for key, endpoint, kind, label in [('parcels', 'FarmParcels', 'parcel', 'identifier'),
                                           ('activities', 'FarmCalendarActivities', 'activity', 'title'),
                                           ('crops', 'FarmCrops', 'crop', 'name'), ('animals', 'FarmAnimals', 'animal', 'name'),
                                           ('machines', 'AgriculturalMachines', 'machine', 'name'),
                                           ('assets', 'GenericFarmAssets', 'generic farm asset', 'name')]:
            rest = refresh_list(client, inv, key)
            if rest:
                print('Deleting %d remaining %s records ...' % (len(rest), kind))
            for item in rest:
                gone('farmcalendar', kind, id_of(item), item.get(label),
                     client.delete(FC + '%s/%s/' % (endpoint, id_of(item)), what='Deleting %s "%s"' % (kind, item.get(label))))
        log.step('wipe: Farm Calendar custom activity types')
        _, delete_types = classify_types(refresh_list(client, inv, 'types'))
        print('Deleting %d custom activity types ...' % len(delete_types))
        for t in delete_types:
            gone('farmcalendar', 'activity type', id_of(t), t.get('name'),
                 client.delete(FC + 'FarmCalendarActivityTypes/%s/' % id_of(t), what='Deleting activity type "%s"' % t.get('name')))
        log.step('wipe: fertilisers and pesticides typed by people')
        for key, endpoint, kind in [('fertilisers', 'Fertilizers', 'fertiliser'), ('pesticides', 'Pesticides', 'pesticide')]:
            typed = [x for x in inv[key] if not is_registry_entry(x)]
            print('Deleting %d %ss typed by people ...' % (len(typed), kind))
            for x in typed:
                gone('farmcalendar', kind, id_of(x), x.get('hasCommercialName'),
                     client.delete(FC + '%s/%s/' % (endpoint, id_of(x)), what='Deleting %s "%s"' % (kind, x.get('hasCommercialName'))))
    if 'irrigation' in services:
        log.step('wipe: Irrigation datasets and locations')
        print('Deleting %d Irrigation datasets and %d locations ...' % (len(inv['datasets']), len(inv['locations'])))
        for name in inv['datasets']:
            try:
                client.request('DELETE', IRR + 'dataset/%s/' % urllib.parse.quote(str(name), safe=''),
                               what='Deleting dataset "%s"' % name)
                log.deleted('irrigation', 'dataset', name, name)
            except ApiError as e:
                if e.status == 400 and 'No dataset' in json.dumps(e.body):
                    log.deleted('irrigation', 'dataset', name, name, 'already gone')
                else:
                    raise
        for loc in inv['locations']:
            try:
                client.request('DELETE', IRR + 'location/%s/' % loc['id'], what='Deleting location #%s' % loc['id'])
                log.deleted('irrigation', 'location', loc['id'], '%s, %s' % (loc.get('latitude'), loc.get('longitude')))
            except ApiError as e:
                if e.status == 400 and 'does not exist' in json.dumps(e.body):
                    log.deleted('irrigation', 'location', loc['id'], '', 'already gone')
                else:
                    raise
    if 'pdm' in services:
        log.step('wipe: Pest and Disease GDD pests')
        print('Deleting %d GDD pests ...' % len(inv['diseases']))
        for d in inv['diseases']:
            try:
                client.request('DELETE', PDM + 'disease/%s/' % d['id'], what='Deleting GDD pest "%s"' % d.get('name'))
                log.deleted('pdm', 'gdd pest', d['id'], d.get('name'))
            except ApiError as e:
                if e.status == 400 and 'does not exist' in json.dumps(e.body):
                    log.deleted('pdm', 'gdd pest', d['id'], d.get('name'), 'already gone')
                else:
                    raise
        # The service answers "removed" even when the database refused, so check.
        left = as_list(client.get(PDM + 'disease/', what='Checking the GDD pests are gone'), 'diseases')
        wiped = {d['id'] for d in inv['diseases']}
        still = [d for d in left if d['id'] in wiped]
        if still:
            raise StopRun('Pest and Disease said the GDD pests were removed, but %d are still there: %s'
                          % (len(still), ', '.join(d.get('name', '') for d in still)))
        inv['diseases'] = left


# =============================================================================================
# Seed: products, plan and creation
# =============================================================================================

def fertiliser_type(item):
    """The legal type in an Italian register entry, e.g. "Urea" from "All. 1.2.1.17 - Urea"."""
    text = str(item.get('hasActiveSubstance') or '').strip()
    return text.split(' - ', 1)[1].strip() if ' - ' in text else text


def _acceptable(item, role):
    """A sort key for a catalogue entry that can play `role` (lower is better), or None."""
    if not is_registry_entry(item):
        return None  # only the imported registry: entries typed by people are wiped
    name = str(item.get('hasCommercialName') or '')
    substance = str(item.get('hasActiveSubstance') or '')
    if any(b in substance.upper() for b in data.BANNED_SUBSTANCES):
        return None
    inactive = 0 if str(item.get('status', 1)) == '1' else 1
    if role['catalogue'] == 'Fertilizers':
        kind = fertiliser_type(item)
        if not re.search(role['type'], kind, re.IGNORECASE):
            return None
        avoid = 1 if role.get('avoid') and re.search(role['avoid'], '%s %s' % (kind, name), re.IGNORECASE) else 0
        exact = 0 if kind.lower() in role.get('exact', []) else 1
        prefer = 0 if role.get('prefer') and re.search(role['prefer'], name, re.IGNORECASE) else 1
        return (avoid, exact, prefer, inactive, len(name), name)
    text = ('%s %s' % (name, substance)).upper()
    if any(not re.search(pattern, text) for pattern in role.get('must', [])):
        return None
    parts = len(re.split(r'\+|,|;|\|| AND ', substance))
    return (parts, inactive, len(name), name)


def find_products(client, roles):
    """
    Role -> catalogue entry (or None) found by searching the catalogue, and role -> the role whose product
    stands in for it when none was found. Nothing is invented.
    """
    wanted = set(roles)
    wanted |= {data.PRODUCT_ROLES[r]['fallback'] for r in roles if data.PRODUCT_ROLES[r].get('fallback')}
    found, cache = {}, {}

    def search(catalogue, term):
        if (catalogue, term) not in cache:
            payload = client.get(FC + catalogue + '/', params={'format': 'json', 'search': term,
                                                               'page': 1, 'page_size': 500},
                                 what='Searching the catalogue for %s' % term)
            cache[(catalogue, term)] = payload if isinstance(payload, list) else as_list(payload, 'results')
        return cache[(catalogue, term)]

    for role_key in sorted(wanted):
        role = data.PRODUCT_ROLES[role_key]
        found[role_key] = None
        best = None
        for term in role['terms']:
            for item in search(role['catalogue'], term):
                key = _acceptable(item, role)
                if key is not None and (best is None or key < best[0]):
                    best = (key, item)
            # Pesticides: the first term that finds something wins. Fertilisers: the best over all terms.
            if best and role['catalogue'] == 'Pesticides':
                break
        if best:
            found[role_key] = best[1]
    fallbacks = {}
    for role_key in roles:
        stand_in = data.PRODUCT_ROLES[role_key].get('fallback')
        if found.get(role_key) is None and stand_in and found.get(stand_in):
            found[role_key] = found[stand_in]
            fallbacks[role_key] = stand_in
    return {k: found[k] for k in roles}, fallbacks


def harvest_total(a, area_m2):
    """What a harvest brings in: the yield per hectare times the parcel's measured area."""
    return a['yield_per_ha'] * area_m2 / 10000.0


def planting_details(a, area_m2):
    """The planting's details with the total planted on the parcel's measured area."""
    hectares = area_m2 / 10000.0
    unit = a['unit'][:-3] if a['unit'].endswith('/ha') else a['unit']
    total = a['rate'] * hectares
    amount = '{:,.0f} {}'.format(total, unit) if total >= 100 else '{:,.1f} {}'.format(total, unit)
    return ('%s In all: %s on %.2f ha.' % (a.get('details', ''), amount, hectares)).strip()


def harvest_details(a, area_m2):
    """The harvest's details with the total brought in from the parcel's measured area."""
    return ('%s In all: %.1f %s from %.2f ha.' % (a.get('details', ''), harvest_total(a, area_m2),
                                                   a.get('production_unit', 't'), area_m2 / 10000.0)).strip()


def protection_rate(a, product):
    rate, unit = a['rate'], a['unit']
    if product and a.get('product') in ('late_blight', 'caterpillar'):
        substance = str(product.get('hasActiveSubstance') or '').upper()
        for name, (r, u) in data.SUBSTANCE_RATES.items():
            if name in substance:
                return r, u
    return rate, unit


def resolve_built_in_types(types):
    """Built-in type number -> ID on this server (fixed ID, else the same name); missing ones listed."""
    by_id = {id_of(t): t for t in types}
    by_name = {normalise_type_name(t.get('name')): t for t in types}
    out, missing = {}, []
    for n, name in data.BUILT_IN_TYPES.items():
        if data.built_in_type_id(n) in by_id:
            out[n] = data.built_in_type_id(n)
        elif normalise_type_name(name) in by_name:
            out[n] = id_of(by_name[normalise_type_name(name)])
        else:
            missing.append(name)
    return out, missing


class SeedPlan:
    def __init__(self, client, inv, services, geometry, sensor_rows, wiping):
        self.services, self.geometry, self.sensor_rows, self.wiping = services, geometry, sensor_rows, wiping
        self.notes, self.blocking = [], []
        if 'farmcalendar' in services:
            self.builtin, missing = resolve_built_in_types(inv['types'])
            if missing:
                self.blocking.append('Farm Calendar lacks built-in activity types: %s (run its initial_setup)' % ', '.join(missing))
            surviving = classify_types(inv['types'])[0] if wiping else inv['types']
            existing = {t.get('name', '').strip().lower(): t for t in surviving}
            self.type_reuse = {t['key']: existing.get(t['name'].lower()) for t in data.CUSTOM_TYPES}
            roles = {a['product'] for a in data.ACTIVITIES if a.get('product')}
            self.products, self.fallbacks = find_products(client, roles)
            if not wiping:
                same = sorted({f.get('name') for f in inv['farms']} & {f['name'] for f in data.FARMS})
                if same:
                    self.notes.append('Farms with the same names already exist and will be there twice: %s' % ', '.join(same))
        if 'pdm' in services:
            have = {(d.get('name', '').strip().lower(), d.get('eppo_code')) for d in inv.get('diseases', [])} if not wiping else set()
            self.pests = [p for p in data.GDD_PESTS if (p['name'].lower(), p['eppo_code']) not in have]
            there = ['%s (%s)' % (p['name'], p['eppo_code']) for p in data.GDD_PESTS if p not in self.pests]
            if there:
                self.notes.append('GDD pests already there, left as they are: %s' % ', '.join(there))
        if 'irrigation' in services:
            name = data.IRRIGATION_DATASET['name']
            self.upload_dataset = wiping or name not in inv.get('datasets', [])
            if not self.upload_dataset:
                self.notes.append('Dataset "%s" already exists; it is not uploaded again.' % name)
            known = set() if wiping else {(round(l.get('latitude') or 0, 4), round(l.get('longitude') or 0, 4))
                                          for l in inv.get('locations', [])}
            self.location_parcels = [k for k in data.IRRIGATION_LOCATION_PARCELS
                                     if tuple(round(x, 4) for x in geometry[k]['centre']) not in known]
            there = [k for k in data.IRRIGATION_LOCATION_PARCELS if k not in self.location_parcels]
            if there:
                self.notes.append('Irrigation locations already there for parcels %s; not added again.' % ', '.join(there))

    def counts(self):
        out = []
        if 'farmcalendar' in self.services:
            new_types = sum(1 for v in self.type_reuse.values() if v is None)
            out.append(('Farm Calendar', [
                ('custom activity types', new_types, '%d reused' % (len(data.CUSTOM_TYPES) - new_types)),
                ('farms', len(data.FARMS), ''), ('parcels', len(data.PARCELS), ''), ('crops', len(data.CROPS), ''),
                ('machines', len(data.MACHINES), ''),
                ('animals', len(data.ANIMALS), '%d cattle, %d sheep' % (
                    sum(1 for a in data.ANIMALS if a['species'] == 'Cattle'),
                    sum(1 for a in data.ANIMALS if a['species'] == 'Sheep'))),
                ('calendar entries', len(data.ACTIVITIES), '%d planned after %s' % (
                    sum(1 for a in data.ACTIVITIES if a.get('planned')), data.RUN_DATE)),
            ]))
        if 'pdm' in self.services:
            out.append(('Pest and Disease', [('GDD pests', len(self.pests), '')]))
        if 'irrigation' in self.services:
            out.append(('Irrigation', [
                ('locations', len(self.location_parcels), ''),
                ('datasets', 1 if self.upload_dataset else 0, '%d readings' % len(self.sensor_rows) if self.upload_dataset else ''),
            ]))
        return out

    def requests_estimate(self):
        n = 0
        if 'farmcalendar' in self.services:
            n += sum(c for _, c, _ in self.counts()[0][1])
        if 'pdm' in self.services:
            n += len(self.pests)
        if 'irrigation' in self.services:
            n += len(self.location_parcels) + 2
            if self.upload_dataset:
                n += math.ceil(len(self.sensor_rows) / data.IRRIGATION_DATASET['rows_per_request'])
        return n

    def print(self, verbose):
        print('\n=== What the seed creates ===')
        for service, rows in self.counts():
            print(service)
            for label, n, note in rows:
                print('  %-24s %4d%s' % (label, n, ('  (%s)' % note) if note else ''))
        if 'farmcalendar' in self.services:
            kinds = {}
            for a in data.ACTIVITIES:
                kinds[a['kind']] = kinds.get(a['kind'], 0) + 1
            print('  Calendar entries by kind:')
            for k, n in sorted(kinds.items(), key=lambda x: (-x[1], x[0])):
                print('      %4d  %s' % (n, KIND_LABELS[k]))
            print('  Farms and parcels:')
            for f in data.FARMS:
                parcels = [p for p in data.PARCELS if p['farm'] == f['key']]
                count = sum(1 for a in data.ACTIVITIES if a['parcel'] in {p['key'] for p in parcels})
                print('    %s (%s, %s): %d calendar entries' % (f['name'], f['address']['municipality'],
                                                               f['address']['adminUnitL1'], count))
                for p in parcels:
                    crop = next((c for c in data.CROPS if c['parcel'] == p['key']), None)
                    lat, lon = self.geometry[p['key']]['centre']
                    g = self.geometry[p['key']]
                    print('      %-30s %6.2f ha (%7.0f m²)  %-22s at %.5f, %.5f' % (
                        p['identifier'], g['area'] / 10000, g['area'],
                        ('%s %s' % (crop['name'], crop['variety']))[:22] if crop else p['category'], lat, lon))
            print('  Planned entries (the Today page shows these as coming up):')
            for a in sorted(data.ACTIVITIES, key=lambda x: x['start']):
                if a.get('planned'):
                    print('      %s  %s (%s)' % (a['start'][:10], a['title'], a['parcel']))
            print('  Catalogue products found by search:')
            for role, item in sorted(self.products.items(), key=lambda x: data.PRODUCT_ROLES[x[0]]['label']):
                spec = data.PRODUCT_ROLES[role]
                uses = sum(1 for a in data.ACTIVITIES if a.get('product') == role)
                if not item:
                    print('      %-46s -> NOT FOUND: those %d activities get no product' % (spec['label'], uses))
                    continue
                if role in self.fallbacks:
                    rate = spec.get('fallback_rate', 1.0)
                    print('      %-46s -> none in the catalogue; using the %s product "%s" (%s)%s  [%d uses]'
                          % (spec['label'], data.PRODUCT_ROLES[self.fallbacks[role]]['label'], item.get('hasCommercialName'),
                             item.get('hasActiveSubstance'), ' at %g times the rate' % rate if rate != 1.0 else '', uses))
                else:
                    print('      %-46s -> "%s" (%s)  [%d uses]' % (spec['label'], item.get('hasCommercialName'),
                                                                   item.get('hasActiveSubstance'), uses))
            reused = [t['name'] for t in data.CUSTOM_TYPES if self.type_reuse[t['key']]]
            print('  Custom activity types: %s%s' % (', '.join(t['name'] for t in data.CUSTOM_TYPES),
                                                    ('; reused: ' + ', '.join(reused)) if reused else ''))
            if verbose:
                for a in data.ACTIVITIES:
                    print('      %s  %-10s %s' % (a['start'][:10], a['parcel'], a['title']))
        if 'pdm' in self.services:
            print('  GDD pests: %s' % ', '.join('%s (%s, base %d °C, %d stages)' % (
                p['name'], p['eppo_code'], p['base_gdd'], len(p['gdd_points'])) for p in self.pests))
        if 'irrigation' in self.services:
            if self.upload_dataset and self.sensor_rows:
                print('  Dataset "%s": %d hourly readings, %s to %s (pilot recording moved %d days later), in %d requests'
                      % (data.IRRIGATION_DATASET['name'], len(self.sensor_rows), self.sensor_rows[0]['date'],
                         self.sensor_rows[-1]['date'], data.IRRIGATION_DATASET['shift_days'],
                         math.ceil(len(self.sensor_rows) / data.IRRIGATION_DATASET['rows_per_request'])))
            print('  Locations for parcels: %s' % ', '.join(self.location_parcels))
        for note in self.notes:
            print('  Note: ' + note)
        for problem in self.blocking:
            print('  PROBLEM: ' + problem)


class Seeder:
    def __init__(self, client, plan, log):
        self.client, self.plan, self.log = client, plan, log
        self.ids = {'farm': {}, 'parcel': {}, 'crop': {}, 'machine': {}, 'animal': {}, 'type': {}, 'activity': {}}

    def create(self, endpoint, body, kind, key, name):
        result = self.client.post(FC + endpoint + '/', body, params={'format': 'json'},
                                  what='Creating %s "%s"' % (kind, name))
        obj_id = id_of(result) if isinstance(result, dict) else None
        if not obj_id:
            raise StopRun('Creating %s "%s" gave no ID in the answer: %s' % (kind, name, str(result)[:200]))
        self.log.created('farmcalendar', kind, key, obj_id, name)
        return obj_id

    def run_farm_calendar(self):
        p = self.plan
        self.log.step('seed: activity types')
        for t in data.CUSTOM_TYPES:
            existing = p.type_reuse.get(t['key'])
            if existing:
                self.ids['type'][t['key']] = id_of(existing)
                continue
            body = {'name': t['name'], 'description': t['description'], 'category': t['category'],
                    'background_color': t['colours'][0], 'border_color': t['colours'][1], 'text_color': t['colours'][2]}
            self.ids['type'][t['key']] = self.create('FarmCalendarActivityTypes', body, 'activity type', t['key'], t['name'])
        print('Creating farms, parcels, crops, machines and animals ...')
        self.log.step('seed: farms')
        for f in data.FARMS:
            address = dict({'adminUnitL1': '', 'adminUnitL2': '', 'addressArea': '', 'municipality': '',
                            'community': '', 'locatorName': ''}, **f['address'])
            body = {'name': f['name'], 'description': f['description'], 'administrator': f['administrator'],
                    'contactPerson': {'firstname': f['contact'][0], 'lastname': f['contact'][1]},
                    'address': address, 'status': 1}
            self.ids['farm'][f['key']] = self.create('Farm', body, 'farm', f['key'], f['name'])
        self.log.step('seed: parcels')
        for x in data.PARCELS:
            g = p.geometry[x['key']]
            body = {
                'identifier': x['identifier'], 'description': x['description'], 'category': x['category'],
                'validFrom': data.PARCEL_VALID_FROM, 'validTo': None, 'area': dec(g['area']),
                'hasIrrigationFlow': dec(x['irrigation_flow']) if x['irrigation_flow'] is not None else None,
                'inRegion': x['region_name'], 'hasToponym': x['toponym'],
                'isNitroArea': x['is_nitro_area'], 'isNatura2000Area': x['is_natura2000_area'],
                'isPdopgArea': x['is_pdopg_area'], 'isIrrigated': x['is_irrigated'],
                'isCultivatedInLevels': x['is_cultivated_in_levels'], 'isGroundSlope': x['is_ground_slope'],
                'depiction': None, 'hasGeometry': {'asWKT': g['wkt']},
                'location': {'lat': '%.6f' % g['centre'][0], 'long': '%.6f' % g['centre'][1]},
                'farm': ref('Farm', self.ids['farm'][x['farm']]), 'status': 1,
            }
            self.ids['parcel'][x['key']] = self.create('FarmParcels', body, 'parcel', x['key'], x['identifier'])
        self.log.step('seed: crops')
        for c in data.CROPS:
            kc = data.CROP_CATALOGUE[c['name']]
            body = {'name': c['name'], 'description': c['description'], 'growth_stage': c['stage'], 'status': 1,
                    'cropSpecies': {'name': c['name'], 'variety': c['variety']},
                    'hasAgriParcel': ref('Parcel', self.ids['parcel'][c['parcel']]),
                    'kc_init': dec(kc[0]) if kc else None, 'kc_mid': dec(kc[1]) if kc else None,
                    'kc_end': dec(kc[2]) if kc else None}
            self.ids['crop'][c['key']] = self.create('FarmCrops', body, 'crop', c['key'],
                                                     '%s %s' % (c['name'], c['variety']))
        self.log.step('seed: machines')
        for m in data.MACHINES:
            body = {'name': m['name'], 'description': m.get('description', ''), 'manufacturer': m['manufacturer'],
                    'model': m['model'], 'seria_number': m['serial'], 'status': 1, 'purchase_date': m['purchase_date'],
                    'hasAgriParcel': ref('Parcel', self.ids['parcel'][m['parcel']]), 'machine_type': m['machine_type']}
            self.ids['machine'][m['key']] = self.create('AgriculturalMachines', body, 'machine', m['key'], m['name'])
        self.log.step('seed: animals')
        for a in data.ANIMALS:
            body = {'name': a['name'], 'description': a['description'], 'species': a['species'], 'breed': a['breed'],
                    'sex': a['sex'], 'isCastrated': False, 'status': 1, 'birthdate': a['birth'] + 'T00:00:00Z',
                    'hasAgriParcel': ref('Parcel', self.ids['parcel'][a['parcel']]), 'nationalID': a['national_id'],
                    'isMemberOfAnimalGroup': {'@type': 'AnimalGroup', 'hasName': a['group']}}
            self.ids['animal'][a['key']] = self.create('FarmAnimals', body, 'animal', a['key'],
                                                       '%s %s' % (a['national_id'], a['name']))
        print('Creating %d calendar entries ...' % len(data.ACTIVITIES))
        self.log.step('seed: calendar entries')
        for i, a in enumerate(data.ACTIVITIES, start=1):
            endpoint, _ = ENDPOINTS[a['kind']]
            body = self.activity_body(a)
            self.ids['activity'][a['key']] = self.create(endpoint, body, KIND_LABELS[a['kind']], a['key'],
                                                         '%s %s' % (a['start'][:10], a['title']))
            if i % 50 == 0:
                print('  %d of %d' % (i, len(data.ACTIVITIES)))

    def activity_body(self, a):
        p, ids = self.plan, self.ids
        endpoint, number = ENDPOINTS[a['kind']]
        type_id = p.builtin[number] if number else ids['type'][a['custom_type']]
        parcel = ref('Parcel', ids['parcel'][a['parcel']])
        parcel_area = p.geometry[a['parcel']]['area']
        body = {'activityType': ref('FarmCalendarActivityType', type_id), 'title': a['title'],
                'details': a.get('details', '')}
        parent = None
        if a.get('parent'):
            parent = ref('FarmCalendarActivity', ids['activity'][a['parent']], 'CompostOperation')
        kind = a['kind']
        machines = [ref('AgriculturalMachine', ids['machine'][m]) for m in a.get('machines', [])]
        work = {'hasStartDatetime': a['start'], 'hasEndDatetime': a['end'], 'responsibleAgent': a.get('responsible'),
                'usesAgriculturalMachinery': machines, 'isPartOfActivity': parent}
        crop = ref('FarmCrop', ids['crop'][a['crop']]) if a.get('crop') else None
        if kind in ('obs', 'compost_obs', 'growth', 'stress', 'vigour', 'disease', 'yieldpred', 'sprayrec'):
            if kind == 'growth':
                result = {'unit': None, 'hasValue': a['stage']}
                prop = 'Growth stage (BBCH)'
            else:
                result = {'unit': a.get('value_unit'), 'hasValue': str(a['value'])}
                prop = a['property']
            body.update({'phenomenonTime': a['start'], 'hasEndDatetime': a['end'], 'hasAgriParcel': parcel,
                         'isPartOfActivity': parent, 'hasResult': result, 'observedProperty': prop})
            if kind in ('growth', 'stress'):
                body['hasAgriCrop'] = crop
            if kind in ('vigour', 'disease', 'yieldpred', 'sprayrec'):
                body['hasArea'] = dec(parcel_area * a.get('area_share', 1.0))
            if kind == 'sprayrec':
                product = p.products.get(a.get('product'))
                body['usesPesticide'] = ref('Pesticide', id_of(product)) if product else None
            return body
        if kind == 'alert':
            body.update({'severity': a['severity'], 'hasAgriParcel': parcel, 'validFrom': a['start'],
                         'validTo': a['end'], 'relatedObservation': None})
            return body
        body.update(work)
        if kind in ('generic', 'compost'):
            body['hasAgriParcel'] = parcel
            if kind == 'compost':
                body['isOperatedOn'] = {'@type': 'CompostPile', '@id': 'urn:farmcalendar:CompostPile:%s' % a['pile']}
        elif kind in ('animal', 'lactation'):
            body['hasAgriParcel'] = parcel
            body['hasAnimal'] = ref('FarmAnimal', ids['animal'][a['animal']]) if a.get('animal') else None
            if kind == 'lactation':
                measure = lambda value, unit: {'unit': unit, 'hasValue': dec(value)}
                body.update({'hasDaysInMilk': str(a['days_in_milk']), 'hasLactationNumber': str(a['lactation']),
                             'hasControl': a['control'],
                             'hasTotalMilkYield': measure(a['total'], 'kg'), 'hasMilkYield': measure(a['milk'], 'kg/day'),
                             'hasRCS': measure(a['cells'], '×1000 cells/mL'), 'hasUrea': measure(a['urea'], 'mg/dL'),
                             'hasFat': measure(a['fat'], '%'), 'hasProtein': measure(a['protein'], '%'),
                             'hasDryMatter': measure(a['dry_matter'], '%')})
        elif kind in ('start', 'end'):
            body.update({'hasAgriParcel': parcel, 'hasAgriCrop': crop, 'cultivationSeason': a['season']})
        elif kind == 'planting':
            body.update({'hasAgriParcel': parcel, 'hasAgriCrop': crop, 'plantingFrom': a['planting_from'],
                         'hasAppliedAmount': {'unit': a['unit'], 'numericValue': dec(a['rate'])},
                         'hasArea': dec(parcel_area), 'details': planting_details(a, parcel_area)})
        elif kind == 'harvest':
            body.update({'hasAgriParcel': parcel, 'hasAgriCrop': crop,
                         'productionAmount': {'unit': a.get('production_unit', 't'),
                                              'hasValue': dec(harvest_total(a, parcel_area))},
                         'hasArea': dec(parcel_area), 'details': harvest_details(a, parcel_area)})
        elif kind in ('fert', 'protect', 'irrig', 'compost_irrig', 'compost_add', 'compost_turn'):
            body['operatedOn'] = parcel
            if kind == 'fert':
                product = p.products.get(a.get('product')) if a.get('product') else None
                rate = a['rate']
                if a.get('product') in p.fallbacks:
                    rate *= data.PRODUCT_ROLES[a['product']].get('fallback_rate', 1.0)
                body.update({'usesFertilizer': ref('Fertilizer', id_of(product)) if product else None,
                             'hasApplicationMethod': a.get('method'),
                             'hasAppliedAmount': {'unit': a['unit'], 'numericValue': dec(rate)}})
            elif kind == 'protect':
                product = p.products.get(a.get('product')) if a.get('product') else None
                rate, unit = protection_rate(a, product)
                body.update({'usesPesticide': ref('Pesticide', id_of(product)) if product else None,
                             'hasAppliedAmount': {'unit': unit, 'numericValue': dec(rate)}})
            elif kind in ('irrig', 'compost_irrig'):
                body.update({'usesIrrigationSystem': a['system'],
                             'hasAppliedAmount': {'unit': a.get('amount_unit') or 'm3/hectare',
                                                  'numericValue': dec(a['amount'])}})
            elif kind == 'compost_add':
                body['hasCompostMaterial'] = [{'typeName': name, 'quantityValue': {'unit': unit, 'numericValue': dec(qty)}}
                                              for name, qty, unit in a['materials']]
        return body

    def run_pdm(self):
        self.log.step('seed: Pest and Disease GDD pests')
        print('Creating %d GDD pests ...' % len(self.plan.pests))
        for p in self.plan.pests:
            body = {'name': p['name'], 'eppo_code': p['eppo_code'], 'base_gdd': p['base_gdd'],
                    'description': p['description'],
                    'gdd_points': [{'start': s, 'end': e, 'descriptor': d} for s, e, d in p['gdd_points']]}
            # Who made the pest's model and where its values come from (the service requires both), and the
            # model_uuid the service gives these pests, so it is the same on every installation.
            body.update({k: p.get(k, data.EXAMPLE_SOURCE[k]) for k in data.EXAMPLE_SOURCE})
            body['model_uuid'] = str(uuid.uuid5(MODEL_NAMESPACE, 'disease:%s:%s' % (p['eppo_code'], p['name'])))
            result = self.client.post(PDM + 'disease/', body, what='Creating GDD pest "%s"' % p['name'])
            self.log.created('pdm', 'gdd pest', p['eppo_code'], (result or {}).get('id'), p['name'])

    def run_irrigation(self):
        plan = self.plan
        if plan.location_parcels:
            self.log.step('seed: Irrigation locations')
            print('Registering %d Irrigation locations (about %d s; the service looks up each elevation) ...'
                  % (len(plan.location_parcels), len(plan.location_parcels) * LOCATION_INTERVAL))
            before = {l['id'] for l in as_list(self.client.get(IRR + 'location/', what='Reading locations'), 'locations')}
            for key in plan.location_parcels:
                wkt = plan.geometry[key]['wkt']
                for attempt in range(3):
                    try:
                        self.client.post(IRR + 'location/parcel-wkt/', {'coordinates': wkt}, interval=LOCATION_INTERVAL,
                                         what='Registering the location of parcel %s' % key)
                        break
                    except ApiError as e:
                        # The elevation look-up (opentopodata.org) is rate-limited; give it time.
                        if e.status == 400 and attempt < 2 and re.search(r'elevation|topo|connect|timed out',
                                                                         json.dumps(e.body), re.I):
                            print('  elevation look-up failed; trying again in 10 s')
                            time.sleep(10)
                            continue
                        raise
            after = as_list(self.client.get(IRR + 'location/', what='Reading locations'), 'locations')
            new = [l for l in after if l['id'] not in before]
            for key in plan.location_parcels:
                lat, lon = plan.geometry[key]['centre']
                match = min(new, key=lambda l: (l['latitude'] - lat) ** 2 + (l['longitude'] - lon) ** 2, default=None)
                self.log.created('irrigation', 'location', key, match['id'] if match else None,
                                 next(x['identifier'] for x in data.PARCELS if x['key'] == key))
                if match:
                    new.remove(match)
        if plan.upload_dataset:
            cfg = data.IRRIGATION_DATASET
            rows = [dict(r, dataset_id=cfg['name']) for r in plan.sensor_rows]
            size = cfg['rows_per_request']
            self.log.step('seed: Irrigation dataset')
            print('Uploading dataset "%s" (%d readings) ...' % (cfg['name'], len(rows)))
            for i in range(0, len(rows), size):
                chunk = rows[i:i + size]
                params = {'append': 'true'} if i else None  # the first part refuses a name that exists
                self.client.post(IRR + 'dataset/', chunk, params=params,
                                 what='Uploading readings %d-%d of dataset "%s"' % (i + 1, i + len(chunk), cfg['name']))
                print('  %d of %d readings' % (i + len(chunk), len(rows)))
            self.log.created('irrigation', 'dataset', cfg['name'], cfg['name'], cfg['name'], readings=len(rows),
                             first=rows[0]['date'], last=rows[-1]['date'])


# =============================================================================================
# Main
# =============================================================================================

def check_target(base_url, target, explicit=False):
    allowed = TARGETS[target]
    scheme = allowed.get('scheme', REQUIRED_SCHEME)
    parsed = urllib.parse.urlparse(base_url)
    if not explicit and (parsed.scheme != scheme or parsed.hostname != allowed['host'] or parsed.port != allowed.get('port')):
        raise StopRun('Refusing to run against %s: without --base-url this script only works on %s (%s).'
                      % (base_url, target_url(allowed), allowed['label']))
    if not parsed.path.endswith('/api/'):
        raise StopRun('The base URL must end in /api/ (GateKeeper), e.g. %s' % target_url(allowed))


def target_url(allowed):
    port = ':%d' % allowed['port'] if allowed.get('port') else ''
    return '%s://%s%s/api/' % (allowed.get('scheme', REQUIRED_SCHEME), allowed['host'], port)


def check_account(me, wants_writes, services):
    user = (me or {}).get('user') or {}
    role = ('platform admin' if user.get('is_platform_admin') else
            'tenant admin' if user.get('is_tenant_admin') else
            'read-only account' if user.get('is_read_only') else 'tenant member')
    print('Signed in as %s (%s%s).' % (user.get('username'), role,
                                       ', tenant %s' % user.get('tenant_name') if user.get('tenant_name') else ''))
    services_info = (me or {}).get('services') or []
    for s in services_info:
        print('  service %-6s actions: %s%s' % (s.get('code'), ', '.join(s.get('actions') or []) or '-',
                                                ' (unrestricted)' if s.get('unrestricted') else ''))
    if not user.get('is_platform_admin'):
        print('  Note: GateKeeper shows this account only the farms and parcels of its own tenant (and hides records\n'
              '  whose parcel is empty). The wipe can only delete what it can see.')
    if not wants_writes:
        return
    if user.get('is_read_only'):
        raise StopRun('This account is read-only; GateKeeper refuses every change.')
    if not (user.get('is_platform_admin') or user.get('is_tenant_admin')):
        raise StopRun('Use a tenant admin or platform admin account: GateKeeper gives an ordinary member no rights on a '
                      'farm it has just created, so the new farms would be invisible to it.')
    needed = {'irrigation': 'IRM', 'pdm': 'PDM'}
    for service, code in needed.items():
        entry = next((s for s in services_info if s.get('code') == code), None)
        if service in services and entry and not entry.get('unrestricted'):
            missing = {'view', 'add', 'delete'} - set(entry.get('actions') or [])
            if missing:
                raise StopRun('The account lacks %s on the %s service.' % (', '.join(sorted(missing)), code))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Create the example farms in an OpenAgri installation, or delete its farm data (dry run by default).')
    parser.add_argument('--target', choices=sorted(TARGETS), default='local',
                        help=argparse.SUPPRESS)
    parser.add_argument('--user', required=True, help='GateKeeper username with full rights, e.g. admin')
    parser.add_argument('--wipe', action='store_true', help='delete ALL farm data of the installation, not only the examples (see README.md)')
    parser.add_argument('--seed', action='store_true', help='create the example farms')
    parser.add_argument('--yes', action='store_true', help='do not ask for confirmation')
    parser.add_argument('--dry-run', action='store_true', help='only read and show the plan (the default)')
    parser.add_argument('--services', default=','.join(SERVICES),
                        help='comma-separated subset of: %s (default: all)' % ', '.join(SERVICES))
    parser.add_argument('--base-url', default=None, help="the GateKeeper's /api/ address, e.g. https://gk.farm.example.org/api/ (default: this machine, port 8001)")
    parser.add_argument('--log-dir', default=SCRIPT_DIR, help='where created-<timestamp>.json goes')
    parser.add_argument('--verbose', action='store_true', help='list every activity and every request')
    args = parser.parse_args(argv)

    services = [s.strip() for s in args.services.split(',') if s.strip()]
    unknown = [s for s in services if s not in SERVICES]
    if unknown:
        parser.error('unknown service(s): %s' % ', '.join(unknown))
    target = TARGETS[args.target]
    if args.base_url is None:
        args.base_url = target_url(target)
    if args.wipe and not target['wipe']:
        parser.error('--wipe is not allowed with --target %s: %s is seed-only.' % (args.target, target['label']))
    dry = args.dry_run or not (args.wipe or args.seed)
    do_wipe = (args.wipe or not (args.wipe or args.seed)) and target['wipe']
    do_seed = args.seed or not (args.wipe or args.seed)

    client = None
    log = None
    try:
        check_target(args.base_url, args.target, explicit=args.base_url is not None)

        # 1. Offline checks, before anything is sent.
        geometry = build_parcel_geometry()
        sensor_rows, sensor_problems = load_sensor_rows() if 'irrigation' in services else ([], [])
        problems = validate_seed(geometry, sensor_rows, sensor_problems) if do_seed else []
        if problems:
            print('The seed data breaks %d rule(s); nothing was sent:' % len(problems))
            for p in problems:
                print('  - ' + p)
            return 1
        if do_seed:
            print('Seed data checked offline: %d farms, %d parcels, %d calendar entries, %d sensor readings - all '
                  'within the APIs\' rules.' % (len(data.FARMS), len(data.PARCELS), len(data.ACTIVITIES), len(sensor_rows)))
        if datetime.date.today() > data.RUN_DATE + datetime.timedelta(days=5):
            print('Note: the data was written for %s; the planned entries may already be in the past.' % data.RUN_DATE)

        # 2. Sign in and read.
        client = Client(args.base_url, args.user, verbose=args.verbose)
        # GK_PASSWORD in the environment allows a run without a prompt (a local test installation, say).
        password = os.environ.get('GK_PASSWORD') or getpass.getpass('GateKeeper password for %s: ' % args.user)
        client.login(password)
        del password
        me = client.get('me/', what='Reading your GateKeeper account')
        check_account(me, not dry, services)
        inv = read_inventory(client, services)
        wipe_plan = plan_wipe(inv, services) if do_wipe else None
        seed_plan = SeedPlan(client, inv, services, geometry, sensor_rows, wiping=do_wipe) if do_seed else None

        if wipe_plan is not None:
            print_wipe_plan(wipe_plan, inv, args.verbose)
        if seed_plan is not None:
            seed_plan.print(args.verbose)
            if seed_plan.blocking:
                print('\nThe seed cannot run until the problems above are fixed.')
                return 1
        print('\nRequests so far: %d.' % client.count)
        if dry:
            print('Dry run: nothing was changed. Run again with --wipe, --seed or both to make these changes.')
            return 0

        # 3. Confirm.
        steps = []
        if do_wipe:
            steps.append('DELETE the data listed under "What the wipe deletes"')
        if do_seed:
            steps.append('CREATE the data listed under "What the seed creates" (about %d requests)'
                         % seed_plan.requests_estimate())
        print('\nAbout to change %s on %s as %s:\n  - %s' % (', '.join(services), args.base_url, args.user,
                                                        '\n  - '.join(steps)))
        answer = target['confirm'] if args.yes else input('Type %s to continue: ' % target['confirm'])
        if answer.strip() != target['confirm']:
            print('Nothing was changed.')
            return 1

        # 4. Change.
        log = RunLog(args.log_dir, args.base_url, args.user, [m for m, on in (('wipe', do_wipe), ('seed', do_seed)) if on])
        print('Logging every change to %s' % log.path)
        if do_wipe:
            run_wipe(client, inv, services, log)
            print('Wipe finished: %d records deleted.' % len(log.doc['deleted']))
        if do_seed:
            seeder = Seeder(client, seed_plan, log)
            if 'farmcalendar' in services:
                seeder.run_farm_calendar()
            if 'pdm' in services:
                seeder.run_pdm()
            if 'irrigation' in services:
                seeder.run_irrigation()
            print('Seed finished: %d records created.' % len(log.doc['created']))
        log.finish('finished', requests=client.count)
        print('Done after %d requests. Log: %s' % (client.count, log.path))
        if do_wipe and 'farmcalendar' in services:
            print('GateKeeper keeps the deleted farms and parcels in its cache until you run, on the GateKeeper server:\n'
                  '  python manage.py sync_farmcalendar_catalog')
        return 0
    except (StopRun, KeyboardInterrupt) as e:
        message = 'Stopped by you (Ctrl+C).' if isinstance(e, KeyboardInterrupt) else str(e)
        print('\n' + message)
        if log:
            log.finish('failed', error=message, requests=client.count if client else 0)
            print('How far it got: step "%s", %d deleted and %d created before stopping; all are listed in %s'
                  % (log.doc['step'], len(log.doc['deleted']), len(log.doc['created']), log.path))
        elif client:
            print('Nothing was changed (%d requests made: sign-in and reads only).' % client.count)
        return 1


if __name__ == '__main__':
    sys.exit(main())
