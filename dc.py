# DragonControl | créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari | licence MIT (voir LICENSE)
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dragoncontrol.cli import main  # noqa: E402

sys.exit(main())
