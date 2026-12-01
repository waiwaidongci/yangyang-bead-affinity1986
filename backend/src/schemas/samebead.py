from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LateRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True,
                              allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    same_as: str | None = Field(None, min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    note: str = Field("", max_length=300)
    chroma: float = Field(ge=0, le=100)
    red_green_ratio: float = Field(ge=0.1, le=4)
    blue_green_ratio: float = Field(ge=0.1, le=4)

    def observation(self) -> dict[str, Any]:
        return {"id": self.id, "chroma": self.chroma,
                "red_green_ratio": self.red_green_ratio,
                "blue_green_ratio": self.blue_green_ratio}


class LateBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    rows: list[LateRecordInput] = Field(min_length=1, max_length=500)


class LateRecordItem(BaseModel):
    id: int
    dataset_id: UUID
    record_id: str
    same_as: str | None
    source_id: str
    chroma: float
    red_green_ratio: float
    blue_green_ratio: float
    note: str
    created_at: datetime


class LateBookingItem(BaseModel):
    dataset_id: UUID
    booked: list[LateRecordItem]
    created: int
    suspended_runs: list["SuspendedRunItem"] = []


class SuspendedRunItem(BaseModel):
    run_id: UUID
    exemplar_ids: list[str]


class BlindRecheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_ids: list[str] = Field(min_length=1, max_length=1000)
    # Ledger cursor the caller computed against.  A concurrent booking advances
    # it, so a check based on older same-bead relationships is refused.
    link_sequence: int = Field(ge=0)


class BlindCardCheck(BaseModel):
    status: str
    resumed: bool
    tolerance_line: float
    expected_samples: int
    independent_samples: int
    max_swatch_distance: float | None
    accepted_readings: list[dict[str, Any]]
    fit_source_bead_ids: list[str]
    over_line_bead_ids: list[str]


class BlindRecheckItem(BaseModel):
    run_id: UUID
    resumed: bool
    link_sequence: int
    cards: dict[str, BlindCardCheck]
    failed_exemplar_ids: list[str]


class BlindHoldItem(BaseModel):
    id: UUID
    dataset_id: UUID
    run_id: UUID
    exemplar_id: str
    status: str
    reason: str
    trigger_record_id: str
    tolerance_line: float
    original_sha256: str
    expected_samples: int
    independent_samples: int | None
    max_swatch_distance: float | None
    suspended_at: datetime
    resumed_at: datetime | None


LateBookingItem.model_rebuild()
