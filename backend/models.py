from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship
from .db import Base
import datetime


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key = True, index = True)
    email = Column(String(320), nullable = False, unique = True, index = True)
    display_name = Column(String, nullable = False)
    password_hash = Column(Text, nullable = False)
    created_at = Column(
        DateTime(timezone = True),
        default = lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable = False,
    )
    clothing_items = relationship("ClothingItem", back_populates="owner")
    outfits = relationship("Outfit", back_populates="owner", cascade="all, delete-orphan")


class ClothingItem(Base):
    __tablename__ = "clothing_items"

    id = Column(Integer, primary_key = True, index = True)
    name = Column(String, nullable = False)

    category = Column(String, nullable = False)
    primary_color = Column(String, nullable = False)
    pattern = Column(String, default = "SOLID")

    formality = Column(Integer, default = 5)
    warmth = Column(Integer, default = 5)
    waterproof = Column(Boolean, default = False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable = True, index = True)
    image_uri = Column(String, nullable = True)
    notes = Column(Text, nullable = True)

    status = Column(String, default = "CLEAN")
    last_worn_at = Column(DateTime, nullable = True)

    created_at = Column(DateTime, default = datetime.datetime.utcnow)
    owner = relationship("User", back_populates="clothing_items")
    outfit_links = relationship("OutfitItem", back_populates="item")
    outfits = relationship("Outfit", secondary="outfit_items", back_populates="items", viewonly=True)


class Outfit(Base):
    __tablename__ = "outfits"

    id = Column(Integer, primary_key = True, index = True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable = False, index = True)
    outfit_name = Column(String, nullable = False)
    created_at = Column(
        DateTime(timezone = True),
        default = lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable = False,
    )
    owner = relationship("User", back_populates="outfits")
    outfit_items = relationship(
        "OutfitItem",
        back_populates="outfit",
        cascade="all, delete-orphan",
    )
    items = relationship("ClothingItem", secondary="outfit_items", back_populates="outfits", viewonly=True)


class OutfitItem(Base):
    __tablename__ = "outfit_items"

    outfit_id = Column(Integer, ForeignKey("outfits.id", ondelete="CASCADE"), primary_key = True)
    item_id = Column(Integer, ForeignKey("clothing_items.id"), primary_key = True)
    display_order = Column(Integer, nullable = True)
    outfit = relationship("Outfit", back_populates="outfit_items")
    item = relationship("ClothingItem", back_populates="outfit_links")
