from fastapi import FastAPI
from .routes_items import router as items_router

app = FastAPI(title = "Fitch")
app.include_router(items_router)

@app.get("/health")
def health():
    return {"status": "ok"}
