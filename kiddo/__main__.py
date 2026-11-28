"""Allows running `python -m kiddo <file.kid>` from anywhere."""

import sys
from kiddo.cli import main

if __name__ == "__main__":
    sys.exit(main())
