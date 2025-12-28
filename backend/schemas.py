from pydantic import BaseModel
from typing import Optional
import datetime

class ClothingItemCreate(BaseModel):
    name: str
    category: str
    primary_color: str
    pattern: str = "SOLID"
    formality: int = 5
    warmth: int = 5
    waterproof: bool = False

class ClothingItemRead(BaseModel):
    id: int
    name: str
    category: str
    primary_color: str
    pattern: str
    formality: int
    warmth: int
    waterproof: bool
    status: str
    last_worn_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime

    class Config:
        from_attributes = True
