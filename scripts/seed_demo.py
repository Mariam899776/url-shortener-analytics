"""Create a demo link with realistic fake click history (local demos and screenshots).
Usage: DATABASE_URL=... python scripts/seed_demo.py"""
import hashlib
import os
import random
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.db import Click, Link, SessionLocal, init_db  # noqa: E402

random.seed(7)
init_db()
token = "demo-manage-key"
with SessionLocal() as db:
    link = db.query(Link).filter_by(code="launch").first()
    if not link:
        link = Link(code="launch", url="https://github.com/Mariam899776/url-shortener-analytics",
                    token_hash=hashlib.sha256(token.encode()).hexdigest(), clicks=0)
        db.add(link)
        db.commit()
    refs = [("t.co", 30), ("linkedin.com", 28), ("Direct", 22), ("google.com", 12), ("github.com", 8)]
    brs = [("Chrome", 55), ("Safari", 25), ("Firefox", 10), ("Edge", 10)]
    oss = [("Windows", 35), ("Android", 28), ("iOS", 22), ("macOS", 15)]
    now = datetime.utcnow()
    for d in range(30):
        n = int(6 + d * 1.6 + random.randint(0, 14))
        for _ in range(n):
            os_ = random.choices([o for o, _ in oss], [w for _, w in oss])[0]
            db.add(Click(link_id=link.id, ts=now - timedelta(days=29 - d, minutes=random.randint(0, 1300)),
                         visitor=f"v{random.randint(1, 2500)}",
                         referrer=random.choices([r for r, _ in refs], [w for _, w in refs])[0],
                         browser=random.choices([b for b, _ in brs], [w for _, w in brs])[0], os=os_,
                         device="Mobile" if os_ in ("Android", "iOS") else "Desktop", is_bot=False))
    db.commit()
    link.clicks = db.query(Click).filter_by(link_id=link.id).count()
    db.commit()
print("demo link: /launch  manage token:", token)
