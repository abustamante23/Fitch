from datetime import datetime
from typing import Annotated, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StrictInt, StringConstraints, field_validator

# Values accepted for new and updated wardrobe items. They are enforced on requests only:
# ClothingItemRead stays unrestricted so rows stored before validation existed remain readable.
ItemCategory = Literal["TOP", "BOTTOM", "SHOES", "OUTERWEAR"]
# The patterns offered by the Android app, plus HERRINGBONE, which the scoring engine also knows.
ItemPattern = Literal["SOLID", "STRIPES", "PLAID", "GEOMETRIC", "FLORAL", "GRAPHIC", "DOTTED", "SUBTLE", "HERRINGBONE"]
ItemStatus = Literal["CLEAN", "DIRTY"]

# Formality and warmth use a 1-10 scale (the Android sliders and the scoring engine).
ItemScale = Annotated[StrictInt, Field(ge=1, le=10)]


class ClothingItemCreate(BaseModel):
    """Request body for POST /items and PUT /items/{id}.

    Unknown fields (the Android app sends id, status, created_at and imageUri) are ignored.
    """

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    category: ItemCategory
    # Free text, stored as sent apart from surrounding whitespace: the Android app sends color
    # names ("Blue") while scoring expects "#RRGGBB". The format is decided in issue #11.
    primary_color: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    pattern: ItemPattern = "SOLID"
    formality: ItemScale = 5
    warmth: ItemScale = 5
    waterproof: StrictBool = False
    # image_uri is not accepted here: images are uploaded with POST /items/{id}/image and the
    # server computes image_uri. A client-supplied value is ignored like any unknown field.
    notes: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]] = None
    # Accepted for compatibility but always ignored: the owner is the authenticated user.
    user_id: Optional[int] = None

    @field_validator("category", "pattern", mode="before")
    @classmethod
    def _normalize_choice(cls, value):
        # " top " and "Top" mean TOP. Non-strings are left for the type check to reject.
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("notes", mode="after")
    @classmethod
    def _blank_notes_are_none(cls, value):
        return value or None


# Response values used when an older row has NULL in a column the database allows to be NULL.
# They match the column and request defaults, and are applied to responses only: stored rows are
# never changed by reading them. status and created_at have no safe default: they stay null.
LEGACY_RESPONSE_DEFAULTS = {"pattern": "SOLID", "formality": 5, "warmth": 5, "waterproof": False}


class ClothingItemRead(BaseModel):
    id: int
    user_id: Optional[int] = None
    name: str
    category: str
    primary_color: str
    pattern: str
    formality: int
    warmth: int
    waterproof: bool
    # null for older rows with no stored status: the laundry status is unknown (not CLEAN), so
    # such items are not used in outfit generation until marked clean or reset.
    status: Optional[str] = None
    last_worn_at: Optional[datetime] = None
    # null for older rows with no stored creation time; never invented.
    created_at: Optional[datetime] = None
    image_uri: Optional[str] = None
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator(*LEGACY_RESPONSE_DEFAULTS, mode="before")
    @classmethod
    def _default_legacy_nulls(cls, value, info):
        return LEGACY_RESPONSE_DEFAULTS[info.field_name] if value is None else value


class ImageUploadResponse(BaseModel):
    item_id: int
    # Relative URL, e.g. "/items/42/image?v=3f2a9c1b". Resolve it against the API base URL and
    # send the user's bearer token when fetching it.
    image_uri: str


class UserCreate(BaseModel):
    email: EmailStr
    display_name: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=8, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=8, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserPublic(BaseModel):
    id: int
    email: str
    display_name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class OutfitCreate(BaseModel):
    outfit_name: str = Field(..., min_length=1, max_length=255)
    item_ids: List[int] = Field(..., min_length=1)


class OutfitUpdate(BaseModel):
    outfit_name: str = Field(..., min_length=1, max_length=255)


class OutfitRead(BaseModel):
    id: int
    outfit_name: str
    item_ids: List[int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ClothingItemSummary(BaseModel):
    id: int
    name: str
    category: str
    primary_color: str
    image_uri: Optional[str] = None
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class OutfitDetailResponse(BaseModel):
    id: int
    outfit_name: str
    item_ids: List[int]
    created_at: datetime
    items: List[ClothingItemRead]

    model_config = ConfigDict(from_attributes=True)


class GeneratedOutfitPiece(BaseModel):
    """One wardrobe item of a generated outfit."""

    id: int
    name: str
    category: str
    # As stored (e.g. "Blue"); color_hex is its canonical "#RRGGBB", or null if not recognized.
    primary_color: str
    color_hex: Optional[str] = None
    pattern: Optional[str] = None
    # Relative URL of the item's image (fetch it with the user's bearer token), or null.
    image_uri: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class GeneratedOutfit(BaseModel):
    """One recommendation from GET /items/outfits. Items are always TOP, BOTTOM, SHOES."""

    # Raw total from the scoring engine: higher is better. A ranking value, not a percentage.
    score: float
    item_ids: List[int]
    items: List[GeneratedOutfitPiece]
    # Fields returned before the response was expanded, kept for compatibility.
    top: str
    bottom: str
    shoes: str
    top_id: int
    bottom_id: int
    shoes_id: int
