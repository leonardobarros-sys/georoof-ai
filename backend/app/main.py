from pathlib import Path
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.models import models  # noqa: F401 - registra os modelos no metadata
from app.api.routes import router

app = FastAPI(
    title="GeoRoof AI API",
    description="API de ingestão e gestão de imagens geoespaciais do GeoRoof AI.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def run_migrations() -> None:
    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    if alembic_ini.exists():
        alembic_cfg = Config(str(alembic_ini))
        alembic_cfg.set_main_option("script_location", str(alembic_ini.parent / "alembic"))
        command.upgrade(alembic_cfg, "head")


@app.on_event("startup")
def startup():
    run_migrations()


app.include_router(router)


@app.get("/")
def root():
    return {"name": "GeoRoof AI", "version": "0.2.0", "docs": "/docs"}
