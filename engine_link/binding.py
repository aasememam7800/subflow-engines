"""Calling an engine's surface without knowing which engine it is.

Three engines declare three different ways in, three different capability
signatures and one extra `timeout` on `run`. The app must not branch on the
engine's id, so the layer reads the callable's own signature and passes only
what that callable accepts. Nothing here guesses a parameter name from an
engine's id; the names are the ones the shared contract uses.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

# The state parameter, in the order the contract allows it to be named. One
# engine takes a directory, two take a path; the app passes the same directory
# either way and the engine decides what to do with it.
STATE_PARAMETERS = ("state_dir", "state_path")


def accepted(fn: Callable, names: tuple[str, ...] | list[str]) -> list[str]:
    """Which of `names` this callable accepts as keyword arguments."""

    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return []
    params = signature.parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return list(names)
    return [name for name in names if name in params]


def call_with(fn: Callable, positional: tuple = (), **kwargs) -> Any:
    """Call `fn` with only the keywords it accepts."""

    allowed = accepted(fn, tuple(kwargs))
    return fn(*positional, **{k: v for k, v in kwargs.items() if k in allowed})


def state_parameter(fn: Callable) -> str | None:
    """The parameter this callable wants its state location in, if any."""

    allowed = accepted(fn, STATE_PARAMETERS)
    for name in STATE_PARAMETERS:
        if name in allowed:
            return name
    return None


def resolve(module: Any, path: str) -> Any:
    """Walk a dotted attribute path such as `Engine.load`."""

    node = module
    for part in str(path).split("."):
        node = getattr(node, part)
    return node
