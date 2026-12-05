"""Module entrypoint (`python -m wco_hs_cipl`)."""

import sys

from .validator import main

if __name__ == "__main__":
    sys.exit(main())
