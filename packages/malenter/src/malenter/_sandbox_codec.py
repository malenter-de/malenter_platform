"""Generic type-driven JSON codec and strict validator for sandboxed readers.

Serializes dataclass readings to plain JSON and reconstructs them on the host
side by validating every value against the reader's own Python type
annotations. Uses only the standard library (``json``, ``dataclasses``,
``typing``) — never ``pickle``, ``marshal`` or ``eval`` — and carries no
knowledge of any domain or reader types.
"""

from __future__ import annotations

import dataclasses
import json
import math
import types
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints


class CodecError(ValueError):
    """Raised when sandbox output cannot be encoded or fails type validation."""


@cache
def _dataclass_hints(cls: type[Any]) -> dict[str, Any]:
    return get_type_hints(cls)


@cache
def _dataclass_field_names(cls: type[Any]) -> frozenset[str]:
    return frozenset(f.name for f in dataclasses.fields(cls))


def to_json_data(value: Any) -> Any:
    """Convert a reader return value into plain JSON-serializable Python objects."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            msg = f"Cannot encode non-finite float: {value!r}"
            raise CodecError(msg)
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            msg = f"Cannot encode non-finite Decimal: {value!r}"
            raise CodecError(msg)
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_json_data(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple)):
        return [to_json_data(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [to_json_data(item) for item in sorted(value, key=repr)]
    if isinstance(value, Mapping):
        encoded: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(key, bool) or not isinstance(key, (str, int)):
                msg = f"Unsupported mapping key type {type(key).__name__} in JSON encoding"
                raise CodecError(msg)
            encoded[str(key)] = to_json_data(item)
        return encoded
    msg = f"Unsupported value type {type(value).__name__} in JSON encoding"
    raise CodecError(msg)


def _decode_int_key(raw_key: Any, path: str) -> int:
    if not isinstance(raw_key, str):
        msg = f"{path}: expected stringified integer dict key, got {type(raw_key).__name__}"
        raise CodecError(msg)
    try:
        parsed = int(raw_key, 10)
    except ValueError as exc:
        msg = f"{path}: invalid integer dict key {raw_key!r}"
        raise CodecError(msg) from exc
    if str(parsed) != raw_key:
        msg = f"{path}: non-canonical integer dict key {raw_key!r}"
        raise CodecError(msg)
    return parsed


def _decode_dataclass(data: Any, cls: type[Any], path: str) -> Any:
    if not isinstance(data, dict):
        msg = f"{path}: expected object for {cls.__name__}, got {type(data).__name__}"
        raise CodecError(msg)
    fields = dataclasses.fields(cls)
    allowed = _dataclass_field_names(cls)
    extra = sorted(k for k in data if k not in allowed)
    if extra:
        msg = f"{path}: unexpected field(s) for {cls.__name__}: {', '.join(extra)}"
        raise CodecError(msg)
    hints = _dataclass_hints(cls)
    kwargs: dict[str, Any] = {}
    for field_info in fields:
        name = field_info.name
        field_path = f"{path}.{name}"
        if name in data:
            field_type = hints.get(name, Any)
            kwargs[name] = from_json_data(data[name], field_type, _path=field_path)
        elif field_info.default is not dataclasses.MISSING:
            kwargs[name] = field_info.default
        elif field_info.default_factory is not dataclasses.MISSING:
            kwargs[name] = field_info.default_factory()
        else:
            msg = f"{field_path}: missing required field for {cls.__name__}"
            raise CodecError(msg)
    return cls(**kwargs)


def _decode_union(data: Any, args: tuple[Any, ...], path: str) -> Any:
    if data is None:
        if types.NoneType in args:
            return None
        msg = f"{path}: null is not allowed"
        raise CodecError(msg)

    non_none = [arg for arg in args if arg is not types.NoneType]
    if len(non_none) == 1:
        return from_json_data(data, non_none[0], _path=path)

    # When choosing among dataclass variants for a JSON object, prefer exact key matches first.
    if isinstance(data, dict):
        data_keys = frozenset(data.keys())
        dc_variants = [
            arg for arg in non_none if isinstance(arg, type) and dataclasses.is_dataclass(arg)
        ]
        exact = [cls for cls in dc_variants if _dataclass_field_names(cls) == data_keys]
        ordered = exact + [arg for arg in non_none if arg not in exact]
    else:
        ordered = non_none

    errors: list[str] = []
    for candidate in ordered:
        try:
            return from_json_data(data, candidate, _path=path)
        except CodecError as exc:
            errors.append(str(exc))
    msg = f"{path}: value did not match any union variant ({'; '.join(errors[:3])})"
    raise CodecError(msg)


def from_json_data(data: Any, target_type: Any, *, _path: str = "$") -> Any:
    """Validate and reconstruct ``data`` strictly against ``target_type``."""
    if target_type is Any or target_type is object:
        return data
    if target_type is types.NoneType or target_type is None:
        if data is not None:
            msg = f"{_path}: expected null, got {type(data).__name__}"
            raise CodecError(msg)
        return None

    origin = get_origin(target_type)
    args = get_args(target_type)

    if origin is Union or origin is types.UnionType:
        return _decode_union(data, args, _path)

    if origin is Literal:
        for allowed in args:
            if type(data) is type(allowed) and data == allowed:
                return data
        msg = f"{_path}: value {data!r} is not one of Literal{list(args)!r}"
        raise CodecError(msg)

    if origin is list:
        if not isinstance(data, list):
            msg = f"{_path}: expected list, got {type(data).__name__}"
            raise CodecError(msg)
        elem_type = args[0] if args else Any
        return [
            from_json_data(item, elem_type, _path=f"{_path}[{i}]") for i, item in enumerate(data)
        ]

    if origin is tuple:
        if not isinstance(data, list):
            msg = f"{_path}: expected array for tuple, got {type(data).__name__}"
            raise CodecError(msg)
        if len(args) == 2 and args[1] is Ellipsis:
            elem_type = args[0]
            return tuple(
                from_json_data(item, elem_type, _path=f"{_path}[{i}]")
                for i, item in enumerate(data)
            )
        if args:
            if len(data) != len(args):
                msg = f"{_path}: expected tuple of length {len(args)}, got {len(data)}"
                raise CodecError(msg)
            return tuple(
                from_json_data(item, arg, _path=f"{_path}[{i}]")
                for i, (item, arg) in enumerate(zip(data, args, strict=True))
            )
        return tuple(data)

    if origin in (set, frozenset):
        if not isinstance(data, list):
            msg = f"{_path}: expected array for {origin.__name__}, got {type(data).__name__}"
            raise CodecError(msg)
        elem_type = args[0] if args else Any
        decoded = [
            from_json_data(item, elem_type, _path=f"{_path}[{i}]") for i, item in enumerate(data)
        ]
        return frozenset(decoded) if origin is frozenset else set(decoded)

    if origin is dict:
        if not isinstance(data, dict):
            msg = f"{_path}: expected object for dict, got {type(data).__name__}"
            raise CodecError(msg)
        key_type = args[0] if len(args) >= 1 else str
        val_type = args[1] if len(args) >= 2 else Any
        out: dict[Any, Any] = {}
        for raw_key, raw_val in data.items():
            if key_type is str:
                if not isinstance(raw_key, str):
                    msg = f"{_path}: expected str dict key, got {type(raw_key).__name__}"
                    raise CodecError(msg)
                key: Any = raw_key
            elif key_type is int:
                key = _decode_int_key(raw_key, _path)
            else:
                msg = f"{_path}: unsupported dict key type {key_type!r}"
                raise CodecError(msg)
            out[key] = from_json_data(raw_val, val_type, _path=f"{_path}[{raw_key!r}]")
        return out

    if target_type is bool:
        if not isinstance(data, bool):
            msg = f"{_path}: expected bool, got {type(data).__name__}"
            raise CodecError(msg)
        return data

    if target_type is int:
        if isinstance(data, bool) or not isinstance(data, int):
            msg = f"{_path}: expected int, got {type(data).__name__}"
            raise CodecError(msg)
        return data

    if target_type is float:
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            msg = f"{_path}: expected float, got {type(data).__name__}"
            raise CodecError(msg)
        val = float(data)
        if not math.isfinite(val):
            msg = f"{_path}: float must be finite, got {data!r}"
            raise CodecError(msg)
        return val

    if target_type is str:
        if not isinstance(data, str):
            msg = f"{_path}: expected str, got {type(data).__name__}"
            raise CodecError(msg)
        return data

    if target_type is Decimal:
        if not isinstance(data, str):
            msg = f"{_path}: expected decimal string, got {type(data).__name__}"
            raise CodecError(msg)
        try:
            dec = Decimal(data)
        except InvalidOperation as exc:
            msg = f"{_path}: invalid Decimal {data!r}"
            raise CodecError(msg) from exc
        if not dec.is_finite():
            msg = f"{_path}: Decimal must be finite, got {data!r}"
            raise CodecError(msg)
        return dec

    if target_type is datetime:
        if not isinstance(data, str):
            msg = f"{_path}: expected ISO datetime string, got {type(data).__name__}"
            raise CodecError(msg)
        try:
            return datetime.fromisoformat(data)
        except ValueError as exc:
            msg = f"{_path}: invalid ISO datetime {data!r}"
            raise CodecError(msg) from exc

    if target_type is date:
        if not isinstance(data, str):
            msg = f"{_path}: expected ISO date string, got {type(data).__name__}"
            raise CodecError(msg)
        try:
            return date.fromisoformat(data)
        except ValueError as exc:
            msg = f"{_path}: invalid ISO date {data!r}"
            raise CodecError(msg) from exc

    if target_type is Path:
        if not isinstance(data, str):
            msg = f"{_path}: expected path string, got {type(data).__name__}"
            raise CodecError(msg)
        return Path(data)

    if isinstance(target_type, type) and dataclasses.is_dataclass(target_type):
        return _decode_dataclass(data, target_type, _path)

    msg = f"{_path}: unsupported target type {target_type!r}"
    raise CodecError(msg)


def dumps_typed(value: Any) -> str:
    """Serialize ``value`` to a strict UTF-8 JSON string (no NaN/Infinity)."""
    return json.dumps(to_json_data(value), allow_nan=False, separators=(",", ":"))


def loads_typed(raw: bytes | str, target_type: Any) -> Any:
    """Parse JSON ``raw`` and validate it strictly against ``target_type``."""
    try:
        parsed = json.loads(raw)
        return from_json_data(parsed, target_type)
    except CodecError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        msg = f"Invalid JSON payload from sandboxed reader: {exc}"
        raise CodecError(msg) from exc
