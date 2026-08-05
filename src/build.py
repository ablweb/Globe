#!/usr/bin/env python3
"""
Single entry point for the globe build: regenerates entities data from
ne50.geojson via build_data.py, then splices it into template.html to
produce the final self-contained globe.html.

Usage:
  python3 build.py                 # full dataset -> ../globe.html
  python3 build.py --simple        # no dependencies/territories, no non-UN-recognized
                                    # states, no small islands/microstates -> ../globe_simple.html
  python3 build.py --game          # simple, plus no microstates at all (non-island ones
                                    # merged into their closest neighbor) -> ../globe_game.html
  python3 build.py --simple --min-area 1.0 --out /path/to/out.html

Note: the checked-in entities.json (full mode) has two manual merges
(Jersey+Guernsey, Saint Martin+Sint Maarten) applied on top of what
build_data.py itself produces - a plain `--out entities.json` full rebuild
would lose those, so full mode reuses the existing file instead of
regenerating it.
"""
import argparse, os, subprocess, sys

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SRC_DIR)
DEFAULT_FULL_OUT = os.path.join(PROJECT_DIR, 'globe.html')
DEFAULT_SIMPLE_OUT = os.path.join(PROJECT_DIR, 'globe_simple.html')
DEFAULT_GAME_OUT = os.path.join(PROJECT_DIR, 'globe_game.html')

parser = argparse.ArgumentParser()
parser.add_argument('--simple', action='store_true',
                     help='build the simplified globe (see build_data.py --simple)')
parser.add_argument('--game', action='store_true',
                     help='build the game globe - simple, minus all microstates (see build_data.py --game)')
parser.add_argument('--min-area', type=float, default=None,
                     help='forwarded to build_data.py --min-area (only meaningful with --simple/--game)')
parser.add_argument('--data', default=None,
                     help='use an existing entities json instead of regenerating it '
                          '(e.g. the hand-merged entities.json for full mode)')
parser.add_argument('--out', default=None, help='output html path')
args = parser.parse_args()

TIER = 'game' if args.game else ('simple' if args.simple else 'full')

if args.data:
    data_path = args.data
else:
    data_path = os.path.join(SRC_DIR, {'game': 'entities.game.json', 'simple': 'entities.simple.json',
                                        'full': 'entities.json'}[TIER])
    if TIER != 'full' or not os.path.exists(data_path):
        cmd = [sys.executable, os.path.join(SRC_DIR, 'build_data.py'), '--out', data_path]
        if args.game:
            cmd.append('--game')
        elif args.simple:
            cmd.append('--simple')
        if args.min_area is not None:
            cmd += ['--min-area', str(args.min_area)]
        subprocess.run(cmd, check=True)
    else:
        print('using existing', data_path, '(pass --data to force, or delete it to regenerate)')

tpl = open(os.path.join(SRC_DIR, 'template.html')).read()
data = open(data_path).read()
html = tpl.replace('__DATA__', data)

out_path = args.out or {'game': DEFAULT_GAME_OUT, 'simple': DEFAULT_SIMPLE_OUT, 'full': DEFAULT_FULL_OUT}[TIER]
with open(out_path, 'w') as fh:
    fh.write(html)
print('wrote', out_path, '(%d bytes)' % os.path.getsize(out_path))
