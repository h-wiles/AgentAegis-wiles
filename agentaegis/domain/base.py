"""Shared primitives for immutable domain models."""

from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict


class FrozenModel(BaseModel):
    """Base class for validated, immutable domain values."""

    model_config = ConfigDict(frozen=True, extra="forbid")


def new_id(prefix: str) -> str:
    """Return a collision-resistant identifier with a readable prefix."""
    return f"{prefix}_{uuid4().hex}"


def utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(UTC)
