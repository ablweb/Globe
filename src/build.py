#!/usr/bin/env python3
"""
Single entry point for the globe build. Regenerates entities data from
ne50.geojson via build_data.py, then splices it into template.html to
produce the final self-contained globe.html.

Usage:
  python3 build.py                  # default (simple) tier -> ../globe.html
  python3 build.py --all            # everything - all dependencies, disputed
                                     # territories, microstates, tiny islands
                                     # -> ../globe_all.html
  python3 build.py --minimal        # simple, minus ALL microstates too
                                     # -> ../globe_minimal.html
  python3 build.py --min-area 1.0 --out /path/to/out.html
"""
import argparse, os, subprocess, sys

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SRC_DIR)

parser = argparse.ArgumentParser()
tier_group = parser.add_mutually_exclusive_group()
tier_group.add_argument('--all', action='store_true', help='build the --all tier (see build_data.py --all).')
tier_group.add_argument('--minimal', action='store_true', help='build the --minimal tier (see build_data.py --minimal).')
parser.add_argument('--min-area', type=float, default=None, help='forwarded to build_data.py --min-area.')
parser.add_argument('--simplify-tolerance', type=float, default=None, help='forwarded to build_data.py --simplify-tolerance.')
parser.add_argument('--data', default=None, help='use an existing entities json instead of regenerating it.')
parser.add_argument('--out', default=None, help='output html path.')
args = parser.parse_args()

TIER = 'minimal' if args.minimal else ('all' if args.all else 'simple')

if args.data:
    data_path = args.data
else:
    data_path = os.path.join(SRC_DIR, {'all': 'entities.all.json', 'minimal': 'entities.minimal.json',
                                        'simple': 'entities.json'}[TIER])
    cmd = [sys.executable, os.path.join(SRC_DIR, 'build_data.py'), '--out', data_path]
    if args.all:
        cmd.append('--all')
    elif args.minimal:
        cmd.append('--minimal')
    if args.min_area is not None:
        cmd += ['--min-area', str(args.min_area)]
    if args.simplify_tolerance is not None:
        cmd += ['--simplify-tolerance', str(args.simplify_tolerance)]
    subprocess.run(cmd, check=True)

tpl = open(os.path.join(SRC_DIR, 'template.html')).read()
data = open(data_path).read()
html = tpl.replace('__DATA__', data)

out_path = args.out or os.path.join(PROJECT_DIR, {
    'all': 'globe_all.html', 'minimal': 'globe_minimal.html', 'simple': 'globe.html',
}[TIER])
with open(out_path, 'w') as fh:
    fh.write(html)
print('wrote', out_path, '(%d bytes)' % os.path.getsize(out_path))
