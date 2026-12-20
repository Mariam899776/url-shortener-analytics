"""Admin area: first-run password, signed session tokens, moderation endpoints."""
import base64
import hashlib
import hmac
import os
import secrets
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Click, Link, Report, Setting, SessionLocal

router = APIRouter(prefix="/api/admin")
SESSION_SECONDS = 8 * 3600
ITERATIONS = 200_000


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get(db: Session, key: str) -> str | None:
    row = db.get(Setting, key)
    return row.value if row else None


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{salt.hex()}${dk.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt_hex, _ = stored.split("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt_hex)), stored)


def make_token(secret: str) -> str:
    exp = str(int(time.time()) + SESSION_SECONDS)
    sig = hmac.new(secret.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{exp}.{sig}".encode()).decode()


def verify_token(token: str, secret: str) -> bool:
    try:
        exp, sig = base64.urlsafe_b64decode(token.encode()).decode().split(".")
        good = hmac.new(secret.encode(), exp.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, good) and int(exp) > time.time()
    except Exception:
        return False


def require_admin(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    secret = _get(db, "secret")
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not secret or not token or not verify_token(token, secret):
        raise HTTPException(401, "Please log in.")


def _is_loopback(host: str) -> bool:
    """True when the request comes from this machine itself."""
    return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

def first_admin_allowed(request: Request, setup_token: str = "") -> bool:
    """May this request create the very first admin password?

    From the machine itself: yes, so a fresh clone works out of the box. From anywhere
    else: only with the deployment's ADMIN_SETUP_TOKEN.
    """
    host = request.client.host if request.client else ""
    if _is_loopback(host):
        return True
    expected = os.environ.get("ADMIN_SETUP_TOKEN", "")
    given = (setup_token or "").strip()
    return bool(expected) and secrets.compare_digest(expected.encode(), given.encode())


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class SetupIn(PasswordIn):
    setup_token: str = Field(default="", max_length=200)


def _limit(request: Request, bucket: str, n: int, window: float):
    from .main import rate_limit  # late import: avoids a circular import at start-up
    rate_limit(request, bucket, n, window)


@router.get("/status")
def status(db: Session = Depends(get_db)):
    return {"configured": _get(db, "password") is not None}


def reset_token_allowed(setup_token: str = "") -> bool:
    """May this request replace an admin password that is already set?

    Only with the deployment's ADMIN_RESET_TOKEN. It is the way back in when the password
    is lost: set it in the environment, enter it once, then remove it again.
    """
    expected = os.environ.get("ADMIN_RESET_TOKEN", "")
    given = (setup_token or "").strip()
    return bool(expected) and secrets.compare_digest(expected.encode(), given.encode())


def _save_admin(db: Session, password: str, replace: bool) -> str:
    secret = secrets.token_hex(32)
    rows = {"password": hash_password(password), "secret": secret}
    for key, value in rows.items():
        row = db.get(Setting, key)
        if row is None:
            db.add(Setting(key=key, value=value))
        elif replace:
            row.value = value
        else:
            raise HTTPException(409, "Admin password is already set.")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Admin password is already set.")
    return secret


@router.post("/setup")
def setup(body: SetupIn, request: Request, db: Session = Depends(get_db)):
    """Create the admin password, or replace it with the deployment's reset token.

    Creating it the first time needs ADMIN_SETUP_TOKEN from anywhere but the machine itself,
    so the first visitor cannot claim a fresh deployment. Replacing it needs
    ADMIN_RESET_TOKEN, so losing the password does not mean losing the admin area for good.
    """
    _limit(request, "admin-login", 10, 300)
    configured = _get(db, "password") is not None
    if configured:
        if not reset_token_allowed(body.setup_token):
            raise HTTPException(
                409,
                "An admin password is already set. To replace it, set ADMIN_RESET_TOKEN on the "
                "deployment and enter it here.",
            )
    elif not first_admin_allowed(request, body.setup_token):
        raise HTTPException(403, "This deployment has no admin yet. Set ADMIN_SETUP_TOKEN and enter it to create one.")
    if len(body.password) < 8:
        raise HTTPException(422, "Use at least 8 characters.")
    secret = _save_admin(db, body.password, replace=configured)
    return {"token": make_token(secret)}


@router.post("/login")
def login(body: PasswordIn, request: Request, db: Session = Depends(get_db)):
    _limit(request, "admin-login", 10, 300)
    stored, secret = _get(db, "password"), _get(db, "secret")
    if not stored or not check_password(body.password, stored):
        raise HTTPException(401, "Wrong password.")
    return {"token": make_token(secret)}


@router.get("/overview", dependencies=[Depends(require_admin)])
def overview(q: str = "", db: Session = Depends(get_db)):
    reports = dict(db.execute(select(Report.link_id, func.count()).group_by(Report.link_id)).all())
    stmt = select(Link).order_by(Link.created_at.desc()).limit(300)
    if q:
        like = f"%{q[:100]}%"
        stmt = select(Link).where(Link.code.ilike(like) | Link.url.ilike(like)).order_by(Link.created_at.desc()).limit(300)
    links = db.scalars(stmt).all()
    return {
        "totals": {
            "links": db.scalar(select(func.count()).select_from(Link)) or 0,
            "clicks": db.scalar(select(func.count()).select_from(Click).where(Click.is_bot.is_(False))) or 0,
            "disabled": db.scalar(select(func.count()).select_from(Link).where(Link.disabled.is_(True))) or 0,
            "reports": db.scalar(select(func.count()).select_from(Report)) or 0,
        },
        "links": [{"code": l.code, "url": l.url, "clicks": l.clicks, "created_at": l.created_at.isoformat() + "Z",
                   "disabled": l.disabled, "reason": l.disabled_reason, "reports": reports.get(l.id, 0),
                   "expires_at": l.expires_at.isoformat() + "Z" if l.expires_at else None,
                   "max_clicks": l.max_clicks} for l in links],
    }


def _link(db: Session, code: str) -> Link:
    link = db.scalar(select(Link).where(Link.code == code))
    if not link:
        raise HTTPException(404, "Link not found.")
    return link


@router.post("/links/{code}/disable", dependencies=[Depends(require_admin)])
def disable(code: str, db: Session = Depends(get_db)):
    link = _link(db, code)
    link.disabled, link.disabled_reason = True, "admin"
    db.commit()
    return {"ok": True}


@router.post("/links/{code}/enable", dependencies=[Depends(require_admin)])
def enable(code: str, db: Session = Depends(get_db)):
    link = _link(db, code)
    link.disabled, link.disabled_reason = False, None
    db.query(Report).filter(Report.link_id == link.id).delete()  # clear reports so it is not re-flagged
    db.commit()
    return {"ok": True}


@router.delete("/links/{code}", dependencies=[Depends(require_admin)])
def remove(code: str, db: Session = Depends(get_db)):
    link = _link(db, code)
    db.query(Click).filter(Click.link_id == link.id).delete()
    db.query(Report).filter(Report.link_id == link.id).delete()
    db.delete(link)
    db.commit()
    return {"ok": True}
