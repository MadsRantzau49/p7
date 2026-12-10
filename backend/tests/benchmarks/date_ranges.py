"""Measure click-to-map time for all twelve increasing-date-range queries."""

import argparse

from performance import run

if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run(dates=True)
