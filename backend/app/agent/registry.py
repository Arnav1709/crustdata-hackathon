"""Handler/action/expect registries; feature modules register at import time."""

from collections.abc import Callable
from dataclasses import dataclass

from app.agent.types import Ctx, Reply

HandlerFn = Callable[[Ctx], list[Reply] | None]
ActionFn = Callable[[Ctx, list[str]], list[Reply]]
ExpectFn = Callable[[Ctx, dict], list[Reply] | None]


@dataclass(frozen=True)
class HandlerSpec:
    name: str
    kinds: frozenset[str]
    priority: int
    fn: HandlerFn


_HANDLERS: list[HandlerSpec] = []
_ACTIONS: dict[str, ActionFn] = {}
_EXPECTS: dict[str, ExpectFn] = {}


def handler(*, name: str, kinds: set[str], priority: int) -> Callable[[HandlerFn], HandlerFn]:
    """fn(ctx) -> replies, or None to let the next handler try.

    ctx.db holds the SQLite write lock from its first statement: call ctx.db.commit() before
    any llm.*, crustdata.post or other HTTP call. The same rule applies to actions and expects.
    """

    def register(fn: HandlerFn) -> HandlerFn:
        if any(h.name == name for h in _HANDLERS):
            raise ValueError(f"handler already registered: {name}")
        _HANDLERS.append(HandlerSpec(name, frozenset(kinds), priority, fn))
        _HANDLERS.sort(key=lambda h: h.priority)
        return fn

    return register


def action(prefix: str) -> Callable[[ActionFn], ActionFn]:
    """fn(ctx, args) for callback data "<prefix>:<arg>:<arg>"."""

    def register(fn: ActionFn) -> ActionFn:
        if prefix in _ACTIONS:
            raise ValueError(f"action already registered: {prefix}")
        _ACTIONS[prefix] = fn
        return fn

    return register


def expect(name: str) -> Callable[[ExpectFn], ExpectFn]:
    """fn(ctx, data) for the message after ctx.expect(name); None clears it, falls through."""

    def register(fn: ExpectFn) -> ExpectFn:
        if name in _EXPECTS:
            raise ValueError(f"expect already registered: {name}")
        _EXPECTS[name] = fn
        return fn

    return register


def handlers() -> list[HandlerSpec]:
    return list(_HANDLERS)


def find_action(data: str) -> tuple[ActionFn, list[str]] | None:
    prefix, _, rest = (data or "").partition(":")
    fn = _ACTIONS.get(prefix)
    return (fn, rest.split(":") if rest else []) if fn else None


def find_expect(name: str) -> ExpectFn | None:
    return _EXPECTS.get(name)
