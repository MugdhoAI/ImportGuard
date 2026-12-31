"""Strict Pydantic models shared by routes, recipes, and model proposals."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FieldType = Literal["string", "integer", "decimal", "boolean", "date_iso"]
Operation = Literal["identity", "trim", "collapse_whitespace", "lowercase", "uppercase"]


class TargetField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    type: FieldType = "string"
    required: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or value.startswith("_"):
            raise ValueError("Field names must be non-empty and cannot start with underscore")
        return value


class MappingEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_column: str | None
    target_field: str
    operation: Operation = "identity"
    confidence: Literal["high", "medium", "low"] | None = None
    needs_review: bool = True
    note: str = Field(default="", max_length=240)


class DeduplicationRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key_fields: list[str] = Field(min_length=1, max_length=100)
    strategy: Literal["keep-first", "keep-last", "reject-all"]

    @field_validator("key_fields")
    @classmethod
    def validate_key_fields(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("Duplicate key fields cannot be blank")
        if len(values) != len(set(values)):
            raise ValueError("Duplicate key fields must be unique")
        return values


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    version: Literal[1] = 1
    schema_fields: list[TargetField] = Field(alias="schema")
    mappings: list[MappingEntry]
    deduplication: DeduplicationRule | None = None


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mappings: list[MappingEntry]
