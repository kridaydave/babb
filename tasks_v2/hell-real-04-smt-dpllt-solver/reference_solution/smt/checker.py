from __future__ import annotations

from typing import Any, Dict, List, Tuple


def eval_term(term: dict, model: dict, func_maps: Dict[str, Dict[Tuple[int, ...], int]]) -> int:
    op = term["op"]
    if op == "const":
        return int(term["value"])
    if op == "var":
        name = term["name"]
        if name not in model.get("vars", {}):
            raise ValueError(f"Missing integer variable in model: {name}")
        v = model["vars"][name]
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"Variable {name} must be an int, got {type(v)}")
        return v
    if op == "app":
        fn = term["fn"]
        args = tuple(eval_term(a, model, func_maps) for a in term["args"])
        fmap = func_maps.get(fn)
        if fmap is None or args not in fmap:
            raise ValueError(f"Missing function entry {fn}{args} in model")
        return fmap[args]
    raise ValueError(f"Unknown term op: {op}")


def eval_formula(formula: dict, model: dict, func_maps: Dict[str, Dict[Tuple[int, ...], int]]) -> bool:
    op = formula["op"]
    if op == "true":
        return True
    if op == "false":
        return False
    if op == "bool":
        name = formula["name"]
        if name not in model.get("bools", {}):
            raise ValueError(f"Missing bool variable in model: {name}")
        v = model["bools"][name]
        if not isinstance(v, bool):
            raise ValueError(f"Bool variable {name} must be bool, got {type(v)}")
        return v
    if op == "not":
        return not eval_formula(formula["arg"], model, func_maps)
    if op == "and":
        return all(eval_formula(a, model, func_maps) for a in formula["args"])
    if op == "or":
        return any(eval_formula(a, model, func_maps) for a in formula["args"])
    if op == "implies":
        return (not eval_formula(formula["lhs"], model, func_maps)) or eval_formula(formula["rhs"], model, func_maps)
    if op == "iff":
        return eval_formula(formula["lhs"], model, func_maps) == eval_formula(formula["rhs"], model, func_maps)
    if op == "eq":
        return eval_term(formula["lhs"], model, func_maps) == eval_term(formula["rhs"], model, func_maps)
    if op == "neq":
        return eval_term(formula["lhs"], model, func_maps) != eval_term(formula["rhs"], model, func_maps)
    if op == "le":
        return eval_term(formula["lhs"], model, func_maps) - eval_term(formula["rhs"], model, func_maps) <= int(formula["offset"])
    if op == "lt":
        return eval_term(formula["lhs"], model, func_maps) - eval_term(formula["rhs"], model, func_maps) < int(formula["offset"])
    raise ValueError(f"Unknown formula op: {op}")


def verify_model(assertions: List[dict], model: dict) -> Tuple[bool, str]:
    if not isinstance(model, dict):
        return False, "model must be a dict"
    func_maps: Dict[str, Dict[Tuple[int, ...], int]] = {}
    for fn, entries in model.get("funcs", {}).items():
        fmap: Dict[Tuple[int, ...], int] = {}
        for item in entries:
            args_list, res = item
            if isinstance(res, bool) or not isinstance(res, int):
                return False, f"Function {fn} result must be int"
            key = tuple(int(x) for x in args_list)
            if key in fmap and fmap[key] != res:
                return False, f"Inconsistent function table for {fn}{key}: {fmap[key]} vs {res}"
            fmap[key] = res
        func_maps[fn] = fmap
    try:
        for idx, a in enumerate(assertions):
            if not eval_formula(a, model, func_maps):
                return False, f"Assertion {idx} evaluated to False"
    except Exception as e:
        return False, str(e)
    return True, "ok"
