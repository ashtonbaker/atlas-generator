"""Shared FileGDB discovery and schema validation (no Fiona dependency)."""
from pathlib import Path
import pyogrio


def resolve_gdb(path):
    path = Path(path)
    if not path.is_dir():
        raise FileNotFoundError(f'Geodatabase directory not found: {path}. Run scripts/prepare_data.py.')
    if any(path.glob('*.gdbtable')):
        return path
    matches = sorted(p for p in path.rglob('*.gdb') if p.is_dir() and any(p.glob('*.gdbtable')))
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f'{path}: expected exactly one FileGDB containing .gdbtable files; found {matches}. Check extraction.')


def hydro_layer(path, fields):
    path = resolve_gdb(path)
    if 'OpenFileGDB' not in pyogrio.list_drivers():
        raise RuntimeError('Pyogrio lacks the OpenFileGDB driver. Check the uv environment.')
    try:
        for name, geometry_type in pyogrio.list_layers(path):
            if geometry_type and set(fields).issubset(pyogrio.read_info(path, layer=name)['fields']):
                return path, name
    except Exception as exc:
        raise RuntimeError(f'Cannot read FileGDB {path}: {exc}. Check extraction and Pyogrio/GDAL driver support.') from exc
    raise ValueError(f'{path}: no spatial layer with required fields {fields}')
