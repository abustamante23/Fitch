from sqlalchemy import Column, Integer, String, Boolean, DateTime
from .db import Base
import datetime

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

    status = Column(String, default = "CLEAN")
    last_worn_at = Column(DateTime, nullable = True)

    created_at = Column(DateTime, default = datetime.datetime.utcnow)

    @property
    def color_hex(self):
        return self.primary_color