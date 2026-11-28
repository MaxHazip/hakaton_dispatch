"""Internal demo reference import and search structures; not public API DTOs."""
import math
import struct
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator, model_validator


def normalize_vector(values: list[float], dimensions: int) -> list[float]:
    if len(values) != dimensions or not 1 <= dimensions <= 16000:
        raise ValueError("Vector dimensions do not match")
    try:
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            raise ValueError("Vector entries must be finite numbers")
        # pgvector stores single precision. Normalize before comparing immutable vectors.
        result = [struct.unpack("f", struct.pack("f", value))[0] for value in values]
    except (OverflowError, struct.error) as exc:
        raise ValueError("Vector entry exceeds float32 range") from exc
    if not all(math.isfinite(value) for value in result) or not any(result):
        raise ValueError("Cosine distance requires a finite nonzero vector")
    return result


class InternalDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


ModelName = Annotated[str, Field(min_length=1, max_length=200)]
Version = Annotated[str, Field(min_length=1, max_length=200)]
Vector = Annotated[list[StrictFloat | StrictInt], Field(min_length=1, max_length=16000)]


class ReferenceChunk(InternalDTO):
    position: Annotated[int, Field(ge=0, le=9999)]
    content: Annotated[str, Field(min_length=1, max_length=20000)]
    section: Annotated[str, Field(max_length=500)] | None = None
    embedding: Vector


class ReferenceImport(InternalDTO):
    synthetic: Literal[True]
    source_url: Annotated[str, Field(pattern=r"^demo://[a-zA-Z0-9][a-zA-Z0-9_./-]{0,199}$")]
    title: Annotated[str, Field(min_length=1, max_length=500)]
    version: Version
    model_name: ModelName
    dimensions: Annotated[int, Field(ge=1, le=16000)]
    chunks: Annotated[list[ReferenceChunk], Field(min_length=1, max_length=1000)]

    @model_validator(mode="after")
    def validate_chunks(self):
        if len({chunk.position for chunk in self.chunks}) != len(self.chunks):
            raise ValueError("Duplicate chunk positions")
        if not self.title.strip() or not self.version.strip() or not self.model_name.strip():
            raise ValueError("Blank reference metadata")
        for chunk in self.chunks:
            if not chunk.content.strip():
                raise ValueError("Empty reference content")
            chunk.embedding = normalize_vector(chunk.embedding, self.dimensions)
        return self


class ReferenceQuery(InternalDTO):
    model_name: ModelName
    dimensions: Annotated[int, Field(ge=1, le=16000)]
    version: Version
    source_url: Annotated[str, Field(pattern=r"^demo://[a-zA-Z0-9][a-zA-Z0-9_./-]{0,199}$")] | None = None
    embedding: Vector
    limit: Annotated[int, Field(ge=1, le=20)] = 5

    @model_validator(mode="after")
    def validate_embedding(self):
        if not self.version.strip() or not self.model_name.strip():
            raise ValueError("Blank reference metadata")
        self.embedding = normalize_vector(self.embedding, self.dimensions)
        return self


class ReferenceHit(InternalDTO):
    document_id: UUID
    chunk_id: UUID
    source_url: str
    version: str
    title: str
    position: int
    section: str | None
    content: str
    distance: float
