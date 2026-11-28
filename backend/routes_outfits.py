from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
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

    # Lock the caller's requested items (FOR KEY SHARE, ascending id) until commit or rollback.
    # A concurrent DELETE /items/{id} holds FOR UPDATE on its item, so this waits for it and then
    # no longer finds the deleted item: 404 instead of a foreign-key error (500) at insert time.
    # KEY SHARE doesn't block other outfit creations, item updates or reads. SQLite has no row
    # locks (the clause is omitted there) but allows only one writer at a time.
    locked_ids = db.scalars(
        select(ClothingItem.id)
        .where(ClothingItem.id.in_(item_ids), ClothingItem.user_id == current_user.id)
        .order_by(ClothingItem.id)
        .with_for_update(read=True, key_share=True)
    ).all()
    if len(locked_ids) != len(item_ids):  # unknown, deleted, or another user's item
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
    # One statement, so the whole list comes from one consistent snapshot even while items are
    # being deleted (the outer join keeps outfits without items).
    rows = db.execute(
        select(Outfit.id, Outfit.outfit_name, Outfit.created_at, OutfitItem.item_id)
        .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
        .where(Outfit.user_id == current_user.id)
        .order_by(Outfit.created_at.desc(), Outfit.id.desc(), OutfitItem.display_order, OutfitItem.id)
    ).all()
    outfits = {}
    for outfit_id, outfit_name, created_at, item_id in rows:
        outfit = outfits.setdefault(
            outfit_id, {"id": outfit_id, "outfit_name": outfit_name, "created_at": created_at, "item_ids": []}
        )
        if item_id is not None:
            outfit["item_ids"].append(item_id)
    return [OutfitRead(**outfit) for outfit in outfits.values()]


@router.get("/{outfit_id}", response_model=OutfitDetailResponse)
def get_outfit_detail(
    outfit_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # One statement for the outfit, its links and its items: item_ids and items come from the
    # same rows of one snapshot, so they always agree, even while items are being deleted.
    rows = db.execute(
        select(Outfit.id, Outfit.outfit_name, Outfit.created_at, ClothingItem)
        .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
        .outerjoin(ClothingItem, ClothingItem.id == OutfitItem.item_id)
        .where(Outfit.id == outfit_id, Outfit.user_id == current_user.id)
        .order_by(OutfitItem.display_order, OutfitItem.id)
    ).all()
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    items = [row.ClothingItem for row in rows if row.ClothingItem is not None]
    return OutfitDetailResponse(
        id=rows[0].id,
        outfit_name=rows[0].outfit_name,
        item_ids=[item.id for item in items],
        created_at=rows[0].created_at,
        items=items,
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
