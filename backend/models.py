from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship
from .db import Base
import datetime


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    display_name = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)

    clothing_items = relationship("ClothingItem", back_populates="user")
    outfits = relationship("Outfit", back_populates="user")


class ClothingItem(Base):
    __tablename__ = "clothing_items"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    name = Column(String, nullable=False)

    category = Column(String, nullable=False)
    primary_color = Column(String, nullable=False)
    pattern = Column(String, default="SOLID")
    # Server-generated storage key ("<uuid4 hex>.<ext>") of the item's image file. Never sent to
    # clients; the public reference is the computed ``image_uri`` property below.
    image_key = Column(String(64), nullable=True)
    notes = Column(String, nullable=True)

    formality = Column(Integer, default=5)
    warmth = Column(Integer, default=5)
    waterproof = Column(Boolean, default=False)

    status = Column(String, default="CLEAN")
    last_worn_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="clothing_items")
    outfit_items = relationship("OutfitItem", back_populates="item", cascade="all, delete-orphan")

    @property
    def color_hex(self):
        """Canonical "#RRGGBB" for primary_color (a name or hex), or None if not recognized."""
        from .colors import resolve_color_hex

        return resolve_color_hex(self.primary_color)

    @property
    def image_uri(self):
        """Relative URL of the item's image, or None. Clients resolve it against the API base URL."""
        if not self.image_key or self.id is None:
            return None
        from .images import image_uri_for

        return image_uri_for(self.id, self.image_key)


class Outfit(Base):
    __tablename__ = "outfits"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    outfit_name = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="outfits")
    outfit_items = relationship("OutfitItem", back_populates="outfit", cascade="all, delete-orphan")


class OutfitItem(Base):
    __tablename__ = "outfit_items"
    __table_args__ = (UniqueConstraint("outfit_id", "item_id", name="uq_outfit_item"),)

    id = Column(Integer, primary_key=True, index=True)
    outfit_id = Column(Integer, ForeignKey("outfits.id"), nullable=False, index=True)
    item_id = Column(Integer, ForeignKey("clothing_items.id"), nullable=False, index=True)
    display_order = Column(Integer, nullable=False, default=0)

    outfit = relationship("Outfit", back_populates="outfit_items")
    item = relationship("ClothingItem", back_populates="outfit_items")