from uuid import UUID

from fastapi import APIRouter, Depends

from src.cache import write_allowed
from src.domain.contract import RESOURCE
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.samebead import (BlindHoldItem, BlindRecheckInput, BlindRecheckItem,
                                  LateBatchInput, LateBookingItem)
from src.services import blind


router = APIRouter(tags=["Late re-tests and blind validation"])


@router.post(f"/{RESOURCE}/{{dataset_id}}/late-records", response_model=LateBookingItem,
             status_code=201)
def book_late(dataset_id: UUID, data: LateBatchInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"late:{user['id']}", 20):
        raise Problem(429, "late_limited", "Late-record quota reached.")
    return blind.book(dataset_id, data, user["id"])


@router.get(f"/{RESOURCE}/{{dataset_id}}/blind-holds", response_model=list[BlindHoldItem])
def list_holds(dataset_id: UUID, _user=Depends(current_user)):
    return blind.listing(dataset_id)


@router.post("/runs/{run_id}/blind-recheck", response_model=BlindRecheckItem)
def recheck(run_id: UUID, data: BlindRecheckInput, user=Depends(require(Role.REVIEWER))):
    return blind.recheck(run_id, data, user["id"])


@router.get("/runs/{run_id}/blind-holds", response_model=list[BlindHoldItem])
def run_holds(run_id: UUID, _user=Depends(current_user)):
    return blind.run_holds(run_id)
