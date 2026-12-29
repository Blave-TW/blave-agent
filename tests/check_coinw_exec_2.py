"""Part 2 of 4 of the scenarios in tests/coinw_exec_cases.py, which says what each of them is.

Run: cd blave-agent && .venv/bin/python tests/check_coinw_exec_2.py [scenario]
"""
import sys

from coinw_exec_cases import run

if __name__ == "__main__":
    sys.exit(run(__file__, 1))
