#!/usr/bin/env python3
"""Extract GPS coordinates from Strava activity files and save as JSON."""

import csv
import gzip
import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

try:
    import fitparse
    HAS_FITPARSE = True
except ImportError:
    HAS_FITPARSE = False
    print("Warning: fitparse not available, skipping FIT files")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, 'activities.csv')
OUT_PATH = os.path.join(BASE_DIR, 'tracks.json')

GPX_NS = {'gpx': 'http://www.topografix.com/GPX/1/1'}
TCX_NS = {'tcx': 'http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2'}

SAMPLE_EVERY = 5  # keep every Nth point to reduce file size


def parse_gpx(data: bytes) -> list[tuple[float, float]]:
    root = ET.fromstring(data)
    ns = GPX_NS
    # Try with namespace first
    pts = root.findall('.//gpx:trkpt', ns)
    if not pts:
        # Try without namespace
        pts = root.findall('.//{http://www.topografix.com/GPX/1/1}trkpt')
    if not pts:
        pts = root.findall('.//trkpt')
    coords = []
    for i, pt in enumerate(pts):
        if i % SAMPLE_EVERY != 0:
            continue
        lat = pt.get('lat')
        lon = pt.get('lon')
        if lat and lon:
            coords.append([round(float(lat), 5), round(float(lon), 5)])
    return coords


def parse_tcx(data: bytes) -> list[tuple[float, float]]:
    root = ET.fromstring(data)
    coords = []
    # Find all Position elements
    positions = root.findall('.//{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}Position')
    if not positions:
        positions = root.findall('.//Position')
    for i, pos in enumerate(positions):
        if i % SAMPLE_EVERY != 0:
            continue
        lat_el = pos.find('{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}LatitudeDegrees')
        lon_el = pos.find('{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}LongitudeDegrees')
        if lat_el is None:
            lat_el = pos.find('LatitudeDegrees')
            lon_el = pos.find('LongitudeDegrees')
        if lat_el is not None and lon_el is not None:
            try:
                coords.append([round(float(lat_el.text), 5), round(float(lon_el.text), 5)])
            except (ValueError, TypeError):
                pass
    return coords


def parse_fit(path: str) -> list[tuple[float, float]]:
    if not HAS_FITPARSE:
        return []
    coords = []
    try:
        ff = fitparse.FitFile(path)
        i = 0
        for record in ff.get_messages('record'):
            data = {d.name: d.value for d in record}
            lat = data.get('position_lat')
            lon = data.get('position_long')
            if lat is not None and lon is not None:
                if i % SAMPLE_EVERY == 0:
                    # FIT uses semicircles: multiply by (180 / 2^31)
                    lat_deg = lat * (180.0 / 2**31)
                    lon_deg = lon * (180.0 / 2**31)
                    coords.append([round(lat_deg, 5), round(lon_deg, 5)])
                i += 1
    except Exception as e:
        pass
    return coords


def get_coords(filename: str) -> list:
    full_path = os.path.join(BASE_DIR, filename)
    if not os.path.exists(full_path):
        return []

    try:
        if filename.endswith('.gpx.gz'):
            with gzip.open(full_path) as f:
                return parse_gpx(f.read())
        elif filename.endswith('.gpx'):
            with open(full_path, 'rb') as f:
                return parse_gpx(f.read())
        elif filename.endswith('.tcx.gz'):
            with gzip.open(full_path) as f:
                return parse_tcx(f.read())
        elif filename.endswith('.tcx'):
            with open(full_path, 'rb') as f:
                return parse_tcx(f.read())
        elif filename.endswith('.fit.gz'):
            # fitparse can handle gzipped files directly
            with gzip.open(full_path) as gz:
                import tempfile
                with tempfile.NamedTemporaryFile(suffix='.fit', delete=False) as tmp:
                    tmp.write(gz.read())
                    tmp_path = tmp.name
            coords = parse_fit(tmp_path)
            os.unlink(tmp_path)
            return coords
        elif filename.endswith('.fit'):
            return parse_fit(full_path)
    except Exception as e:
        print(f"  Error {filename}: {e}", file=sys.stderr)
    return []


def main():
    activities = []
    with open(CSV_PATH) as f:
        reader = csv.DictReader(f)
        for row in reader:
            atype = row['Activity Type']
            if atype not in ('Run', 'Walk'):
                continue
            filename = row['Filename']
            if not filename:
                continue
            date_str = row['Activity Date']
            # Parse date
            try:
                date = datetime.strptime(date_str, '%b %d, %Y, %I:%M:%S %p')
                date_iso = date.strftime('%Y-%m-%d')
            except:
                date_iso = ''
            activities.append({
                'id': row['Activity ID'],
                'date': date_iso,
                'type': atype,
                'name': row['Activity Name'],
                'dist': round(float(row['Distance'] or 0) / 1000, 2),
                'filename': filename,
            })

    print(f"Processing {len(activities)} activities...")
    tracks = []
    for i, act in enumerate(activities):
        sys.stdout.write(f"\r  {i+1}/{len(activities)} {act['filename'][:50]}...")
        sys.stdout.flush()
        coords = get_coords(act['filename'])
        if coords:
            tracks.append({
                'id': act['id'],
                'date': act['date'],
                'type': act['type'],
                'name': act['name'],
                'dist': act['dist'],
                'coords': coords,
            })

    print(f"\nDone: {len(tracks)} tracks with GPS data")

    with open(OUT_PATH, 'w') as f:
        json.dump(tracks, f, separators=(',', ':'))

    size_mb = os.path.getsize(OUT_PATH) / 1024 / 1024
    print(f"Saved to tracks.json ({size_mb:.1f} MB)")


if __name__ == '__main__':
    main()
