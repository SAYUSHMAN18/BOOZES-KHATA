from fastapi import FastAPI, APIRouter, HTTPException, Depends, Header, Request
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import random
import uuid
import jwt
from pathlib import Path
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, timezone, timedelta

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("darubahi")


def _env_flag(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# In-memory DB fallback — dev/test only, never selected automatically in
# production (see the ENVIRONMENT/USE_MEMORY_DB check below).
# ---------------------------------------------------------------------------
def _matches(item: dict, query: dict) -> bool:
    for key, expected in query.items():
        actual = item.get(key)
        if isinstance(expected, dict):
            for op, val in expected.items():
                if op == "$gte" and not (actual is not None and actual >= val):
                    return False
                if op == "$gt" and not (actual is not None and actual > val):
                    return False
                if op == "$lte" and not (actual is not None and actual <= val):
                    return False
                if op == "$lt" and not (actual is not None and actual < val):
                    return False
                if op == "$eq" and actual != val:
                    return False
        elif actual != expected:
            return False
    return True


class _UpdateResult:
    """Mimics pymongo's UpdateResult (attribute access, not dict-style)."""

    def __init__(self, matched_count: int, modified_count: int, upserted_id=None):
        self.matched_count = matched_count
        self.modified_count = modified_count
        self.upserted_id = upserted_id


class _DeleteResult:
    def __init__(self, deleted_count: int):
        self.deleted_count = deleted_count


class _InsertResult:
    def __init__(self, inserted_id):
        self.inserted_id = inserted_id


class InMemoryCollection:
    def __init__(self):
        self._items = []

    async def find_one(self, query=None, projection=None):
        query = query or {}
        for item in self._items:
            if _matches(item, query):
                return self._project(item, projection)
        return None

    async def update_one(self, query=None, update=None, upsert=False):
        query = query or {}
        update = update or {}
        for item in self._items:
            if _matches(item, query):
                if "$set" in update:
                    for key, value in update["$set"].items():
                        item[key] = value
                if "$inc" in update:
                    for key, delta in update["$inc"].items():
                        item[key] = item.get(key, 0) + delta
                return _UpdateResult(matched_count=1, modified_count=1)

        if upsert:
            new_doc = {}
            if "$set" in update:
                new_doc.update(update["$set"])
            self._items.append(new_doc)
            return _UpdateResult(matched_count=0, modified_count=1, upserted_id=id(new_doc))

        return _UpdateResult(matched_count=0, modified_count=0)

    async def insert_one(self, doc):
        self._items.append(dict(doc))
        return _InsertResult(inserted_id=id(doc))

    async def delete_one(self, query=None):
        query = query or {}
        for idx, item in enumerate(self._items):
            if _matches(item, query):
                self._items.pop(idx)
                return _DeleteResult(deleted_count=1)
        return _DeleteResult(deleted_count=0)

    def find(self, query=None, projection=None):
        return InMemoryQuery(self, query or {}, projection or {})

    def _project(self, doc, projection):
        if not projection:
            return dict(doc)
        if projection.get("_id") == 0:
            return {k: v for k, v in doc.items() if k != "_id"}
        return {k: v for k, v in doc.items() if k in projection}


class InMemoryQuery:
    def __init__(self, collection, query, projection):
        self.collection = collection
        self.query = query
        self.projection = projection
        self.sort_field = None
        self.sort_direction = 1

    def sort(self, field, direction=-1):
        self.sort_field = field
        self.sort_direction = direction
        return self

    async def to_list(self, limit=1000):
        filtered = []
        for item in self.collection._items:
            if _matches(item, self.query):
                filtered.append(self.collection._project(item, self.projection))

        if self.sort_field is not None:
            filtered.sort(key=lambda item: item.get(self.sort_field) or "", reverse=self.sort_direction < 0)

        return filtered[:limit]


class InMemoryDatabase:
    def __init__(self):
        self.users = InMemoryCollection()
        self.otp_codes = InMemoryCollection()
        self.categories = InMemoryCollection()
        self.products = InMemoryCollection()
        self.sales = InMemoryCollection()
        self.stock_entries = InMemoryCollection()
        self.revoked_tokens = InMemoryCollection()
        self.rate_limit_hits = InMemoryCollection()
        self.expenses = InMemoryCollection()


# ---------------------------------------------------------------------------
# Config / DB
# ---------------------------------------------------------------------------
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT == "production"

mongo_url = os.getenv("MONGO_URL")
db_name = os.getenv("DB_NAME", "darubahi")
use_memory_db = _env_flag("USE_MEMORY_DB", default=not IS_PRODUCTION)

if IS_PRODUCTION and (use_memory_db or not mongo_url):
    raise RuntimeError(
        "Refusing to start with ENVIRONMENT=production and no real MongoDB configured. "
        "Set MONGO_URL and leave USE_MEMORY_DB unset (or '0')."
    )

client = None
db = None
if not use_memory_db and mongo_url:
    try:
        client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=2000, connect=False)
        db = client[db_name]
    except Exception as exc:
        if IS_PRODUCTION:
            raise
        logger.warning("MongoDB unavailable; using in-memory fallback: %s", exc)
        client = None
        db = None

if db is None:
    if IS_PRODUCTION:
        raise RuntimeError("Production environment requires a working MongoDB connection.")
    logger.warning("USE_MEMORY_DB active — data will NOT persist across restarts. Dev/test use only.")
    db = InMemoryDatabase()

JWT_SECRET = os.environ.get('JWT_SECRET')
if not JWT_SECRET:
    if IS_PRODUCTION:
        raise RuntimeError("JWT_SECRET must be set in production.")
    JWT_SECRET = 'dev-secret-not-for-production'
    logger.warning("JWT_SECRET not set — using an insecure development default. Do NOT use in production.")
JWT_ALG = 'HS256'
JWT_TTL_DAYS = int(os.getenv("JWT_TTL_DAYS", "60"))

# "Today" / "this month" for reports and the dashboard are calendar
# concepts in the shop owner's local timezone, not UTC. Every current
# target user is in India, so this defaults to IST (UTC+5:30) — override
# via env if that ever changes. Storage stays in UTC throughout; only the
# day/month bucketing below is timezone-shifted.
SHOP_TZ_OFFSET_MINUTES = int(os.getenv("SHOP_TZ_OFFSET_MINUTES", "330"))

TWILIO_SID = os.environ.get('TWILIO_ACCOUNT_SID')
TWILIO_TOKEN = os.environ.get('TWILIO_AUTH_TOKEN')
TWILIO_VERIFY_SID = os.environ.get('TWILIO_VERIFY_SERVICE_SID')
TWILIO_ENABLED = all([TWILIO_SID, TWILIO_TOKEN, TWILIO_VERIFY_SID])

twilio_client = None
if TWILIO_ENABLED:
    try:
        from twilio.rest import Client as TwilioClient
        twilio_client = TwilioClient(TWILIO_SID, TWILIO_TOKEN)
    except Exception as e:  # pragma: no cover
        logging.warning(f"Twilio init failed: {e}")
        twilio_client = None

PRESET_CATEGORIES = ["Whisky", "Rum", "Beer", "Wine", "Desi", "Vodka", "Gin", "Brandy"]

# Reserved QA number: always uses the local OTP path (never hits Twilio) so
# automated tests / demos can log in without a real SIM. Off by default in
# production — set ENABLE_QA_BYPASS=1 explicitly to re-enable it there.
ENABLE_QA_BYPASS = _env_flag("ENABLE_QA_BYPASS", default=not IS_PRODUCTION)

# Whether a generated OTP is echoed back in the send-otp response. This must
# stay off in production: it's the only thing standing between "SMS provider
# not configured" and "anyone can log in as anyone just by knowing their
# phone number". Off by default in production; on by default elsewhere so
# local dev keeps working without Twilio.
ALLOW_DEV_OTP_IN_RESPONSE = _env_flag("ALLOW_DEV_OTP_IN_RESPONSE", default=not IS_PRODUCTION)

TEST_PHONE = "+919999999999"
TEST_OTP = "123456"

OTP_TTL_SECONDS = 10 * 60
SEND_OTP_MAX_ATTEMPTS = 5
SEND_OTP_WINDOW_SECONDS = 15 * 60
VERIFY_OTP_MAX_ATTEMPTS = 5
VERIFY_OTP_WINDOW_SECONDS = 15 * 60
# Ceiling for the rate_limit_hits TTL index — larger than either window above
# so cleanup never races an active count, just sweeps stale rows eventually.
RATE_LIMIT_HIT_TTL_SECONDS = 60 * 60

SENTRY_DSN = os.getenv("SENTRY_DSN")
if SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=SENTRY_DSN, environment=ENVIRONMENT, traces_sample_rate=0.1)
        logger.info("Sentry error monitoring enabled.")
    except ImportError:
        logger.warning("SENTRY_DSN is set but the 'sentry-sdk' package isn't installed — add it to requirements.")

app = FastAPI(title="DaruBahi API")
api_router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


async def _rate_limited(kind: str, key: str, max_attempts: int, window_seconds: int) -> bool:
    """DB-backed so limits survive restarts and are shared across instances
    when running on real Mongo (unlike an in-process dict)."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=window_seconds)
    recent = await db.rate_limit_hits.find(
        {"kind": kind, "key": key, "ts": {"$gte": cutoff}}
    ).to_list(max_attempts + 1)
    if len(recent) >= max_attempts:
        return True
    await db.rate_limit_hits.insert_one({"id": new_id(), "kind": kind, "key": key, "ts": now})
    return False


def _otp_age_seconds(created_at: Optional[str]) -> float:
    if not created_at:
        return float("inf")
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:
        return float("inf")
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds()


def normalize_phone(phone: str) -> str:
    phone = (phone or "").strip().replace(" ", "").replace("-", "")
    if not phone:
        return phone
    if phone.startswith("+"):
        return phone
    # default to India country code for 10-digit numbers
    digits = phone.lstrip("0")
    if len(digits) == 10:
        return "+91" + digits
    return "+" + digits


def make_token(phone: str) -> str:
    payload = {
        "sub": phone,
        "jti": new_id(),
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(days=JWT_TTL_DAYS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


async def get_phone_from_token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    jti = payload.get("jti")
    if jti and await db.revoked_tokens.find_one({"jti": jti}):
        raise HTTPException(status_code=401, detail="Session has been logged out")
    return payload["sub"]


async def current_user(authorization: Optional[str] = Header(None)) -> dict:
    """Require a fully set-up shop owner."""
    phone = await get_phone_from_token(authorization)
    user = await db.users.find_one({"phone": phone}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Shop profile not set up")
    return user


def clean(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


_SHOP_TZ = timedelta(minutes=SHOP_TZ_OFFSET_MINUTES)


def _local_now() -> datetime:
    return datetime.now(timezone.utc) + _SHOP_TZ


def _to_local(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc) + _SHOP_TZ


def _date_key(iso: str) -> str:
    """Which local calendar day a stored UTC timestamp falls on."""
    return _to_local(iso).strftime("%Y-%m-%d")


def _month_key(iso: str) -> str:
    """Which local calendar month a stored UTC timestamp falls on."""
    return _to_local(iso).strftime("%Y-%m")


def _day_bounds(day: str):
    """UTC instant range covering local calendar day `day` (YYYY-MM-DD)."""
    local_start = datetime.strptime(day, "%Y-%m-%d")
    start = local_start - _SHOP_TZ
    end = start + timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _month_bounds(month: str):
    """UTC instant range covering local calendar month `month` (YYYY-MM)."""
    year, mon = (int(p) for p in month.split("-"))
    local_start = datetime(year, mon, 1)
    local_end = datetime(year + 1, 1, 1) if mon == 12 else datetime(year, mon + 1, 1)
    return (local_start - _SHOP_TZ).isoformat(), (local_end - _SHOP_TZ).isoformat()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class SendOtpReq(BaseModel):
    phone: str = Field(..., min_length=6, max_length=20)


class VerifyOtpReq(BaseModel):
    phone: str = Field(..., min_length=6, max_length=20)
    code: str = Field(..., min_length=4, max_length=10)


class SetupShopReq(BaseModel):
    shop_name: str = Field(..., min_length=1, max_length=120)
    owner_name: str = Field(..., min_length=1, max_length=120)
    shop_type: str = Field(..., min_length=1, max_length=60)  # Composite (FL+BB) | Desi | Desi + Beer
    address: Optional[str] = Field("", max_length=300)
    license_number: Optional[str] = Field("", max_length=60)


class CategoryReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class ProductReq(BaseModel):
    category: str = Field(..., min_length=1, max_length=60)
    brand_name: str = Field(..., min_length=1, max_length=120)
    size: str = Field(..., min_length=1, max_length=40)
    cost_price: float = Field(..., ge=0)
    selling_price: float = Field(..., ge=0)
    current_stock: int = Field(0, ge=0)
    min_stock: int = Field(5, ge=0)


class SaleReq(BaseModel):
    product_id: str
    quantity: int = Field(..., gt=0)


class SaleEditReq(BaseModel):
    quantity: int = Field(..., gt=0)


class ExpenseReq(BaseModel):
    category: str = Field(..., min_length=1, max_length=60)
    amount: float = Field(..., gt=0)
    note: Optional[str] = Field("", max_length=300)


class StockEntryReq(BaseModel):
    product_id: str
    stock_added: int = Field(0, ge=0)
    sold_quantity: int = Field(0, ge=0)
    damaged_quantity: int = Field(0, ge=0)


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------
@api_router.get("/")
async def root():
    return {"message": "DaruBahi API running", "twilio": TWILIO_ENABLED}


@api_router.post("/auth/send-otp")
async def send_otp(req: SendOtpReq):
    phone = normalize_phone(req.phone)
    if len(phone) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid mobile number")

    qa_bypass = ENABLE_QA_BYPASS and phone == TEST_PHONE

    if not qa_bypass and await _rate_limited("send_otp", phone, SEND_OTP_MAX_ATTEMPTS, SEND_OTP_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Too many OTP requests for this number. Please try again later.")

    if qa_bypass:
        await db.otp_codes.update_one(
            {"phone": phone},
            {"$set": {"phone": phone, "code": TEST_OTP, "created_at": now_iso()}},
            upsert=True,
        )
        return {"sent": True, "dev_mode": True, "dev_otp": TEST_OTP, "phone": phone}

    if twilio_client:
        try:
            await run_in_threadpool(
                lambda: twilio_client.verify.v2.services(TWILIO_VERIFY_SID)
                .verifications.create(to=phone, channel="sms")
            )
            return {"sent": True, "dev_mode": False, "phone": phone}
        except Exception as e:
            logger.warning(f"Twilio send failed: {e}")
            if IS_PRODUCTION:
                raise HTTPException(status_code=503, detail="Unable to send OTP right now. Please try again shortly.")

    if IS_PRODUCTION:
        # No SMS provider configured — fail closed rather than leaking a
        # usable OTP in the response.
        raise HTTPException(status_code=503, detail="OTP delivery is not configured.")

    # Dev fallback (non-production only): generate + store a code.
    code = f"{random.randint(0, 9999):04d}"
    await db.otp_codes.update_one(
        {"phone": phone},
        {"$set": {"phone": phone, "code": code, "created_at": now_iso()}},
        upsert=True,
    )
    resp = {"sent": True, "dev_mode": True, "phone": phone}
    if ALLOW_DEV_OTP_IN_RESPONSE:
        resp["dev_otp"] = code
    else:
        logger.info("Dev OTP generated for %s (withheld from response)", phone)
    return resp


@api_router.post("/auth/verify-otp")
async def verify_otp(req: VerifyOtpReq):
    phone = normalize_phone(req.phone)
    qa_bypass = ENABLE_QA_BYPASS and phone == TEST_PHONE
    approved = False

    if not qa_bypass and await _rate_limited("verify_otp", phone, VERIFY_OTP_MAX_ATTEMPTS, VERIFY_OTP_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Too many attempts. Please request a new OTP.")

    if twilio_client and not qa_bypass:
        try:
            check = await run_in_threadpool(
                lambda: twilio_client.verify.v2.services(TWILIO_VERIFY_SID)
                .verification_checks.create(to=phone, code=req.code)
            )
            approved = check.status == "approved"
        except Exception as e:
            logger.warning(f"Twilio verify failed, trying local fallback: {e}")

    if not approved:
        record = await db.otp_codes.find_one({"phone": phone})
        if (
            record
            and record.get("code") == req.code
            and _otp_age_seconds(record.get("created_at")) <= OTP_TTL_SECONDS
        ):
            approved = True

    if not approved:
        raise HTTPException(status_code=400, detail="Invalid OTP. Please try again.")

    await db.otp_codes.delete_one({"phone": phone})
    user = await db.users.find_one({"phone": phone}, {"_id": 0})
    token = make_token(phone)
    return {"token": token, "is_new_user": user is None, "user": user}


@api_router.post("/auth/logout")
async def logout(authorization: Optional[str] = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG], options={"verify_exp": False})
            jti = payload.get("jti")
            if jti:
                await db.revoked_tokens.update_one(
                    {"jti": jti}, {"$set": {"jti": jti, "revoked_at": datetime.now(timezone.utc)}}, upsert=True
                )
        except jwt.PyJWTError:
            pass
    return {"logged_out": True}


@api_router.post("/auth/setup-shop")
async def setup_shop(req: SetupShopReq, authorization: Optional[str] = Header(None)):
    phone = await get_phone_from_token(authorization)
    existing = await db.users.find_one({"phone": phone}, {"_id": 0})
    doc = {
        "id": existing["id"] if existing else new_id(),
        "phone": phone,
        "shop_name": req.shop_name.strip(),
        "owner_name": req.owner_name.strip(),
        "shop_type": req.shop_type,
        "address": req.address or "",
        "license_number": req.license_number or "",
        "created_at": existing["created_at"] if existing else now_iso(),
        "updated_at": now_iso(),
    }
    await db.users.update_one({"phone": phone}, {"$set": doc}, upsert=True)
    return doc


@api_router.get("/auth/me")
async def get_me(user: dict = Depends(current_user)):
    return user


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
@api_router.get("/categories")
async def list_categories(user: dict = Depends(current_user)):
    customs = await db.categories.find({"user_id": user["id"]}, {"_id": 0}).to_list(200)
    custom_names = [c["name"] for c in customs]
    names = PRESET_CATEGORIES + [n for n in custom_names if n not in PRESET_CATEGORIES]
    return {"categories": names, "presets": PRESET_CATEGORIES}


@api_router.post("/categories")
async def add_category(req: CategoryReq, user: dict = Depends(current_user)):
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Category name required")

    # Case-insensitive dedup — otherwise "beer" and "Beer" become two
    # separate categories that silently split a shop's reports.
    preset_match = next((p for p in PRESET_CATEGORIES if p.lower() == name.lower()), None)
    if preset_match:
        return {"name": preset_match}

    customs = await db.categories.find({"user_id": user["id"]}, {"_id": 0}).to_list(200)
    existing = next((c for c in customs if c["name"].lower() == name.lower()), None)
    if existing:
        return {"name": existing["name"]}

    await db.categories.insert_one({"id": new_id(), "user_id": user["id"], "name": name})
    return {"name": name}


@api_router.delete("/categories/{name}")
async def delete_category(name: str, user: dict = Depends(current_user)):
    if any(p.lower() == name.lower() for p in PRESET_CATEGORIES):
        raise HTTPException(status_code=400, detail="Preset categories can't be deleted")
    res = await db.categories.delete_one({"user_id": user["id"], "name": name})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Category not found")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
@api_router.get("/products")
async def list_products(category: Optional[str] = None, user: dict = Depends(current_user)):
    query = {"user_id": user["id"], "is_active": True}
    if category and category != "All":
        query["category"] = category
    products = await db.products.find(query, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return products


@api_router.get("/products/{product_id}")
async def get_product(product_id: str, user: dict = Depends(current_user)):
    prod = await db.products.find_one(
        {"id": product_id, "user_id": user["id"], "is_active": True}, {"_id": 0}
    )
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")
    return prod


async def _find_duplicate_product(user_id: str, category: str, brand_name: str, size: str, exclude_id: Optional[str] = None):
    existing = await db.products.find(
        {"user_id": user_id, "is_active": True, "category": category}, {"_id": 0}
    ).to_list(1000)
    for p in existing:
        if exclude_id and p["id"] == exclude_id:
            continue
        if p["brand_name"].strip().lower() == brand_name.lower() and p["size"].strip().lower() == size.lower():
            return p
    return None


@api_router.post("/products")
async def create_product(req: ProductReq, user: dict = Depends(current_user)):
    brand_name = req.brand_name.strip()
    size = req.size.strip()
    if await _find_duplicate_product(user["id"], req.category, brand_name, size):
        raise HTTPException(status_code=400, detail=f"{brand_name} · {size} already exists in {req.category}")
    doc = {
        "id": new_id(),
        "user_id": user["id"],
        "category": req.category,
        "brand_name": brand_name,
        "size": size,
        "cost_price": float(req.cost_price),
        "selling_price": float(req.selling_price),
        "current_stock": int(req.current_stock),
        "min_stock": int(req.min_stock),
        "is_active": True,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.products.insert_one(doc)
    return clean(doc)


@api_router.put("/products/{product_id}")
async def update_product(product_id: str, req: ProductReq, user: dict = Depends(current_user)):
    prod = await db.products.find_one({"id": product_id, "user_id": user["id"]})
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")
    brand_name = req.brand_name.strip()
    size = req.size.strip()
    if await _find_duplicate_product(user["id"], req.category, brand_name, size, exclude_id=product_id):
        raise HTTPException(status_code=400, detail=f"{brand_name} · {size} already exists in {req.category}")
    updates = {
        "category": req.category,
        "brand_name": brand_name,
        "size": size,
        "cost_price": float(req.cost_price),
        "selling_price": float(req.selling_price),
        "current_stock": int(req.current_stock),
        "min_stock": int(req.min_stock),
        "updated_at": now_iso(),
    }
    await db.products.update_one({"id": product_id}, {"$set": updates})
    updated = await db.products.find_one({"id": product_id}, {"_id": 0})
    return updated


@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, user: dict = Depends(current_user)):
    res = await db.products.update_one(
        {"id": product_id, "user_id": user["id"]}, {"$set": {"is_active": False, "updated_at": now_iso()}}
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Product not found")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Sales
# ---------------------------------------------------------------------------
async def _record_sale(user_id: str, prod: dict, qty: int, source: str):
    total_revenue = qty * prod["selling_price"]
    total_cost = qty * prod["cost_price"]
    profit = total_revenue - total_cost
    sale = {
        "id": new_id(),
        "user_id": user_id,
        "product_id": prod["id"],
        "brand_name": prod["brand_name"],
        "category": prod["category"],
        "size": prod["size"],
        "quantity": qty,
        "cost_price": prod["cost_price"],
        "selling_price": prod["selling_price"],
        "total_revenue": total_revenue,
        "total_cost": total_cost,
        "profit": profit,
        "source": source,
        "sale_date": now_iso(),
        "created_at": now_iso(),
    }
    await db.sales.insert_one(sale)
    return clean(sale)


@api_router.post("/sales")
async def create_sale(req: SaleReq, user: dict = Depends(current_user)):
    prod = await db.products.find_one({"id": req.product_id, "user_id": user["id"], "is_active": True}, {"_id": 0})
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")

    # Atomic conditional decrement: the stock check and the write happen in
    # one DB operation, so two near-simultaneous sales (double-tap, or a
    # future multi-device login) can't both pass a stale read and oversell
    # the same bottle.
    res = await db.products.update_one(
        {"id": prod["id"], "user_id": user["id"], "is_active": True, "current_stock": {"$gte": req.quantity}},
        {"$inc": {"current_stock": -req.quantity}, "$set": {"updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        current = await db.products.find_one({"id": prod["id"], "user_id": user["id"]}, {"_id": 0})
        available = current["current_stock"] if current else 0
        raise HTTPException(status_code=400, detail=f"Only {available} in stock")

    sale = await _record_sale(user["id"], prod, req.quantity, "Sale")
    return sale


@api_router.get("/sales")
async def list_sales(limit: int = 100, user: dict = Depends(current_user)):
    sales = await db.sales.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return sales


@api_router.get("/sales/{sale_id}")
async def get_sale(sale_id: str, user: dict = Depends(current_user)):
    sale = await db.sales.find_one({"id": sale_id, "user_id": user["id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    return sale


@api_router.put("/sales/{sale_id}")
async def update_sale(sale_id: str, req: SaleEditReq, user: dict = Depends(current_user)):
    """Correct a mis-entered sale (e.g. wrong quantity tapped in). Adjusts
    the linked product's stock by the delta and recomputes revenue/profit
    from the price the sale was originally recorded at."""
    sale = await db.sales.find_one({"id": sale_id, "user_id": user["id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    prod = await db.products.find_one({"id": sale["product_id"], "user_id": user["id"]}, {"_id": 0})
    if not prod:
        raise HTTPException(status_code=404, detail="Product for this sale no longer exists")

    # Atomic conditional adjustment, same reasoning as create_sale: only
    # increasing the sold quantity needs a stock check, and that check plus
    # the write happen in one DB operation.
    qty_delta = req.quantity - sale["quantity"]
    if qty_delta > 0:
        res = await db.products.update_one(
            {"id": prod["id"], "user_id": user["id"], "current_stock": {"$gte": qty_delta}},
            {"$inc": {"current_stock": -qty_delta}, "$set": {"updated_at": now_iso()}},
        )
        if res.matched_count == 0:
            raise HTTPException(
                status_code=400,
                detail=f"Only {prod['current_stock'] + sale['quantity']} available to allocate to this sale",
            )
    elif qty_delta < 0:
        await db.products.update_one(
            {"id": prod["id"], "user_id": user["id"]},
            {"$inc": {"current_stock": -qty_delta}, "$set": {"updated_at": now_iso()}},
        )

    total_revenue = req.quantity * sale["selling_price"]
    total_cost = req.quantity * sale["cost_price"]
    await db.sales.update_one(
        {"id": sale_id},
        {
            "$set": {
                "quantity": req.quantity,
                "total_revenue": total_revenue,
                "total_cost": total_cost,
                "profit": total_revenue - total_cost,
                "updated_at": now_iso(),
            }
        },
    )
    updated = await db.sales.find_one({"id": sale_id}, {"_id": 0})
    return updated


@api_router.delete("/sales/{sale_id}")
async def cancel_sale(sale_id: str, user: dict = Depends(current_user)):
    """Cancel a sale and restore the stock it consumed."""
    sale = await db.sales.find_one({"id": sale_id, "user_id": user["id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    prod = await db.products.find_one({"id": sale["product_id"], "user_id": user["id"]}, {"_id": 0})
    if prod:
        await db.products.update_one(
            {"id": prod["id"]},
            {"$set": {"current_stock": prod["current_stock"] + sale["quantity"], "updated_at": now_iso()}},
        )
    await db.sales.delete_one({"id": sale_id})
    return {"cancelled": True}


# ---------------------------------------------------------------------------
# Daily stock entry
# ---------------------------------------------------------------------------
@api_router.post("/stock-entries")
async def create_stock_entry(req: StockEntryReq, user: dict = Depends(current_user)):
    prod = await db.products.find_one({"id": req.product_id, "user_id": user["id"], "is_active": True}, {"_id": 0})
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")
    opening = prod["current_stock"]
    closing = opening + req.stock_added - req.sold_quantity - req.damaged_quantity
    if closing < 0:
        raise HTTPException(status_code=400, detail="Closing stock cannot be negative")
    entry = {
        "id": new_id(),
        "user_id": user["id"],
        "product_id": prod["id"],
        "brand_name": prod["brand_name"],
        "category": prod["category"],
        "size": prod["size"],
        "opening_stock": opening,
        "stock_added": req.stock_added,
        "sold_quantity": req.sold_quantity,
        "damaged_quantity": req.damaged_quantity,
        "closing_stock": closing,
        "entry_date": now_iso(),
        "created_at": now_iso(),
    }
    await db.stock_entries.insert_one(entry)
    if req.sold_quantity > 0:
        await _record_sale(user["id"], prod, req.sold_quantity, "Daily Entry")
    await db.products.update_one({"id": prod["id"]}, {"$set": {"current_stock": closing, "updated_at": now_iso()}})
    return clean(entry)


@api_router.get("/stock-entries")
async def list_stock_entries(limit: int = 100, user: dict = Depends(current_user)):
    entries = await db.stock_entries.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return entries


# ---------------------------------------------------------------------------
# Expenses (rent, electricity, staff, etc. — kept separate from sales so
# monthly reports can show a real net profit, not just gross sale margin)
# ---------------------------------------------------------------------------
@api_router.post("/expenses")
async def create_expense(req: ExpenseReq, user: dict = Depends(current_user)):
    doc = {
        "id": new_id(),
        "user_id": user["id"],
        "category": req.category.strip(),
        "amount": float(req.amount),
        "note": (req.note or "").strip(),
        "expense_date": now_iso(),
        "created_at": now_iso(),
    }
    await db.expenses.insert_one(doc)
    return clean(doc)


@api_router.get("/expenses")
async def list_expenses(limit: int = 100, user: dict = Depends(current_user)):
    expenses = await db.expenses.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return expenses


@api_router.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, user: dict = Depends(current_user)):
    res = await db.expenses.delete_one({"id": expense_id, "user_id": user["id"]})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Expense not found")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Dashboard + Reports
# ---------------------------------------------------------------------------
@api_router.get("/dashboard")
async def dashboard(user: dict = Depends(current_user)):
    today = _local_now().strftime("%Y-%m-%d")
    month = _local_now().strftime("%Y-%m")
    month_start, month_end = _month_bounds(month)

    month_sales = await db.sales.find(
        {"user_id": user["id"], "sale_date": {"$gte": month_start, "$lt": month_end}}, {"_id": 0}
    ).to_list(100000)
    month_expenses_list = await db.expenses.find(
        {"user_id": user["id"], "expense_date": {"$gte": month_start, "$lt": month_end}}, {"_id": 0}
    ).to_list(100000)
    # Top sellers are all-time, so this still scans full sale history. Fine
    # at MVP scale — move to a Mongo aggregation pipeline (or a maintained
    # rollup doc) once a shop's lifetime sale count gets into the tens of
    # thousands and this becomes a real cost.
    all_sales = await db.sales.find({"user_id": user["id"]}, {"_id": 0}).to_list(100000)
    products = await db.products.find({"user_id": user["id"], "is_active": True}, {"_id": 0}).to_list(10000)

    today_sales = [s for s in month_sales if _date_key(s["sale_date"]) == today]

    today_revenue = sum(s["total_revenue"] for s in today_sales)
    today_profit = sum(s["profit"] for s in today_sales)
    bottles_today = sum(s["quantity"] for s in today_sales)
    month_revenue = sum(s["total_revenue"] for s in month_sales)
    month_profit = sum(s["profit"] for s in month_sales)
    month_expenses = sum(e["amount"] for e in month_expenses_list)
    month_net_profit = month_profit - month_expenses

    low_stock = [p for p in products if p["current_stock"] <= p["min_stock"]]

    agg = {}
    for s in all_sales:
        k = s["brand_name"] + " " + s["size"]
        cur = agg.get(k, {"name": s["brand_name"], "size": s["size"], "qty": 0, "revenue": 0})
        cur["qty"] += s["quantity"]
        cur["revenue"] += s["total_revenue"]
        agg[k] = cur
    top_sellers = sorted(agg.values(), key=lambda x: x["qty"], reverse=True)[:5]

    recent = await db.sales.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(8)

    return {
        "shop_name": user["shop_name"],
        "owner_name": user["owner_name"],
        "shop_type": user["shop_type"],
        "today_revenue": today_revenue,
        "today_profit": today_profit,
        "bottles_today": bottles_today,
        "month_revenue": month_revenue,
        "month_profit": month_profit,
        "month_expenses": month_expenses,
        "month_net_profit": month_net_profit,
        "product_count": len(products),
        "low_stock_count": len(low_stock),
        "low_stock": low_stock[:5],
        "top_sellers": top_sellers,
        "recent_sales": recent,
    }


@api_router.get("/reports/daily")
async def daily_report(date: Optional[str] = None, user: dict = Depends(current_user)):
    day = date or _local_now().strftime("%Y-%m-%d")
    start, end = _day_bounds(day)
    day_sales = await db.sales.find(
        {"user_id": user["id"], "sale_date": {"$gte": start, "$lt": end}}, {"_id": 0}
    ).to_list(100000)

    total_revenue = sum(s["total_revenue"] for s in day_sales)
    total_profit = sum(s["profit"] for s in day_sales)
    total_bottles = sum(s["quantity"] for s in day_sales)

    agg = {}
    for s in day_sales:
        k = s["brand_name"] + " " + s["size"]
        cur = agg.get(k, {"name": s["brand_name"], "size": s["size"], "category": s["category"],
                          "qty": 0, "revenue": 0, "profit": 0})
        cur["qty"] += s["quantity"]
        cur["revenue"] += s["total_revenue"]
        cur["profit"] += s["profit"]
        agg[k] = cur
    brands = sorted(agg.values(), key=lambda x: x["revenue"], reverse=True)

    return {
        "date": day,
        "total_revenue": total_revenue,
        "total_profit": total_profit,
        "total_bottles": total_bottles,
        "brands": brands,
    }


@api_router.get("/reports/monthly")
async def monthly_report(month: Optional[str] = None, user: dict = Depends(current_user)):
    mon = month or _local_now().strftime("%Y-%m")
    start, end = _month_bounds(mon)
    mon_sales = await db.sales.find(
        {"user_id": user["id"], "sale_date": {"$gte": start, "$lt": end}}, {"_id": 0}
    ).to_list(100000)
    mon_expenses = await db.expenses.find(
        {"user_id": user["id"], "expense_date": {"$gte": start, "$lt": end}}, {"_id": 0}
    ).to_list(100000)
    products = await db.products.find({"user_id": user["id"], "is_active": True}, {"_id": 0}).to_list(10000)

    total_revenue = sum(s["total_revenue"] for s in mon_sales)
    total_profit = sum(s["profit"] for s in mon_sales)
    total_bottles = sum(s["quantity"] for s in mon_sales)
    total_expenses = sum(e["amount"] for e in mon_expenses)
    net_profit = total_profit - total_expenses

    expense_agg = {}
    for e in mon_expenses:
        cur = expense_agg.get(e["category"], {"category": e["category"], "amount": 0})
        cur["amount"] += e["amount"]
        expense_agg[e["category"]] = cur
    expenses_by_category = sorted(expense_agg.values(), key=lambda x: x["amount"], reverse=True)

    agg = {}
    for s in mon_sales:
        k = s["brand_name"] + " " + s["size"]
        cur = agg.get(k, {"name": s["brand_name"], "size": s["size"], "category": s["category"],
                          "qty": 0, "revenue": 0, "profit": 0})
        cur["qty"] += s["quantity"]
        cur["revenue"] += s["total_revenue"]
        cur["profit"] += s["profit"]
        agg[k] = cur
    brands = sorted(agg.values(), key=lambda x: x["revenue"], reverse=True)
    top5 = brands[:5]

    remaining_stock_units = sum(p["current_stock"] for p in products)
    remaining_stock_value = sum(p["current_stock"] * p["cost_price"] for p in products)

    # category-wise profit
    cat_agg = {}
    for s in mon_sales:
        cur = cat_agg.get(s["category"], {"category": s["category"], "revenue": 0, "profit": 0})
        cur["revenue"] += s["total_revenue"]
        cur["profit"] += s["profit"]
        cat_agg[s["category"]] = cur
    categories = sorted(cat_agg.values(), key=lambda x: x["revenue"], reverse=True)

    return {
        "month": mon,
        "total_revenue": total_revenue,
        "total_profit": total_profit,
        "total_bottles": total_bottles,
        "total_expenses": total_expenses,
        "net_profit": net_profit,
        "expenses_by_category": expenses_by_category,
        "top_brands": top5,
        "brands": brands,
        "categories": categories,
        "remaining_stock_units": remaining_stock_units,
        "remaining_stock_value": remaining_stock_value,
    }


app.include_router(api_router)

# Bearer-token auth doesn't need cookies, so credentials stay off — that
# makes a wildcard origin safe. Lock ALLOWED_ORIGINS down to real origins
# (comma-separated) once the app has a fixed web/app domain.
_allowed_origins_env = os.getenv("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS = [o.strip() for o in _allowed_origins_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_credentials=False,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root_health():
    return {"status": "ok"}


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.on_event("startup")
async def ensure_indexes():
    """Create indexes + TTL cleanup on real Mongo. No-op on the in-memory
    fallback (which has no indexes and isn't used in production anyway)."""
    if client is None:
        return
    try:
        await db.users.create_index("phone", unique=True)
        await db.otp_codes.create_index("phone", unique=True)
        await db.categories.create_index([("user_id", 1), ("name", 1)])
        await db.products.create_index([("user_id", 1), ("is_active", 1), ("category", 1)])
        await db.sales.create_index([("user_id", 1), ("sale_date", 1)])
        await db.sales.create_index([("user_id", 1), ("created_at", -1)])
        await db.stock_entries.create_index([("user_id", 1), ("created_at", -1)])
        await db.expenses.create_index([("user_id", 1), ("expense_date", 1)])
        await db.revoked_tokens.create_index("jti", unique=True)
        # exp claim on the longest-lived token this deployment could have
        # issued, plus a day of buffer — no point keeping a revocation
        # record longer than the token it revokes could ever be valid for.
        await db.revoked_tokens.create_index(
            "revoked_at", expireAfterSeconds=60 * 60 * 24 * (JWT_TTL_DAYS + 1)
        )
        await db.rate_limit_hits.create_index([("kind", 1), ("key", 1), ("ts", 1)])
        await db.rate_limit_hits.create_index("ts", expireAfterSeconds=RATE_LIMIT_HIT_TTL_SECONDS)
    except Exception as exc:
        logger.warning("Index creation failed (non-fatal, but check Mongo permissions): %s", exc)


@app.on_event("shutdown")
async def shutdown_db_client():
    if client is not None:
        client.close()
