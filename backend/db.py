import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE_PATH = REPO_ROOT / ".env"
DEFAULT_DATABASE_URL = "sqlite:///./Fitch.db"

dotenv_config = dotenv_values(ENV_FILE_PATH)
if "DATABASE_URL" in os.environ:
    DATABASE_URL = os.environ["DATABASE_URL"]
    DATABASE_URL_SOURCE = "os_environment"
elif dotenv_config.get("DATABASE_URL"):
    DATABASE_URL = str(dotenv_config["DATABASE_URL"])
    DATABASE_URL_SOURCE = ".env"
else:
    DATABASE_URL = DEFAULT_DATABASE_URL
    DATABASE_URL_SOURCE = "default"

engine_kwargs = {}
if DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_kwargs)


def get_database_diagnostics() -> dict:
    url = make_url(DATABASE_URL)
    return {
        "dialect": url.get_backend_name(),
        "driver": url.get_driver_name(),
        "host": url.host,
        "port": url.port,
        "database": url.database,
        "source": DATABASE_URL_SOURCE,
    }

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()