"""Integration registry for NOVA OS.

Provides discovery, metadata, and factory methods for integration types.
Ensures that only known, validated integration schemas can be persisted.
"""

from __future__ import annotations

from typing import Any, TypeVar

from nova_integration.schemas import (
    ApiIntegration,
    CalendarIntegration,
    CloudStorageIntegration,
    CustomIntegration,
    DatabaseIntegration,
    EmailIntegration,
    IntegrationConfig,
    IntegrationType,
    MessagingIntegration,
    VersionControlIntegration,
)

T = TypeVar("T", bound=IntegrationConfig)

# ---------------------------------------------------------------------------
# Registry mapping
# ---------------------------------------------------------------------------

_TYPE_MAP: dict[IntegrationType, type[IntegrationConfig]] = {
    IntegrationType.EMAIL: EmailIntegration,
    IntegrationType.CALENDAR: CalendarIntegration,
    IntegrationType.CLOUD_STORAGE: CloudStorageIntegration,
    IntegrationType.MESSAGING: MessagingIntegration,
    IntegrationType.VERSION_CONTROL: VersionControlIntegration,
    IntegrationType.DATABASE: DatabaseIntegration,
    IntegrationType.API: ApiIntegration,
    IntegrationType.CUSTOM: CustomIntegration,
}


class IntegrationRegistry:
    """Central registry for supported integration types and their schemas."""

    @classmethod
    def get_schema(cls, integration_type: IntegrationType) -> type[IntegrationConfig]:
        """Return the Pydantic model class for *integration_type*.

        Args:
            integration_type: Category enum.

        Returns:
            Pydantic model class.

        Raises:
            KeyError: If the type is not registered.
        """
        try:
            return _TYPE_MAP[integration_type]
        except KeyError as exc:
            raise KeyError(f"Unknown integration type: {integration_type}") from exc

    @classmethod
    def list_types(cls) -> list[IntegrationType]:
        """Return all registered integration types."""
        return list(_TYPE_MAP.keys())

    @classmethod
    def parse(cls, data: dict[str, Any]) -> IntegrationConfig:
        """Parse a raw dictionary into the correct integration model.

        Args:
            data: Dictionary containing at minimum ``integration_type``.

        Returns:
            Validated integration configuration model.

        Raises:
            ValueError: If ``integration_type`` is missing or unknown.
        """
        type_str = data.get("integration_type")
        if not type_str:
            raise ValueError("Missing required field: integration_type")

        try:
            integration_type = IntegrationType(type_str)
        except ValueError as exc:
            raise ValueError(f"Unknown integration_type: {type_str}") from exc

        schema_class = cls.get_schema(integration_type)
        return schema_class.model_validate(data)

    @classmethod
    def is_registered(cls, integration_type: IntegrationType) -> bool:
        """Check if *integration_type* is a known, registered type."""
        return integration_type in _TYPE_MAP
