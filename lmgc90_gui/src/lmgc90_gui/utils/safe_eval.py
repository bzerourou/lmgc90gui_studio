"""Restricted expression evaluator (AST) for numeric fields and dynamic variables."""
from __future__ import annotations

import ast
import math
import numbers
import operator
import re
import types
from typing import Any

from .eval_context import (
    AvatarProxy,
    _AvatarList,
    _GroupMap,
    _MaterialMap,
    _MaterialProxy,
    _ModelMap,
    _ModelProxy,
    _NodeProxy,
    _NodesView,
)

_MAX_POWER_EXPONENT = 1000
_MAX_POWER_BITS = 100_000
_GUI_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LMGC_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _safe_power(base: Any, exponent: Any) -> Any:
    if isinstance(base, numbers.Integral):
        base = int(base)
    elif isinstance(base, numbers.Real):
        base = float(base)
        if not math.isfinite(base):
            raise ValueError("base de puissance non finie")
    else:
        raise ValueError("la puissance exige des nombres réels")

    if isinstance(exponent, numbers.Integral):
        exponent = int(exponent)
    elif isinstance(exponent, numbers.Real):
        exponent = float(exponent)
        if not math.isfinite(exponent):
            raise ValueError("exposant non fini")
    else:
        raise ValueError("la puissance exige des nombres réels")

    if abs(exponent) > _MAX_POWER_EXPONENT:
        raise ValueError(f"exposant limité à ±{_MAX_POWER_EXPONENT}")
    if (
        isinstance(base, int)
        and isinstance(exponent, int)
        and exponent > 0
        and abs(base) > 1
        and base.bit_length() * exponent > _MAX_POWER_BITS
    ):
        raise ValueError("résultat de puissance trop volumineux")
    return operator.pow(base, exponent)


_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_power,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
_CMP = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
_ALLOWED_FUNCS = {
    "pi": math.pi,
    "e": math.e,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sum": sum,
    "len": len,
    "list": list,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
}
_ALLOWED_CONTEXT_FUNCS = frozenset({
    "avatars_by_color",
    "avatars_by_material",
    "avatars_by_type",
    "avatars_by_origin",
})
_SAFE_PROXY_TYPES = frozenset({
    AvatarProxy,
    _AvatarList,
    _GroupMap,
    _MaterialMap,
    _MaterialProxy,
    _ModelMap,
    _ModelProxy,
    _NodeProxy,
    _NodesView,
})
_SAFE_ATTRIBUTES = {
    AvatarProxy: frozenset({
        "index", "center", "x", "y", "z", "radius", "color", "material_name",
        "model_name", "avatar_type", "origin", "generation_type", "is_hollow",
        "nb_vertices", "vertices", "axis", "contactors", "wall_params",
        "mesh_params", "brick_lx", "brick_ly", "brick_lz", "nodes",
    }),
    _NodeProxy: frozenset({"coor"}),
    _MaterialProxy: frozenset({"name", "density", "material_type"}),
    _ModelProxy: frozenset({"name", "physics", "element", "dimension"}),
}


def _is_safe_eval_value(value: Any) -> bool:
    value_type = type(value)
    if value_type in (type(None), bool, int, float, complex, str, bytes):
        return True
    if value_type in (list, tuple):
        return all(_is_safe_eval_value(item) for item in value)
    if value_type is dict:
        return all(
            _is_safe_eval_value(key) and _is_safe_eval_value(item)
            for key, item in value.items()
        )
    if value_type in _SAFE_PROXY_TYPES:
        return True
    return (
        value_type.__module__ == "numpy"
        and isinstance(value, numbers.Number)
    )


def _safe_attribute(obj: Any, name: str) -> Any:
    allowed = _SAFE_ATTRIBUTES.get(type(obj), ())
    is_material_property = (
        type(obj) is _MaterialProxy
        and type(obj._m.properties) is dict
        and name in obj._m.properties
    )
    if name not in allowed and not is_material_property:
        raise ValueError("accès à cet attribut non autorisé")
    value = getattr(obj, name)
    if callable(value) or not _is_safe_eval_value(value):
        raise ValueError("valeur d'attribut non autorisée")
    return value


class SafeEvaluator:
    def __init__(self, allowed_names: dict[str, Any] | None = None):
        self.allowed_names = {**(allowed_names or {}), **_ALLOWED_FUNCS}

    def eval_expression(self, expr: str) -> Any:
        tree = ast.parse(expr, mode="eval")
        return _eval(tree.body, self.allowed_names)


def safe_eval(expr: str, context: dict[str, Any] | None = None) -> Any:
    return SafeEvaluator(context).eval_expression(expr)


def validate_gui_identifier(
    text: str,
    *,
    field_name: str,
    max_length: int,
    allow_digit_start: bool = False,
) -> str:
    """Validate a GUI identifier before it reaches project/group/script names."""
    value = (text or "").strip()
    if not value:
        raise ValueError(f"{field_name} is required")
    if len(value) > max_length:
        raise ValueError(
            f"{field_name} must be at most {max_length} characters"
        )
    pattern = _LMGC_NAME_RE if allow_digit_start else _GUI_IDENTIFIER_RE
    if not pattern.fullmatch(value):
        raise ValueError(
            f"{field_name} contains invalid characters; use letters, digits "
            "and underscores"
        )
    if allow_digit_start:
        return value
    if value[0].isdigit():
        raise ValueError(f"{field_name} must start with a letter or underscore")
    return value


def validate_literal_dict(text: str, *, field_name: str) -> dict[str, Any]:
    """Parse a GUI dictionary without executing Python code."""
    source = (text or "").strip() or "{}"
    try:
        value = ast.literal_eval(source)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be a Python literal dictionary"
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be a dictionary")
    return value


def validate_safe_expression(
    text: str,
    *,
    field_name: str,
    context: dict[str, Any] | None = None,
) -> Any:
    """Validate/evaluate an expression with the restricted SafeEvaluator."""
    source = (text or "").strip()
    if not source:
        raise ValueError(f"{field_name} is required")
    try:
        return safe_eval(source, context)
    except Exception as exc:
        raise ValueError(f"{field_name} is invalid: {exc}") from exc


def _eval(node: ast.AST, ctx: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in ctx:
            raise NameError(node.id)
        value = ctx[node.id]
        if node.id in _ALLOWED_FUNCS or node.id in _ALLOWED_CONTEXT_FUNCS:
            return value
        if not _is_safe_eval_value(value):
            raise ValueError("valeur de contexte non autorisée")
        return value
    if isinstance(node, ast.BinOp):
        op = _BIN.get(type(node.op))
        if op is None:
            raise ValueError(f"Opération non autorisée : {type(node.op).__name__}")
        return op(_eval(node.left, ctx), _eval(node.right, ctx))
    if isinstance(node, ast.UnaryOp):
        op = _UNARY.get(type(node.op))
        if op is None:
            raise ValueError(f"Opération non autorisée : {type(node.op).__name__}")
        return op(_eval(node.operand, ctx))
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            val = True
            for v in node.values:
                val = _eval(v, ctx)
                if not val:
                    return val
            return val
        if isinstance(node.op, ast.Or):
            val = False
            for v in node.values:
                val = _eval(v, ctx)
                if val:
                    return val
            return val
        raise ValueError("Opération non autorisée : BoolOp")
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op_node, comp in zip(node.ops, node.comparators):
            op = _CMP.get(type(op_node))
            if op is None:
                raise ValueError(f"Opération non autorisée : {type(op_node).__name__}")
            right = _eval(comp, ctx)
            if not op(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval(node.body, ctx) if _eval(node.test, ctx) else _eval(node.orelse, ctx)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name):
            if node.func.id not in _ALLOWED_FUNCS and node.func.id not in _ALLOWED_CONTEXT_FUNCS:
                raise ValueError(f"fonction non autorisée : {node.func.id}")
            fn = ctx.get(node.func.id)
            if not callable(fn):
                raise ValueError(f"fonction non autorisée : {node.func.id}")
        elif isinstance(node.func, ast.Attribute):
            raise ValueError("appel de méthode/attribut non autorisé")
        else:
            raise ValueError("Opération non autorisée : Call")
        args = [_eval(a, ctx) for a in node.args]
        kwargs = {kw.arg: _eval(kw.value, ctx) for kw in node.keywords if kw.arg}
        value = fn(*args, **kwargs)
        if not _is_safe_eval_value(value):
            raise ValueError("résultat de fonction non autorisé")
        return value
    if isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise ValueError("Opération non autorisée : private attr")
        obj = _eval(node.value, ctx)
        if isinstance(obj, types.ModuleType):
            raise ValueError("accès aux modules non autorisé")
        if node.attr in {"format", "format_map"}:
            raise ValueError("format de chaîne non autorisé")
        return _safe_attribute(obj, node.attr)
    if isinstance(node, ast.Subscript):
        obj = _eval(node.value, ctx)
        if not _is_safe_eval_value(obj):
            raise ValueError("indexation d'un objet non autorisée")
        key = _eval(node.slice, ctx)
        value = obj[key]
        if not _is_safe_eval_value(value):
            raise ValueError("valeur indexée non autorisée")
        return value
    if isinstance(node, ast.List):
        return [_eval(e, ctx) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval(e, ctx) for e in node.elts)
    if isinstance(node, ast.Dict):
        return {
            _eval(k, ctx): _eval(v, ctx)
            for k, v in zip(node.keys, node.values)
            if k is not None
        }
    if isinstance(node, ast.ListComp):
        return _eval_listcomp(node, ctx)
    if isinstance(node, ast.GeneratorExp):
        return list(_eval_listcomp(node, ctx))  # type: ignore[arg-type]
    raise ValueError(f"Opération non autorisée : {type(node).__name__}")


def _eval_listcomp(node: ast.ListComp | ast.GeneratorExp, ctx: dict[str, Any]) -> list:
    if len(node.generators) != 1:
        raise ValueError("une seule clause for autorisée dans les compréhensions")
    gen = node.generators[0]
    iterable = _eval(gen.iter, ctx)
    if not isinstance(gen.target, ast.Name):
        raise ValueError("cible de for simple uniquement")
    name = gen.target.id
    out = []
    local = ctx.copy()
    for item in iterable:
        local[name] = item
        if all(_eval(c, local) for c in gen.ifs):
            out.append(_eval(node.elt, local))
    return out
