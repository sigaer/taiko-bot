"""Reproduce the 0.40.1 windows on both previously observed cohorts."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.recommendation_pilot.replay_dimension_v2 import run


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('root', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    results = {key: run(args.root, count, skip) for key, count, skip in
               [('calibration', 32, 0), ('previous_review', 16, 32)]}
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
