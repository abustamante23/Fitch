from sqlalchemy import Column, Integer, String, Boolean, DateTime
from .db import Base
import datetime

class ClothingItme(Base):
    __tablename__ = "clothing_items"

    id = Column(Integer, primary_key = true, index = true)
    name = Column(String, nullable = false)

    category = Column(String, nullable = false)
    primary_color = Column(String, nullable = false)
    pattern = Column(String, default = "SOLID")

    formality = Column(Integer, default = 5)
    warmth = Column(Integer, default = 5)
    waterproof = Column(Boolean, default = false)

    status = Column(String, default = "CLEAN")
    last_worn_at = Column(DateTime, nullable = true)

    created_at = Column(DateTime, default = datetime.datetime.utcnow)
