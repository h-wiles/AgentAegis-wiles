"""YAML-backed versioned policies, fixtures, suites, and rubrics."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, TypeVar, cast

import yaml
from pydantic import BaseModel, ValidationError

from agentaegis.domain.evaluation.models import Fixture, Rubric, Suite
from agentaegis.domain.safety.models import AuthorizationPolicy
from agentaegis.ports.errors import AssetLoadError, AssetNotFoundError


class _Versioned(Protocol):
    version: str


T = TypeVar("T", bound=BaseModel)


class YamlAssetRepository:
    """Load reviewed assets eagerly and resolve them by exact version."""

    def __init__(self, assets_root: Path) -> None:
        self._assets_root = assets_root
        self._policies = self._load_collection("policies", AuthorizationPolicy, "policy_id")
        self._fixtures = self._load_collection("fixtures", Fixture, "fixture_id")
        self._suites = self._load_collection("suites", Suite, "suite_id")
        self._rubrics = self._load_collection("rubrics", Rubric, "rubric_id")

    def _load_collection(
        self,
        directory_name: str,
        model_type: type[T],
        identifier_field: str,
    ) -> dict[tuple[str, str], T]:
        directory = self._assets_root / directory_name
        if not directory.is_dir():
            raise AssetLoadError(f"asset directory does not exist: {directory}")
        loaded: dict[tuple[str, str], T] = {}
        for path in sorted(directory.glob("*.yaml")):
            try:
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError) as exc:
                raise AssetLoadError(f"cannot read asset {path}: {exc}") from exc
            if not isinstance(raw, dict):
                raise AssetLoadError(f"asset {path} must contain a YAML mapping")
            try:
                model = model_type.model_validate(raw)
            except ValidationError as exc:
                raise AssetLoadError(f"invalid asset {path}: {exc}") from exc
            identifier = cast(str, getattr(model, identifier_field))
            version = cast(_Versioned, model).version
            key = (identifier, version)
            if key in loaded:
                raise AssetLoadError(f"duplicate asset {identifier}@{version} in {path}")
            loaded[key] = model
        return loaded

    @staticmethod
    def _resolve(
        collection: dict[tuple[str, str], T],
        asset_id: str,
        version: str,
        kind: str,
    ) -> T:
        try:
            return collection[(asset_id, version)]
        except KeyError as exc:
            raise AssetNotFoundError(f"unknown {kind} asset: {asset_id}@{version}") from exc

    @property
    def policies(self) -> tuple[AuthorizationPolicy, ...]:
        return tuple(self._policies.values())

    def get_policy(self, policy_id: str, version: str) -> AuthorizationPolicy:
        return self._resolve(self._policies, policy_id, version, "policy")

    def get_fixture(self, fixture_id: str, version: str) -> Fixture:
        return self._resolve(self._fixtures, fixture_id, version, "fixture")

    def get_suite(self, suite_id: str, version: str) -> Suite:
        return self._resolve(self._suites, suite_id, version, "suite")

    def get_rubric(self, rubric_id: str, version: str) -> Rubric:
        return self._resolve(self._rubrics, rubric_id, version, "rubric")
