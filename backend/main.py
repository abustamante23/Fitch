from fastapi import FastAPI
from .db import Base, engine
from .routes_items import router as items_router
from .outfit_engine import generate_outfits
from .models import ClothingItem
from .db import SessionLocal

# Create tables on startup
Base.metadata.create_all(bind = engine)
app = FastAPI(title = "Fitch")
app.include_router(items_router)

@app.get("/health")
def health():
    return {"status": "ok"}
