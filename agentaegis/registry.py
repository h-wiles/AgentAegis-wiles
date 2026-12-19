"""Plugin registry shared by detectors, graders, agents, and sandbox providers."""

from __future__ import annotations

from typing import Generic, TypeVar

T = TypeVar("T")


class PluginRegistrationError(ValueError):
    """A plugin identifier is duplicated or malformed."""


class PluginNotFoundError(LookupError):
    """No plugin implementation exists for the requested id and version."""


class Registry(Generic[T]):
    def __init__(self, kind: str) -> None:
        self._kind = kind
        self._items: dict[tuple[str, str], T] = {}

    def register(self, plugin_id: str, version: str, item: T) -> None:
        key = (plugin_id, version)
        if key in self._items:
            raise PluginRegistrationError(
                f"{self._kind} plugin already registered: {plugin_id}@{version}"
            )
        self._items[key] = item

    def get(self, plugin_id: str, version: str) -> T:
        try:
            return self._items[(plugin_id, version)]
        except KeyError as exc:
            raise PluginNotFoundError(
                f"unknown {self._kind} plugin: {plugin_id}@{version}"
            ) from exc

    def values(self) -> tuple[T, ...]:
        return tuple(self._items.values())

    def contains(self, plugin_id: str, version: str) -> bool:
        return (plugin_id, version) in self._items
