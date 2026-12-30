"""MODULE 7 - The web application: joins the routes together and starts the background worker."""
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ROOT, settings
from .db import init_db
from .importer import MAX_BYTES
from .routes import accounts, campaigns, customers, public

settings.validate()
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app):
    init_db()
    stop = threading.Event()
    if settings.embedded_worker:
        from .worker import run
        threading.Thread(target=run, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Remindwell", lifespan=lifespan, docs_url=None if settings.production else "/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def protect(request, call_next):
    """Refuse oversized requests and add browser safety headers to every answer."""
    length = request.headers.get("content-length")
    if length and (not length.isdigit() or int(length) > MAX_BYTES + 100_000):
        return Response("Request too large", status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    if request.url.path.startswith(("/api/", "/unsubscribe/")):
        response.headers["Cache-Control"] = "no-store"
    if settings.production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


for part in (accounts, customers, campaigns, public):
    app.include_router(part.router)
