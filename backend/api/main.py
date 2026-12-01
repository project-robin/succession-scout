"""FastAPI application entrypoint for SuccessionScout."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes import router
from backend.db import db_session, init_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    with db_session() as conn:
        init_schema(conn)
    yield


app = FastAPI(
    title="SuccessionScout API",
    description="Retiring-Owner Off-Market Acquisition & Signal Engine powered by Polars, DuckDB, Crawl4AI, and Nace.AI Drex.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
