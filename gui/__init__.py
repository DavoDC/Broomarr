"""The Broomarr GUI package. The one thing done here is putting src/ on
sys.path, so every gui.* module imports broomarr/reclaim regardless of which
module is imported first."""
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
