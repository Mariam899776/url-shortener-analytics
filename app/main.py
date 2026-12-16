"""Trimly: URL shortener with click analytics and abuse protection."""
import hashlib
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import admin, analytics, security
from .db import Click, Link, Report, SessionLocal, init_db, utcnow

STATIC = Path(__file__).resolve().parent.parent / "static"
# Letters and digits that cannot be mistaken for each other, so a link is easy to read
# out loud: no l or 1, no O or 0.
ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 6
# Three different people reporting a link is enough to switch it off automatically.
REPORTS_TO_DISABLE = 3

limiter = security.RateLimiter()
app = FastAPI(title="Trimly", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
init_db()
app.include_router(admin.router)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def client_ip(request: Request) -> str:
    # Behind Vercel the proxy appends the caller's address to x-forwarded-for, so the last
    # entry is the one it saw. Anything the caller typed sits in front of it and is ignored.
    # TRUST_PROXY=0 turns the header off entirely for a setup without a proxy.
    fwd = request.headers.get("x-forwarded-for")
    if fwd and os.environ.get("TRUST_PROXY", "1") == "1":
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, bucket: str, limit: int, window: float):
    ok, retry = limiter.check(f"{bucket}:{client_ip(request)}", limit, window)
    if not ok:
        raise HTTPException(429, f"Too many requests. Try again in {retry}s.", headers={"Retry-After": str(retry)})


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_code(db: Session) -> str:
    # Try ten random codes and take the first one that is free. If all ten are taken,
    # which would mean the space is nearly full, fall back to a longer code.
    for _ in range(10):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
        if not db.scalar(select(Link.id).where(Link.code == code)):
            return code
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN + 2))


def short_url(request: Request, code: str) -> str:
    base = os.environ.get("PUBLIC_BASE_URL") or str(request.base_url).rstrip("/")
    if os.environ.get("PUBLIC_BASE_URL") is None and request.headers.get("x-forwarded-proto") == "https":
        base = base.replace("http://", "https://", 1)
    return f"{base}/{code}"


class CreateIn(BaseModel):
    url: str = Field(max_length=4096)
    alias: str | None = Field(default=None, max_length=64)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)
    max_clicks: int | None = Field(default=None, ge=1, le=1_000_000)


def authorised(link: Link | None, token: str | None) -> Link:
    # A link is only manageable with its own token. Only the hash is stored, and the
    # comparison is constant time so the token cannot be guessed from the timing.
    if not link or not token or not secrets.compare_digest(link.token_hash, hash_token(token)):
        raise HTTPException(404, "Link not found or wrong manage token.")
    return link


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"ok": True}


@app.post("/api/links", status_code=201)
def create_link(body: CreateIn, request: Request, db: Session = Depends(get_db)):
    # Two limits on purpose: one stops a burst, the other stops a slow flood.
    rate_limit(request, "create-min", 10, 60)
    rate_limit(request, "create-hour", 60, 3600)
    try:
        url = security.validate_url(body.url, own_host=request.url.hostname)
        alias = security.validate_alias(body.alias) if body.alias else None
    except security.UrlRejected as e:
        raise HTTPException(422, str(e))
    token = secrets.token_urlsafe(18)
    # The manage token is shown to the creator once. Only its hash goes in the database.
    expires = utcnow() + timedelta(days=body.expires_in_days) if body.expires_in_days else None
    for attempt in range(3):
        code = alias or new_code(db)
        if alias and db.scalar(select(Link.id).where(func.lower(Link.code) == alias.lower())):
            raise HTTPException(409, "That alias is already taken.")
        link = Link(code=code, url=url, token_hash=hash_token(token), expires_at=expires,
                    max_clicks=body.max_clicks, creator_hash=analytics.hash_ip(client_ip(request)))
        db.add(link)
        try:
            db.commit()
            break
        except IntegrityError:
            db.rollback()
            if alias:
                raise HTTPException(409, "That alias is already taken.")
    else:
        raise HTTPException(503, "Could not allocate a code, try again.")
    return {"code": link.code, "short_url": short_url(request, link.code), "url": link.url,
            "manage_token": token, "expires_at": link.expires_at.isoformat() + "Z" if link.expires_at else None,
            "max_clicks": link.max_clicks}


@app.get("/api/links/{code}/stats")
def link_stats(code: str, request: Request, x_manage_token: str | None = Header(default=None),
               days: int = 30, db: Session = Depends(get_db)):
    rate_limit(request, "manage", 120, 60)
    link = authorised(db.scalar(select(Link).where(Link.code == code)), x_manage_token)
    data = analytics.compute_stats(db, link, days=max(1, min(days, 90)))
    data["short_url"] = short_url(request, link.code)
    return data


@app.delete("/api/links/{code}")
def delete_link(code: str, request: Request, x_manage_token: str | None = Header(default=None),
                db: Session = Depends(get_db)):
    rate_limit(request, "manage", 120, 60)
    link = authorised(db.scalar(select(Link).where(Link.code == code)), x_manage_token)
    db.query(Click).filter(Click.link_id == link.id).delete()
    db.query(Report).filter(Report.link_id == link.id).delete()
    db.delete(link)
    db.commit()
    return {"deleted": True}


class ReportIn(BaseModel):
    code: str = Field(max_length=64)
    reason: str | None = Field(default=None, max_length=200)


@app.post("/api/report")
def report_link(body: ReportIn, request: Request, db: Session = Depends(get_db)):
    # One report per address per link. Three different addresses and the link is
    # switched off automatically, without waiting for the owner to check.
    rate_limit(request, "report", 5, 3600)
    link = db.scalar(select(Link).where(Link.code == body.code))
    if not link:
        raise HTTPException(404, "Link not found.")
    who = analytics.hash_ip(client_ip(request))
    if not db.scalar(select(Report.id).where(Report.link_id == link.id, Report.reporter == who)):
        db.add(Report(link_id=link.id, reporter=who, reason=body.reason))
        db.commit()
    n = db.scalar(select(func.count(func.distinct(Report.reporter))).where(Report.link_id == link.id))
    if n >= REPORTS_TO_DISABLE and not link.disabled:
        link.disabled, link.disabled_reason = True, "reported"
        db.commit()
    return {"reported": True}


def record_click(link_id: int, ip: str, ua: str, referer: str | None):
    # Runs in the background after the redirect has already been sent, so a slow insert
    # never delays the visitor. It uses its own session because the request one is closed.
    info = analytics.parse_ua(ua)
    db = SessionLocal()
    try:
        db.add(Click(link_id=link_id, visitor=analytics.visitor_id(ip, ua),
                     referrer=analytics.referrer_host(referer)[:255], **info))
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{title}</title><style>body{{font-family:system-ui;background:#0b0d17;color:#e8eaf6;display:grid;place-items:center;
min-height:100vh;margin:0;text-align:center}}div{{max-width:420px;padding:24px}}h1{{font-size:44px;margin:0 0 8px}}
p{{color:#9aa0c3}}a{{color:#8b9bff}}</style><div><h1>{emoji}</h1><h2>{title}</h2><p>{msg}</p><a href="/">Create your own short link</a></div>"""


def page(status: int, emoji: str, title: str, msg: str):
    return HTMLResponse(PAGE.format(emoji=emoji, title=title, msg=msg), status_code=status)


@app.get("/{code}")
def follow(code: str, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    # The checks run cheapest first: shape of the code, rate limit, does it exist,
    # was it disabled, has it expired. Only then is the visitor redirected.
    if not security.ALIAS_RE.match(code):
        return page(404, "🔍", "Link not found", "Check the address and try again.")
    ip = client_ip(request)
    rate_limit(request, "redirect", 300, 60)
    link = db.scalar(select(Link).where(Link.code == code))
    if not link:
        return page(404, "🔍", "Link not found", "This short link doesn't exist or was deleted.")
    if link.disabled:
        return page(451, "🚫", "Link disabled", "This link was disabled after abuse reports.")
    if link.expires_at and link.expires_at <= utcnow():
        return page(410, "⌛", "Link expired", "This short link has expired.")
    # atomic click budget: concurrent requests can never exceed max_clicks
    res = db.execute(update(Link).where(Link.id == link.id,
                                        (Link.max_clicks.is_(None)) | (Link.clicks < Link.max_clicks))
                     .values(clicks=Link.clicks + 1))
    db.commit()
    if res.rowcount == 0:
        return page(410, "🔒", "Link limit reached", "This link reached its maximum number of clicks.")
    background.add_task(record_click, link.id, ip, request.headers.get("user-agent", ""),
                        request.headers.get("referer"))
    return RedirectResponse(link.url, status_code=302, headers={"Cache-Control": "no-store"})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
