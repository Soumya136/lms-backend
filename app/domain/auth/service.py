import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.domain.auth.models import RefreshToken, User
from app.domain.auth.schemas import UserCreate


class InvalidRefreshToken(Exception):
    """The refresh token is unknown, expired, revoked or belongs to an inactive user."""


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    user: User


async def get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    """Fetch a user by email address."""
    result = await db.execute(select(User).where(User.email == email))
    return result.scalars().first()


async def get_user_by_id(db: AsyncSession, user_id: int) -> Optional[User]:
    """Fetch a user by database ID."""
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalars().first()


async def create_user(db: AsyncSession, user_in: UserCreate) -> User:
    """Create a new user in the database."""
    hashed_pwd = hash_password(user_in.password)
    db_user = User(
        email=user_in.email,
        hashed_password=hashed_pwd,
        name=user_in.name,
        is_active=True,
    )
    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)
    return db_user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> Optional[User]:
    """Verify user credentials and return the user if valid."""
    user = await get_user_by_email(db, email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


# --------------------------------------------------------------------------- #
# Access / refresh tokens
# --------------------------------------------------------------------------- #

def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _add_refresh_token(
    db: AsyncSession,
    user_id: int,
    family_id: str,
    user_agent: Optional[str],
    ip_address: Optional[str],
) -> tuple[str, RefreshToken]:
    """Create a refresh token row (not committed). Returns (plain token, row)."""
    raw = generate_refresh_token()
    row = RefreshToken(
        user_id=user_id,
        token_hash=hash_token(raw),
        family_id=family_id,
        expires_at=_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        user_agent=(user_agent or None) and user_agent[:512],
        ip_address=ip_address,
    )
    db.add(row)
    await db.flush()  # assigns row.id
    return raw, row


def _make_access_token(user: User) -> tuple[str, int]:
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    return create_access_token(subject=user.id), expires_in


async def issue_token_pair(
    db: AsyncSession,
    user: User,
    user_agent: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> TokenPair:
    """Start a new session (token family) for a user who just logged in."""
    refresh_raw, _ = await _add_refresh_token(
        db, user.id, uuid.uuid4().hex, user_agent, ip_address
    )
    await db.commit()
    access, expires_in = _make_access_token(user)
    return TokenPair(access, refresh_raw, expires_in, user)


async def _revoke_family(db: AsyncSession, family_id: str) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def rotate_refresh_token(
    db: AsyncSession,
    raw_token: str,
    user_agent: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> TokenPair:
    """Exchange a valid refresh token for a new access + refresh pair.

    The presented token is revoked. If it was already revoked, it is being reused
    (likely stolen), so the whole family is revoked and the call fails.
    """
    result = await db.execute(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_token(raw_token))
        .with_for_update()
    )
    row = result.scalars().first()

    if row is None:
        raise InvalidRefreshToken()

    if row.revoked_at is not None:
        await _revoke_family(db, row.family_id)
        await db.commit()
        raise InvalidRefreshToken()

    if row.expires_at <= _now():
        await db.rollback()
        raise InvalidRefreshToken()

    user = await get_user_by_id(db, row.user_id)
    if user is None or not user.is_active:
        await _revoke_family(db, row.family_id)
        await db.commit()
        raise InvalidRefreshToken()

    new_raw, new_row = await _add_refresh_token(
        db, user.id, row.family_id, user_agent, ip_address
    )
    row.revoked_at = _now()
    row.replaced_by_id = new_row.id
    await db.commit()

    access, expires_in = _make_access_token(user)
    return TokenPair(access, new_raw, expires_in, user)


async def revoke_refresh_token(db: AsyncSession, raw_token: str) -> None:
    """Logout of one session: revoke every token in the presented token's family.

    Silently does nothing for unknown tokens so logout is idempotent.
    """
    result = await db.execute(
        select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_token(raw_token))
    )
    family_id = result.scalar_one_or_none()
    if family_id is not None:
        await _revoke_family(db, family_id)
        await db.commit()


async def revoke_all_user_tokens(db: AsyncSession, user_id: int) -> None:
    """Logout everywhere: revoke every active refresh token of the user."""
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    await db.commit()


async def purge_expired_tokens(db: AsyncSession) -> int:
    """Delete expired refresh tokens. Intended for a periodic background task."""
    result = await db.execute(delete(RefreshToken).where(RefreshToken.expires_at < _now()))
    await db.commit()
    return result.rowcount or 0
