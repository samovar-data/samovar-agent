"""The platform's published JSON Schema of the dashboard specification (`DashboardSpec`), read as one JSON object."""

from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]  # jsonschema ships no type information
from jsonschema.exceptions import SchemaError  # type: ignore[import-untyped]  # jsonschema ships no type information
from pydantic import RootModel, field_validator


class DashboardSchema(RootModel[dict[str, Any]]):
    @field_validator("root")
    @classmethod
    def is_a_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        """A document that is not a valid schema is refused when it is read, so that it is not kept for the process."""
        try:
            Draft202012Validator.check_schema(value)
        except SchemaError as error:
            raise ValueError(error.message) from error  # pydantic reports a ValueError of a validator
        return value
