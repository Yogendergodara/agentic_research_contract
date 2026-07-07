import sys
from pathlib import Path

_LEGAL_ROOT = Path(__file__).resolve().parents[1].parent
if str(_LEGAL_ROOT) not in sys.path:
    sys.path.insert(0, str(_LEGAL_ROOT))
