from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from .auth import get_current_user, get_db
from .models import ClothingItem, Outfit, OutfitItem, User
from .schemas import OutfitCreate, OutfitDetailResponse, OutfitRead, OutfitUpdate

router = APIRouter(prefix="/outfits", tags=["outfits"])


def serialize_outfit(outfit: Outfit, db: Session) -> OutfitRead:
    item_ids = [
        oi.item_id
        for oi in sorted(
            db.query(OutfitItem).filter(OutfitItem.outfit_id == outfit.id).all(),
            key=lambda x: x.display_order,
        )
    ]
    return OutfitRead(
        id=outfit.id,
        outfit_name=outfit.outfit_name,
        item_ids=item_ids,
        created_at=outfit.created_at,
    )


@router.post("", response_model=OutfitRead, status_code=status.HTTP_201_CREATED)
def create_outfit(
    payload: OutfitCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item_ids = payload.item_ids
    if not payload.outfit_name or not payload.outfit_name.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="outfit_name is required")

    if len(item_ids) != len(set(item_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate item IDs are not allowed")

    if not item_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one clothing item is required")

    items = db.query(ClothingItem).filter(ClothingItem.id.in_(item_ids)).all()
    if len(items) != len(item_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more items were not found")

    for item in items:
        if item.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more items were not found")

    outfit = Outfit(user_id=current_user.id, outfit_name=payload.outfit_name.strip())
    db.add(outfit)
    db.flush()

    for display_order, item_id in enumerate(item_ids):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item_id, display_order=display_order))

    # Built before the commit: once committed, a concurrent item deletion may remove the new
    # outfit (if it became empty) before it could be reloaded, which would turn a successful
    # creation into a 500.
    db.flush()
    response = serialize_outfit(outfit, db)
    db.commit()
    return response


@router.get("", response_model=list[OutfitRead])
def list_outfits(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    outfits = db.query(Outfit).filter(Outfit.user_id == current_user.id).order_by(Outfit.created_at.desc()).all()
    return [serialize_outfit(outfit, db) for outfit in outfits]


@router.get("/{outfit_id}", response_model=OutfitDetailResponse)
def get_outfit_detail(
    outfit_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    outfit = db.query(Outfit).filter(Outfit.id == outfit_id, Outfit.user_id == current_user.id).first()
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    outfit_items = (
        db.query(OutfitItem)
        .filter(OutfitItem.outfit_id == outfit.id)
        .order_by(OutfitItem.display_order.asc())
        .all()
    )
    item_ids = [entry.item_id for entry in outfit_items]
    clothing_items = db.query(ClothingItem).filter(ClothingItem.id.in_(item_ids)).all()
    item_map = {clothing_item.id: clothing_item for clothing_item in clothing_items}
    ordered_items = [item_map[item_id] for item_id in item_ids if item_id in item_map]

    return OutfitDetailResponse(
        id=outfit.id,
        outfit_name=outfit.outfit_name,
        item_ids=item_ids,
        created_at=outfit.created_at,
        items=ordered_items,
    )


@router.patch("/{outfit_id}", response_model=OutfitRead)
def update_outfit(
    outfit_id: int,
    payload: OutfitUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Locked like in delete_outfit: a concurrent item deletion that empties and removes this
    # outfit either finishes first (then this returns 404) or waits until the rename commits.
    outfit = (
        db.query(Outfit)
        .filter(Outfit.id == outfit_id, Outfit.user_id == current_user.id)
        .with_for_update()
        .first()
    )
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    outfit.outfit_name = payload.outfit_name.strip()
    if not outfit.outfit_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="outfit_name is required")

    # Built while the lock is held: once committed, a waiting item deletion may remove the
    # outfit immediately, and reloading it after the commit would then fail.
    response = serialize_outfit(outfit, db)
    db.commit()
    return response


@router.delete("/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_outfit(
    outfit_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Locked first, like DELETE /items/{id} does, so the two never deadlock and an outfit that
    # an item deletion just removed is reported as 404.
    outfit = (
        db.query(Outfit)
        .filter(Outfit.id == outfit_id, Outfit.user_id == current_user.id)
        .with_for_update()
        .first()
    )
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    db.query(OutfitItem).filter(OutfitItem.outfit_id == outfit.id).delete()
    db.delete(outfit)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
