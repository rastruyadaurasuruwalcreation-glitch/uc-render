"""Adapter registry. Built-ins are listed here; extra adapters load from the machine config
("plugins": ["package.module:ClassName"]) so new engines need no core edits."""
import importlib
from .threejs import ThreeJSAdapter
from .ffcard import FFCardAdapter
from .hyperframes import HyperFramesAdapter

REGISTRY = {a.name: a for a in (ThreeJSAdapter, FFCardAdapter, HyperFramesAdapter)}

def _load_plugins(config):
    for spec in config.raw.get("plugins", []):
        mod, _, cls = spec.partition(":")
        k = getattr(importlib.import_module(mod), cls)
        REGISTRY.setdefault(k.name, k)

def get(name, config):
    _load_plugins(config)
    if name not in REGISTRY:
        raise KeyError(f"unknown adapter '{name}'. Known: {sorted(REGISTRY)}")
    return REGISTRY[name](config)
