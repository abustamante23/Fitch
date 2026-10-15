from pydantic import BaseModel, Field
from typing import List, Optional
import datetime


class UserRegistrationRequest(BaseModel):
    email: str
    display_name: str
    password: str


class UserPublic(BaseModel):
    id: int
    email: str
    display_name: str
    created_at: datetime.datetime

    class Config:
        from_attributes = True


class ClothingItemCreate(BaseModel):
    name: str
    category: str
    primary_color: str
    pattern: str = "SOLID"
    formality: int = 5
    warmth: int = 5
    waterproof: bool = False
    user_id: Optional[int] = None
    image_uri: Optional[str] = None
    notes: Optional[str] = None

class ClothingItemRead(BaseModel):
    id: int
    name: str
    category: str
    primary_color: str
    pattern: str
    formality: int
    warmth: int
    waterproof: bool
    user_id: Optional[int] = None
    image_uri: Optional[str] = None
    notes: Optional[str] = None
    status: str
    last_worn_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime

    class Config:
        from_attributes = True


class OutfitItemRead(BaseModel):
    outfit_id: int
    item_id: int
    display_order: Optional[int] = None

    class Config:
        from_attributes = True


class OutfitRead(BaseModel):
    id: int
    user_id: int
    outfit_name: str
    created_at: datetime.datetime
    items: List[ClothingItemRead] = Field(default_factory=list)

    class Config:
        from_attributes = True
