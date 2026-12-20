"""Shared primitives for immutable domain models."""

from collections.abc import Mapping
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Never, Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict


def _readonly(*args: object, **kwargs: object) -> Never:
    raise TypeError("nested model data is read-only")


class _FrozenDict(dict[str, Any]):
    """Preserve the JSON mapping interface used by Pydantic and the adapters."""

    __setitem__ = __delitem__ = __ior__ = _readonly
    clear = pop = popitem = setdefault = update = _readonly

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        return type(self)(deepcopy(dict(self), memo))


class _FrozenList(list[Any]):
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _readonly
    append = clear = extend = insert = pop = remove = reverse = sort = _readonly

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        return type(self)(deepcopy(list(self), memo))


def _freeze(value: object) -> object:
    if isinstance(value, (_FrozenDict, _FrozenList)):
        return value
    if isinstance(value, dict):
        return _FrozenDict({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return _FrozenList(_freeze(item) for item in value)
    return value


class FrozenModel(BaseModel):
    """Base class for validated, immutable domain values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    def model_post_init(self, context: Any) -> None:
        # Pydantic's frozen setting alone only prevents field reassignment.
        for name, value in self.__dict__.items():
            if isinstance(value, (dict, list)):
                object.__setattr__(self, name, _freeze(value))

    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        if update:
            update = {name: _freeze(value) for name, value in update.items()}
        return super().model_copy(update=update, deep=deep)


def new_id(prefix: str) -> str:
    """Return a collision-resistant identifier with a readable prefix."""
    return f"{prefix}_{uuid4().hex}"


def utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(UTC)
