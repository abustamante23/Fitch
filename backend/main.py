from fastapi import FastAPI
from .routes_auth import router as auth_router
from .routes_items import router as items_router
from .routes_outfits import router as outfits_router

app = FastAPI(title="Digital Wardrobe")

app.include_router(auth_router)
app.include_router(items_router)
app.include_router(outfits_router)


@app.get("/health")
def health():
    return {"status": "ok"}
