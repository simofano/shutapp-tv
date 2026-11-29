#!/usr/bin/env python3
"""Avvio di shutApp senza installare il pacchetto: python3 run.py <comando>."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shutapp_tv.cli import main  # noqa: E402

sys.exit(main())
