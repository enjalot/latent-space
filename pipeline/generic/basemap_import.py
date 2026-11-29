"""Import pieces of the public recipe (latent-basemap checkout) in-process, for the few calls build_map.py makes directly."""
import importlib
import sys
from pathlib import Path


def recipe_rooms(root):
    root = str(Path(root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    return importlib.import_module('basemap.recipe.rooms')
