import logging
import time
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from jose import JWTError, jwt
import bcrypt
import httpx
from pydantic import BaseModel, EmailStr, Field
import os

from database import get_db
from models import User, SubscriptionTier
from rate_limit import limiter, ip_key_func, check_login_allowed, fail_login
from timeutil import utcnow
from loops import send_user_onboarded_event
from metrics import mark_active
import apple_auth

logger = logging.getLogger(__name__)

router = APIRouter()

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY == "change-me-in-production":
    raise RuntimeError(
        "SECRET_KEY is not set. Generate one with `openssl rand -hex 32` and put it in backend/.env"
    )
ALGORITHM = "HS256"
# 7 days; the app slides the session by calling /auth/refresh on launch
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7

OAUTH_PROVIDERS = {
    "google": {
        "jwks_url": "https://www.googleapis.com/oauth2/v3/certs",
        "issuers": {"https://accounts.google.com", "accounts.google.com"},
        "audience_env": "GOOGLE_OAUTH_CLIENT_ID",
        "sub_field": "google_sub",
    },
    "apple": {
        "jwks_url": "https://appleid.apple.com/auth/keys",
        "issuers": {"https://appleid.apple.com"},
        "audience_env": "APPLE_CLIENT_ID",  # the app's bundle ID for native Sign in with Apple
        "sub_field": "apple_sub",
    },
}

JWKS_CACHE_TTL_SECONDS = 3600
_jwks_cache: dict[str, tuple[float, dict]] = {}

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


# --- Schemas ---

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    caregiver_mode: bool = False
    platform: Optional[str] = None  # "ios" or "android", for the user_onboarded Loops event


class OAuthRequest(BaseModel):
    provider: str          # "apple" or "google"
    id_token: str
    authorization_code: Optional[str] = None  # Apple only; exchanged so we can revoke on deletion
    caregiver_mode: bool = False
    platform: Optional[str] = None  # "ios" or "android", for the user_onboarded Loops event


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    caregiver_mode: bool
    subscription_tier: str


# --- Helpers ---

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_token(user: User) -> str:
    expire = utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user.id), "ver": user.token_version or 0, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub"))
        token_version = int(payload.get("ver"))
    except (JWTError, TypeError, ValueError):
        raise credentials_exc
    user = db.query(User).filter(User.id == user_id).first()
    if not user or token_version != (user.token_version or 0):
        raise credentials_exc
    return user


def _get_jwks(jwks_url: str, force_refresh: bool = False) -> dict:
    cached = _jwks_cache.get(jwks_url)
    if cached and not force_refresh and time.monotonic() - cached[0] < JWKS_CACHE_TTL_SECONDS:
        return cached[1]
    try:
        resp = httpx.get(jwks_url, timeout=10)
        resp.raise_for_status()
    except httpx.HTTPError:
        if cached:
            return cached[1]
        raise HTTPException(status_code=503, detail="Could not reach identity provider")
    jwks = resp.json()
    _jwks_cache[jwks_url] = (time.monotonic(), jwks)
    return jwks


def _verify_oauth_id_token(provider: str, id_token: str) -> dict:
    """Verify an Apple/Google id_token (signature, issuer, audience) and return its claims."""
    config = OAUTH_PROVIDERS.get(provider)
    if not config:
        raise HTTPException(status_code=400, detail="provider must be 'apple' or 'google'")

    # Comma-separated: a provider can issue tokens with different audiences per
    # platform (e.g. Google's iOS and Android client IDs are different values,
    # but either is a legitimate MedScout client). jose's audience check only
    # accepts one string, so membership is checked manually below instead.
    allowed_audiences = {
        a.strip() for a in os.getenv(config["audience_env"], "").split(",") if a.strip()
    }
    if not allowed_audiences:
        raise HTTPException(
            status_code=503,
            detail=f"{provider} sign-in not configured (set {config['audience_env']})",
        )

    invalid = HTTPException(status_code=401, detail="Invalid identity token")
    try:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
    except JWTError as e:
        logger.warning("%s oauth: malformed token header: %s", provider, e)
        raise invalid

    jwks = _get_jwks(config["jwks_url"])
    key = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if key is None:
        # Provider may have rotated keys since we cached — refresh once
        jwks = _get_jwks(config["jwks_url"], force_refresh=True)
        key = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if key is None:
        logger.warning("%s oauth: no matching JWKS key for kid=%s", provider, kid)
        raise invalid

    try:
        # We only ever receive the id_token, never the access_token it was
        # issued alongside — there's nothing to bind the at_hash claim to (and
        # we don't need one; identity comes from signature + aud/iss/sub, not
        # from proving possession of a matching access token). Audience is
        # verified manually below (see allowed_audiences), not by jose.
        claims = jwt.decode(
            id_token, key, algorithms=["RS256"],
            options={"verify_at_hash": False, "verify_aud": False},
        )
    except JWTError as e:
        unverified = jwt.get_unverified_claims(id_token) if id_token else {}
        logger.warning(
            "%s oauth: token verification failed: %s (expected one of audiences=%s, got aud=%s iss=%s)",
            provider, e, allowed_audiences, unverified.get("aud"), unverified.get("iss"),
        )
        raise invalid

    if claims.get("aud") not in allowed_audiences:
        logger.warning(
            "%s oauth: unexpected audience %s (expected one of %s)",
            provider, claims.get("aud"), allowed_audiences,
        )
        raise invalid
    if claims.get("iss") not in config["issuers"]:
        logger.warning("%s oauth: unexpected issuer %s", provider, claims.get("iss"))
        raise invalid
    if not claims.get("sub"):
        logger.warning("%s oauth: token missing sub claim", provider)
        raise invalid
    return claims


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(user),
        user_id=user.id,
        caregiver_mode=user.caregiver_mode,
        subscription_tier=user.subscription_tier.value,
    )


# --- Routes ---

@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("60/hour", key_func=ip_key_func)
def register(request: Request, body: RegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(
        email=body.email,
        hashed_password=hash_password(body.password),
        caregiver_mode=body.caregiver_mode,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Two signups raced past the check above; the unique index decided.
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    db.refresh(user)
    send_user_onboarded_event(user.email, body.platform)
    return _token_response(user)


# Verifying against this when the email doesn't exist keeps login timing
# constant, so response time can't be used to probe which emails are registered.
_DUMMY_HASH = hash_password("dummy-timing-equalizer")


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute", key_func=ip_key_func)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email_wide_over = check_login_allowed(request, form.username)
    user = db.query(User).filter(User.email == form.username).first()
    if not user or not user.hashed_password:
        verify_password(form.password, _DUMMY_HASH)
        fail_login(request, form.username, email_wide_over)
    if not verify_password(form.password, user.hashed_password):
        fail_login(request, form.username, email_wide_over)
    return _token_response(user)


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("30/hour")
def refresh_token(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Exchange a valid (unexpired, unrevoked) token for a fresh one."""
    response = _token_response(current_user)
    mark_active(db, current_user.id)  # the app calls this on launch
    db.commit()
    return response


@router.post("/logout-all", status_code=204)
@limiter.limit("30/hour")
def logout_all(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Invalidate every outstanding session for this account."""
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()


@router.post("/oauth", response_model=TokenResponse)
@limiter.limit("10/minute", key_func=ip_key_func)
def oauth_login(request: Request, body: OAuthRequest, db: Session = Depends(get_db)):
    """
    Exchange a verified Apple or Google id_token for a MedScout session token.
    Identity comes exclusively from the verified token claims — the client
    cannot choose which account it signs into.
    """
    claims = _verify_oauth_id_token(body.provider, body.id_token)
    sub_field = OAUTH_PROVIDERS[body.provider]["sub_field"]
    sub = claims["sub"]
    email = claims.get("email")
    # Google sends a bool; Apple sends the string "true"
    email_verified = claims.get("email_verified") in (True, "true")

    # Apple's code exchange is a slow outbound call and needs no DB state, so do
    # it before the first query rather than while holding a connection.
    apple_refresh_token = None
    if body.provider == "apple" and body.authorization_code:
        apple_refresh_token = apple_auth.exchange_code_for_refresh_token(body.authorization_code)

    user = db.query(User).filter(getattr(User, sub_field) == sub).first()
    is_new_account = False

    if not user and email and email_verified:
        # Link this provider to an existing password/other-provider account
        user = db.query(User).filter(User.email == email).first()
        if user:
            setattr(user, sub_field, sub)

    if not user:
        if not email or not email_verified:
            raise HTTPException(
                status_code=400,
                detail="A verified email is required for first-time OAuth sign-in",
            )
        user = User(
            email=email,
            caregiver_mode=body.caregiver_mode,
            **{sub_field: sub},
        )
        db.add(user)
        is_new_account = True

    if apple_refresh_token:
        user.apple_refresh_token = apple_refresh_token

    db.commit()
    db.refresh(user)
    if is_new_account:
        send_user_onboarded_event(user.email, body.platform)
    return _token_response(user)
