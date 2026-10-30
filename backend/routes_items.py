from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .auth import get_current_user
from .db import SessionLocal
from .models import ClothingItem, User
from .outfit_engine import generate_outfits
from .schemas import ClothingItemCreate, ClothingItemRead

router = APIRouter(prefix="/items", tags=["items"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.post("", response_model=ClothingItemRead)
def create_item(
    payload: ClothingItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item_data = payload.model_dump(exclude={"user_id"}, exclude_none=True)
    item = ClothingItem(user_id=current_user.id, **item_data)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.put("/{item_id}", response_model=ClothingItemRead)
def update_item(
    item_id: int,
    payload: ClothingItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(ClothingItem).filter(ClothingItem.id == item_id, ClothingItem.user_id == current_user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    for key, value in payload.model_dump(exclude={"user_id"}, exclude_none=True).items():
        setattr(item, key, value)

    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model=List[ClothingItemRead])
def list_items(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(ClothingItem).filter(ClothingItem.user_id == current_user.id)
    if status:
        query = query.filter(ClothingItem.status == status)
    return query.all()


@router.post("/{item_id}/clean", response_model=ClothingItemRead)
def mark_clean(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(ClothingItem).filter(ClothingItem.id == item_id, ClothingItem.user_id == current_user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.status = "CLEAN"
    db.commit()
    db.refresh(item)
    return item


@router.post("/{item_id}/dirty", response_model=ClothingItemRead)
def mark_dirty(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(ClothingItem).filter(ClothingItem.id == item_id, ClothingItem.user_id == current_user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.status = "DIRTY"
    db.commit()
    db.refresh(item)
    return item


@router.post("/laundry/reset")
def laundry_reset(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.query(ClothingItem).filter(ClothingItem.user_id == current_user.id).update({ClothingItem.status: "CLEAN"})
    db.commit()
    return {"message": "All items set to CLEAN"}


@router.delete("/{item_id}")
def delete_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(ClothingItem).filter(ClothingItem.id == item_id, ClothingItem.user_id == current_user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    db.delete(item)
    db.commit()
    return {"message": "Item deleted successfully"}


@router.get("/outfits")
def get_outfits(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items = db.query(ClothingItem).filter(
        ClothingItem.user_id == current_user.id,
        ClothingItem.status == "CLEAN",
    ).all()
    return generate_outfits(items)