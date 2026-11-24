from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ClothingItemCreate(BaseModel):
    name: str
    category: str
    primary_color: str
    pattern: str = "SOLID"
    formality: int = 5
    warmth: int = 5
    waterproof: bool = False
    # image_uri is not accepted here: images are uploaded with POST /items/{id}/image and the
    # server computes image_uri. A client-supplied value is ignored like any unknown field.
    notes: Optional[str] = None
    user_id: Optional[int] = None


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
    status: str
    last_worn_at: Optional[datetime] = None
    created_at: datetime
    image_uri: Optional[str] = None
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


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


class GeneratedOutfitItem(BaseModel):
    top: str
    bottom: str
    shoes: str
    top_id: int
    bottom_id: int
    shoes_id: int
    item_ids: List[int]
    score: Optional[float] = None
