"""Names reserved by the GUI's dynamic-expression evaluation context."""
from __future__ import annotations

import base64
from typing import Any

DYNAMIC_VAR_RESERVED_NAMES = frozenset({
    "pi",
    "e",
    "sqrt",
    "sin",
    "cos",
    "tan",
    "abs",
    "min",
    "max",
    "round",
    "sum",
    "len",
    "list",
    "int",
    "float",
    "str",
    "bool",
    "dimension",
    "n_bodies",
    "avatar",
    "group",
    "material",
    "model",
    "avatars_by_color",
    "avatars_by_material",
    "avatars_by_type",
    "avatars_by_origin",
})

_VALUE_TAG = "__lmgc90_dynamic_value__"
_VARS_TAG = "__lmgc90_dynamic_vars__"


def _encode_nested(value: Any) -> dict[str, Any]:
    return {_VALUE_TAG: 1, **_encode_value(value)}


def _encode_value(value: Any) -> dict[str, Any]:
    import numpy as np

    if value is None or isinstance(value, (bool, int, str)):
        return {"t": "scalar", "v": value}
    if isinstance(value, float):
        return {"t": "float", "v": repr(value)}
    if isinstance(value, complex):
        return {"t": "complex", "r": repr(value.real), "i": repr(value.imag)}
    if isinstance(value, bytes):
        return {"t": "bytes", "v": base64.b64encode(value).decode("ascii")}
    if isinstance(value, tuple):
        return {"t": "tuple", "v": [_encode_nested(item) for item in value]}
    if isinstance(value, list):
        return {"t": "list", "v": [_encode_nested(item) for item in value]}
    if isinstance(value, dict):
        return {
            "t": "dict",
            "v": [
                [_encode_nested(key), _encode_nested(item)]
                for key, item in value.items()
            ],
        }
    if isinstance(value, set):
        return {"t": "set", "v": [_encode_nested(item) for item in value]}
    if isinstance(value, frozenset):
        return {"t": "frozenset", "v": [_encode_nested(item) for item in value]}
    if isinstance(value, np.ndarray):
        if value.dtype.hasobject:
            return {
                "t": "ndarray_object",
                "shape": list(value.shape),
                "v": [
                    _encode_nested(item)
                    for item in np.ascontiguousarray(value).ravel()
                ],
            }
        return {
            "t": "ndarray",
            "dtype": value.dtype.str,
            "shape": list(value.shape),
            "v": base64.b64encode(np.ascontiguousarray(value).tobytes()).decode(
                "ascii"
            ),
        }
    if isinstance(value, np.generic):
        return {
            "t": "numpy_scalar",
            "dtype": value.dtype.str,
            "v": base64.b64encode(np.asarray(value).tobytes()).decode("ascii"),
        }
    raise TypeError(
        f"dynamic variable value type {type(value).__name__!r} is not serializable"
    )


def _decode_value(data: Any) -> Any:
    import numpy as np

    if not isinstance(data, dict) or data.get(_VALUE_TAG) != 1:
        return data
    kind = data.get("t")
    value = data.get("v")
    if kind == "scalar":
        return value
    if kind == "float":
        return float(value)
    if kind == "complex":
        return complex(float(data["r"]), float(data["i"]))
    if kind == "bytes":
        return base64.b64decode(value.encode("ascii"))
    if kind == "tuple":
        return tuple(_decode_value(item) for item in value)
    if kind == "list":
        return [_decode_value(item) for item in value]
    if kind == "dict":
        return {
            _decode_value(key): _decode_value(item)
            for key, item in value
        }
    if kind == "set":
        return {_decode_value(item) for item in value}
    if kind == "frozenset":
        return frozenset(_decode_value(item) for item in value)
    if kind == "ndarray":
        raw = base64.b64decode(value.encode("ascii"))
        array = np.frombuffer(raw, dtype=np.dtype(data["dtype"]))
        return array.reshape(tuple(data["shape"])).copy()
    if kind == "ndarray_object":
        array = np.empty(tuple(data["shape"]), dtype=object)
        items = [_decode_value(item) for item in value]
        array.ravel()[:] = items
        return array
    if kind == "numpy_scalar":
        raw = base64.b64decode(value.encode("ascii"))
        return np.frombuffer(raw, dtype=np.dtype(data["dtype"]))[0]
    raise ValueError(f"unknown dynamic variable value type {kind!r}")


def dynamic_var_value_to_json(value: Any) -> dict[str, Any]:
    """Serialize one dynamic variable value with exact type information."""
    encoded = _encode_value(value)
    return {_VALUE_TAG: 1, **encoded}


def dynamic_var_value_from_json(data: Any) -> Any:
    """Restore one dynamic variable value; legacy raw values remain unchanged."""
    return _decode_value(data)


def dynamic_vars_to_json(values: dict[str, Any]) -> dict[str, Any]:
    """Serialize the complete dynamic_vars mapping without type loss."""
    return {
        _VARS_TAG: 1,
        "values": [
            [dynamic_var_value_to_json(name), dynamic_var_value_to_json(value)]
            for name, value in values.items()
        ],
    }


def dynamic_vars_from_json(data: Any) -> dict[str, Any]:
    """Restore dynamic_vars; accept legacy normal mappings."""
    if isinstance(data, dict) and data.get(_VARS_TAG) == 1:
        result = {}
        for name_data, value_data in data.get("values", []):
            name = dynamic_var_value_from_json(name_data)
            value = dynamic_var_value_from_json(value_data)
            result[name] = value
        return result
    if isinstance(data, dict):
        return dict(data)
    return {}
