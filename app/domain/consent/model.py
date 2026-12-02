"""
Consent Domain Model

ORM 모델(app/models/consent.py)을 도메인에서 쓰도록 다시 내보낸다.
"""
from app.models.consent import Consent, ConsentAnnouncement, ConsentNoticeSeen

__all__ = ["Consent", "ConsentAnnouncement", "ConsentNoticeSeen"]
