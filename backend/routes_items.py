import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import images
from .auth import get_current_user
from .db import SessionLocal
from .models import ClothingItem, Outfit, OutfitItem, User
from .outfit_engine import generate_outfits
from .schemas import ClothingItemCreate, ClothingItemRead, GeneratedOutfit, ImageUploadResponse, ItemStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/items", tags=["items"])

# How many times an image-key swap is retried if another request changed the key between
# reading and writing it. Only reachable on databases without row locks (SQLite).
IMAGE_SWAP_ATTEMPTS = 5


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _owned_item_or_404(db: Session, item_id: int, user: User) -> ClothingItem:
    item = db.query(ClothingItem).filter(ClothingItem.id == item_id, ClothingItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def _lock_outfits_containing(db: Session, item_id: int) -> List[int]:
    """Lock the saved outfits that contain the item, in ascending id order, and return their ids.

    Called after the item row is locked and before its outfit links are removed. Concurrent
    deletions of items from the same outfit then run one after the other, so the emptiness check
    in ``_delete_empty_outfits`` always sees the other deletion's committed result. The fixed
    order prevents deadlocks between requests that touch several outfits. (SQLite ignores FOR
    UPDATE but only allows one writer at a time.)
    """
    linked = select(OutfitItem.outfit_id).where(OutfitItem.item_id == item_id)
    return list(db.scalars(select(Outfit.id).where(Outfit.id.in_(linked)).order_by(Outfit.id).with_for_update()))


def _delete_empty_outfits(db: Session, outfit_ids: List[int], user_id: int) -> None:
    """Delete those of the given outfits that no longer contain any item.

    Only the user's own outfits are considered, so another user's data is never removed.
    """
    if not outfit_ids:
        return
    has_items = select(OutfitItem.id).where(OutfitItem.outfit_id == Outfit.id).exists()
    db.execute(
        delete(Outfit)
        .where(Outfit.id.in_(outfit_ids), Outfit.user_id == user_id, ~has_items)
        .execution_options(synchronize_session=False)
    )


class _ItemMissing(Exception):
    pass


def _swap_image_key(db: Session, item_id: int, user_id: int, new_key: Optional[str]) -> Optional[str]:
    """Atomically replace an item's image key and commit. Returns the previous key.

    Each attempt is one short transaction: lock the row (PostgreSQL ``SELECT ... FOR UPDATE``),
    read the current key, then update it only if it is still that key (compare-and-swap, which
    also keeps this correct on SQLite, where FOR UPDATE is ignored). The returned key is exactly
    the one this commit stopped referencing, so the caller may delete that file and no other.
    Raises ``_ItemMissing`` if the item does not exist or is not the user's.
    """
    owned = (ClothingItem.id == item_id, ClothingItem.user_id == user_id)
    for _ in range(IMAGE_SWAP_ATTEMPTS):
        try:
            row = db.execute(select(ClothingItem.image_key).where(*owned).with_for_update()).first()
            if row is None:
                db.rollback()
                raise _ItemMissing()
            old_key = row.image_key
            result = db.execute(
                update(ClothingItem)
                .where(*owned, ClothingItem.image_key.is_not_distinct_from(old_key))
                .values(image_key=new_key)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 1:
                db.commit()
                return old_key
            db.rollback()
        except _ItemMissing:
            raise
        except Exception:
            db.rollback()
            raise
    raise HTTPException(status_code=409, detail="The image was changed by another request. Please retry.")


@router.post("", response_model=ClothingItemRead, status_code=status.HTTP_201_CREATED)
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
    item = _owned_item_or_404(db, item_id, current_user)

    for key, value in payload.model_dump(exclude={"user_id"}, exclude_none=True).items():
        setattr(item, key, value)

    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model=List[ClothingItemRead])
def list_items(
    item_status: Optional[ItemStatus] = Query(None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(ClothingItem).filter(ClothingItem.user_id == current_user.id)
    if item_status:
        # Stored values are compared ignoring case and surrounding spaces, as in GET /items/outfits,
        # so rows saved before validation (e.g. "clean") are filtered consistently.
        query = query.filter(func.upper(func.trim(ClothingItem.status)) == item_status)
    return query.all()


# ":int" makes the route match digits only, so it never captures paths such as /items/outfits.
@router.get("/{item_id:int}", response_model=ClothingItemRead)
def get_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _owned_item_or_404(db, item_id, current_user)


@router.post("/{item_id}/clean", response_model=ClothingItemRead)
def mark_clean(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _owned_item_or_404(db, item_id, current_user)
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
    item = _owned_item_or_404(db, item_id, current_user)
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


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = (
        db.query(ClothingItem)
        .filter(ClothingItem.id == item_id, ClothingItem.user_id == current_user.id)
        .with_for_update()
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    image_key = item.image_key
    # One transaction: lock the affected outfits, remove the item and its outfit links (ORM
    # cascade), then remove the outfits that became empty. A failure rolls all of it back.
    outfit_ids = _lock_outfits_containing(db, item.id)
    db.delete(item)
    db.flush()
    _delete_empty_outfits(db, outfit_ids, current_user.id)
    db.commit()
    # Only after the row is gone: a failed commit must not leave the item pointing at no file.
    images.delete_image(image_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{item_id}/image", response_model=ImageUploadResponse)
def upload_item_image(
    item_id: int,
    file: UploadFile = File(..., description="JPEG, PNG or WebP image"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Cheap ownership check first, so other users' items cost no image processing. End the read
    # transaction immediately: nothing below holds a transaction open while it works.
    _owned_item_or_404(db, item_id, current_user)
    db.rollback()

    # Slow work happens with no transaction and no row lock: read, decode, re-encode, write.
    data = images.read_upload(file)
    encoded, extension = images.normalize_image(data)
    new_key = images.save_image(encoded, extension)

    try:
        old_key = _swap_image_key(db, item_id, current_user.id, new_key)
    except _ItemMissing:
        images.delete_image(new_key)  # The item was deleted while the upload was processed.
        raise HTTPException(status_code=404, detail="Item not found") from None
    except BaseException:
        images.delete_image(new_key)  # Never referenced, so it is safe to remove.
        raise

    # The commit succeeded, so nothing references the previous file any more.
    if old_key and old_key != new_key:
        images.delete_image(old_key)

    return ImageUploadResponse(item_id=item_id, image_uri=images.image_uri_for(item_id, new_key))


@router.get(
    "/{item_id}/image",
    response_class=Response,
    responses={
        200: {"content": {"image/jpeg": {}, "image/png": {}, "image/webp": {}}, "description": "The image bytes."},
        304: {"description": "Not modified (matching If-None-Match)."},
        404: {"description": "Item, image or stored file not found."},
    },
)
def get_item_image(
    item_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _owned_item_or_404(db, item_id, current_user)
    key = item.image_key
    db.rollback()
    if not key:
        raise HTTPException(status_code=404, detail="Image not found")

    try:
        path = images.path_for(key)
    except ValueError:
        logger.error("Item %s has an invalid image storage key", item_id)
        raise HTTPException(status_code=404, detail="Image not found") from None

    # A key's file never changes (replacements get a new key), so the key is a strong ETag.
    etag = f'"{key.split(".", 1)[0]}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff",
    }
    if etag in [tag.strip() for tag in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)

    try:
        # Read fully (stored images are at most 2048 px), so a concurrent replacement that
        # deletes the file mid-response cannot produce a truncated image.
        content = path.read_bytes()
    except FileNotFoundError:
        logger.warning("Image file for item %s is missing; run the image cleanup command", item_id)
        raise HTTPException(status_code=404, detail="Image not found") from None

    return Response(content=content, media_type=images.content_type_for(key), headers=headers)


@router.delete("/{item_id}/image", status_code=status.HTTP_204_NO_CONTENT)
def delete_item_image(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        old_key = _swap_image_key(db, item_id, current_user.id, None)
    except _ItemMissing:
        raise HTTPException(status_code=404, detail="Item not found") from None
    if not old_key:
        raise HTTPException(status_code=404, detail="Image not found")

    images.delete_image(old_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/outfits", response_model=List[GeneratedOutfit])
def get_outfits(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # One query for the user's clean items; scoring and the response need no further queries.
    items = db.query(ClothingItem).filter(
        ClothingItem.user_id == current_user.id,
        func.upper(func.trim(ClothingItem.status)) == "CLEAN",
    ).all()
    return generate_outfits(items)
