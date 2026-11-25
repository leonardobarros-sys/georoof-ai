from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.session import Base, engine
from app.models import models  # registra os modelos no metadata
from app.api.routes import router

app = FastAPI(
    title="GeoRoof AI API",
    description="API de ingestão e gestão de imagens geoespaciais do GeoRoof AI.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)

app.include_router(router)

@app.get("/")
def root():
    return {"name": "GeoRoof AI", "version": "0.1.0", "docs": "/docs"}
