
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path
from datetime import datetime
import json
import re
import uuid
import os

from app.database import (
    init_db,
    get_connection,
    CATALOG,
    DEFAULT_BUSINESS_ID
)

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
ORDERS_FILE = DATA_DIR / "orders.json"

app = FastAPI(title="DukaanSathi AI", version="2.0.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


ALIASES = {
    "rice": ["rice", "chawal", "chaawal", "चावल", "तांदूळ", "tandul"],
    "wheat": ["wheat", "gehun", "गेहूं", "गहू"],
    "sugar": ["sugar", "chini", "चीनी", "साखर"],
    "oil": ["oil", "tel", "तेल"],
    "milk": ["milk", "doodh", "दूध"],
    "tea": ["tea", "chai", "चाय", "चहा"],
    "soap": ["soap", "sabun", "साबुन"],
    "dal": ["dal", "दाल"]
}

NUMBERS = {
    "one": 1, "a": 1, "ek": 1, "एक": 1,
    "two": 2, "do": 2, "दो": 2, "दोन": 2,
    "three": 3, "teen": 3, "तीन": 3,
    "four": 4, "char": 4, "चार": 4,
    "five": 5, "paanch": 5, "पांच": 5, "पाच": 5,
    "half": 0.5, "aadha": 0.5, "आधा": 0.5, "अर्धा": 0.5
}


# -----------------------------
# REQUEST MODELS
# -----------------------------

class ParseRequest(BaseModel):
    transcript: str


class OrderRequest(BaseModel):
    transcript: str
    customer: str = "Walk-in customer"
    speaker_role: str = "customer"


class StockRequest(BaseModel):
    product: str
    quantity: float = Field(gt=0)
    note: str = "Stock added"


class ProductCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    category: str = "general"
    unit: str = "piece"
    price: float = Field(ge=0)
    stock: float = Field(ge=0)
    low_stock_threshold: float = Field(default=5, ge=0)
    sku: str = ""
    barcode: str = ""


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    category: str | None = None
    unit: str | None = None
    price: float | None = Field(default=None, ge=0)
    low_stock_threshold: float | None = Field(default=None, ge=0)
    sku: str | None = None
    barcode: str | None = None


# -----------------------------
# LEGACY ORDER MIGRATION
# -----------------------------

def migrate_legacy_orders():
    """Import old JSON orders once. Historical stock is not changed."""

    if not ORDERS_FILE.exists():
        return

    try:
        old_orders = json.loads(
            ORDERS_FILE.read_text(encoding="utf-8")
        )
    except (json.JSONDecodeError, OSError):
        return

    if not isinstance(old_orders, list):
        return

    with get_connection() as conn:
        for old in old_orders:
            order_id = old.get("id")

            if not order_id:
                continue

            exists = conn.execute(
                "SELECT 1 FROM orders WHERE id = ?",
                (order_id,)
            ).fetchone()

            if exists:
                continue

            conn.execute("""
                INSERT INTO orders
                (id, business_id, customer, speaker_role, transcript,
                 total, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                order_id,
                DEFAULT_BUSINESS_ID,
                old.get("customer", "Walk-in customer"),
                "customer",
                old.get("transcript", ""),
                float(old.get("total", 0)),
                old.get("status", "Confirmed"),
                old.get("created_at", datetime.now().isoformat())
            ))

            for item in old.get("items", []):
                product_key = item.get("product")

                product = conn.execute("""
                    SELECT id FROM products
                    WHERE business_id = ? AND catalog_key = ?
                """, (
                    DEFAULT_BUSINESS_ID,
                    product_key
                )).fetchone()

                if not product:
                    continue

                conn.execute("""
                    INSERT INTO order_items
                    (order_id, product_id, quantity, unit, unit_price, total)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    order_id,
                    product["id"],
                    float(item.get("quantity", 0)),
                    item.get("unit", ""),
                    float(item.get("unit_price", 0)),
                    float(item.get("total", 0))
                ))


# -----------------------------
# STARTUP
# -----------------------------

@app.on_event("startup")
def startup():
    init_db()
    migrate_legacy_orders()


# -----------------------------
# VOICE PARSING HELPERS
# -----------------------------

def number_before(text, position):

    prefix = text[max(0, position - 28):position].lower()

    matches = list(
        re.finditer(r"\d+(?:\.\d+)?", prefix)
    )

    if matches:
        return float(matches[-1].group())

    words = re.findall(
        r"[a-zA-Z]+|[\u0900-\u097F]+",
        prefix
    )

    for word in reversed(words[-4:]):
        if word in NUMBERS:
            return NUMBERS[word]

    return 1.0


def parse_transcript(transcript, business_id=DEFAULT_BUSINESS_ID):

    text = transcript.strip().lower()

    if not text:
        raise ValueError("Please speak or enter an order.")

    found = []

    with get_connection() as conn:

        for key, aliases in ALIASES.items():

            for alias in sorted(aliases, key=len, reverse=True):

                idx = text.find(alias.lower())

                if idx < 0:
                    continue

                product = conn.execute("""
                    SELECT * FROM products
                    WHERE business_id = ? AND catalog_key = ?
                """, (
                    business_id,
                    key
                )).fetchone()

                if not product:
                    break

                quantity = number_before(text, idx)

                segment = text[idx:idx + 65]

                price_match = re.search(
                    r"(?:₹|rs\.?|rupees?|रुपये|रुपए|रु)\s*(\d+(?:\.\d+)?)|"
                    r"(\d+(?:\.\d+)?)\s*(?:₹|rs\.?|rupees?|रुपये|रुपए|रु)",
                    segment
                )

                price = (
                    float(next(g for g in price_match.groups() if g))
                    if price_match
                    else float(product["price"])
                )

                found.append({
                    "product": key,
                    "product_id": product["id"],
                    "name": product["name"],
                    "quantity": quantity,
                    "unit": product["unit"],
                    "unit_price": price,
                    "total": round(quantity * price, 2)
                })

                break

    if not found:
        raise ValueError(
            "Product not identified. Try rice, wheat, sugar, oil, "
            "milk, tea, soap or dal."
        )

    unique = {}

    for item in found:
        unique[item["product"]] = item

    return list(unique.values())


# -----------------------------
# HOME AND HEALTH
# -----------------------------

@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": "DukaanSathi AI",
        "version": "2.0.0"
    }


# -----------------------------
# BUSINESS
# -----------------------------

@app.get("/api/business")
def get_business():

    with get_connection() as conn:

        business = conn.execute(
            "SELECT * FROM businesses WHERE id = ?",
            (DEFAULT_BUSINESS_ID,)
        ).fetchone()

    if not business:
        raise HTTPException(
            status_code=404,
            detail="Business not found."
        )

    return dict(business)


# -----------------------------
# CATALOG
# -----------------------------

@app.get("/api/catalog")
def catalog():

    with get_connection() as conn:

        rows = conn.execute("""
            SELECT catalog_key AS id, name, unit,
                   price AS suggested_price, stock
            FROM products
            WHERE business_id = ?
            ORDER BY name
        """, (DEFAULT_BUSINESS_ID,)).fetchall()

    return [dict(row) for row in rows]


# -----------------------------
# INVENTORY
# -----------------------------

# -----------------------------
# PRODUCT MANAGEMENT
# -----------------------------

@app.get("/api/products")
def list_products():

    with get_connection() as conn:
        rows = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE business_id = ?
            ORDER BY name
        """, (DEFAULT_BUSINESS_ID,)).fetchall()

    return [dict(row) for row in rows]


@app.post("/api/products")
def create_product(req: ProductCreateRequest):

    name = req.name.strip()
    unit = req.unit.strip()
    category = req.category.strip() or "general"
    sku = req.sku.strip() or None
    barcode = req.barcode.strip() or None

    if not name:
        raise HTTPException(
            status_code=422,
            detail="Product name cannot be empty."
        )

    if not unit:
        raise HTTPException(
            status_code=422,
            detail="Product unit cannot be empty."
        )

    product_id = str(uuid.uuid4())
    catalog_key = "custom_" + uuid.uuid4().hex

    with get_connection() as conn:

        if sku:
            exists = conn.execute("""
                SELECT id FROM products
                WHERE business_id = ? AND sku = ?
            """, (DEFAULT_BUSINESS_ID, sku)).fetchone()

            if exists:
                raise HTTPException(
                    status_code=409,
                    detail="This SKU already exists."
                )

        if barcode:
            exists = conn.execute("""
                SELECT id FROM products
                WHERE business_id = ? AND barcode = ?
            """, (DEFAULT_BUSINESS_ID, barcode)).fetchone()

            if exists:
                raise HTTPException(
                    status_code=409,
                    detail="This barcode already exists."
                )

        conn.execute("""
            INSERT INTO products (
                id, business_id, catalog_key, name, category,
                unit, price, stock, low_stock_threshold, sku, barcode
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            product_id,
            DEFAULT_BUSINESS_ID,
            catalog_key,
            name,
            category,
            unit,
            req.price,
            req.stock,
            req.low_stock_threshold,
            sku,
            barcode
        ))

        if req.stock > 0:
            conn.execute("""
                INSERT INTO stock_movements (
                    business_id, product_id, movement_type,
                    quantity, note
                )
                VALUES (?, ?, 'purchase', ?, ?)
            """, (
                DEFAULT_BUSINESS_ID,
                product_id,
                req.stock,
                "Opening stock"
            ))

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ?
        """, (product_id,)).fetchone()

    return {
        "message": "Product created successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }
    
@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }

@app.put("/api/products/{product_id}")
def update_product(product_id: str, req: ProductUpdateRequest):

    updates = req.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields provided for update."
        )

    for field in ("name", "category", "unit", "sku", "barcode"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "name" in updates and not updates["name"]:
        raise HTTPException(status_code=422, detail="Product name cannot be empty.")

    if "unit" in updates and not updates["unit"]:
        raise HTTPException(status_code=422, detail="Product unit cannot be empty.")

    for field in ("sku", "barcode"):
        if field in updates and updates[field] == "":
            updates[field] = None

    allowed_fields = {
        "name", "category", "unit", "price",
        "low_stock_threshold", "sku", "barcode"
    }

    updates = {
        key: value for key, value in updates.items()
        if key in allowed_fields and value is not None
    }

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

        if not existing:
            raise HTTPException(status_code=404, detail="Product not found.")

        for field in ("sku", "barcode"):
            value = updates.get(field)
            if value:
                duplicate = conn.execute(
                    f"""SELECT id FROM products
                        WHERE business_id = ? AND {field} = ? AND id != ?""",
                    (DEFAULT_BUSINESS_ID, value, product_id)
                ).fetchone()

                if duplicate:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This {field} already exists."
                    )

        set_clause = ", ".join(f"{field} = ?" for field in updates)
        values = list(updates.values())

        conn.execute(
            f"""UPDATE products
                SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND business_id = ?""",
            (*values, product_id, DEFAULT_BUSINESS_ID)
        )

        product = conn.execute("""
            SELECT id, catalog_key, name, category, unit,
                   price, stock, low_stock_threshold, sku, barcode
            FROM products
            WHERE id = ? AND business_id = ?
        """, (product_id, DEFAULT_BUSINESS_ID)).fetchone()

    return {
        "message": "Product updated successfully.",
        "product": dict(product)
    }


@app.get("/api/inventory")
def inventory():

    with get_connection() as conn:

        rows = conn.execute("""
            SELECT id, catalog_key, name, unit, price, stock,
                   low_stock_threshold,
                   CASE WHEN stock <= low_stock_threshold
                        THEN 1 ELSE 0 END AS low_stock
            FROM products
            WHERE business_id = ?
            ORDER BY name
        """, (DEFAULT_BUSINESS_ID,)).fetchall()

    return [dict(row) for row in rows]


@app.post("/api/inventory/stock")
def add_stock(req: StockRequest):

    with get_connection() as conn:

        product = conn.execute("""
            SELECT * FROM products
            WHERE business_id = ?
              AND (catalog_key = ? OR id = ?)
        """, (
            DEFAULT_BUSINESS_ID,
            req.product,
            req.product
        )).fetchone()

        if not product:
            raise HTTPException(
                status_code=404,
                detail="Product not found."
            )

        conn.execute("""
            UPDATE products
            SET stock = stock + ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (
            req.quantity,
            product["id"]
        ))

        conn.execute("""
            INSERT INTO stock_movements
            (business_id, product_id, movement_type, quantity, note)
            VALUES (?, ?, 'purchase', ?, ?)
        """, (
            DEFAULT_BUSINESS_ID,
            product["id"],
            req.quantity,
            req.note
        ))

        updated = conn.execute(
            "SELECT stock FROM products WHERE id = ?",
            (product["id"],)
        ).fetchone()

    return {
        "message": "Stock added successfully",
        "product": product["name"],
        "added_quantity": req.quantity,
        "current_stock": updated["stock"]
    }


# -----------------------------
# VOICE ORDER PARSING
# -----------------------------

@app.post("/api/parse")
def parse(req: ParseRequest):

    try:
        items = parse_transcript(req.transcript)

        return {
            "items": items,
            "total": round(
                sum(x["total"] for x in items),
                2
            )
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc)
        )


# -----------------------------
# CREATE ORDER
# -----------------------------

@app.post("/api/orders")
def create_order(req: OrderRequest):

    try:
        items = parse_transcript(req.transcript)

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc)
        )

    order_id = "DS-" + uuid.uuid4().hex[:6].upper()

    total = round(
        sum(item["total"] for item in items),
        2
    )

    try:

        with get_connection() as conn:

            # Check all stock levels before changing anything.
            for item in items:

                product = conn.execute("""
                    SELECT * FROM products
                    WHERE id = ? AND business_id = ?
                """, (
                    item["product_id"],
                    DEFAULT_BUSINESS_ID
                )).fetchone()

                if not product or product["stock"] < item["quantity"]:

                    available = product["stock"] if product else 0

                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Insufficient stock for {item['name']}. "
                            f"Available: {available} {item['unit']}."
                        )
                    )

            conn.execute("""
                INSERT INTO orders
                (id, business_id, customer, speaker_role,
                 transcript, total, status)
                VALUES (?, ?, ?, ?, ?, ?, 'Confirmed')
            """, (
                order_id,
                DEFAULT_BUSINESS_ID,
                req.customer.strip() or "Walk-in customer",
                req.speaker_role,
                req.transcript,
                total
            ))

            for item in items:

                conn.execute("""
                    INSERT INTO order_items
                    (order_id, product_id, quantity, unit, unit_price, total)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    order_id,
                    item["product_id"],
                    item["quantity"],
                    item["unit"],
                    item["unit_price"],
                    item["total"]
                ))

                conn.execute("""
                    UPDATE products
                    SET stock = stock - ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (
                    item["quantity"],
                    item["product_id"]
                ))

                conn.execute("""
                    INSERT INTO stock_movements
                    (business_id, product_id, movement_type, quantity, note)
                    VALUES (?, ?, 'sale', ?, ?)
                """, (
                    DEFAULT_BUSINESS_ID,
                    item["product_id"],
                    item["quantity"],
                    f"Order {order_id}"
                ))

    except HTTPException:
        raise

    return {
        "id": order_id,
        "customer": req.customer.strip() or "Walk-in customer",
        "created_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
        "transcript": req.transcript,
        "items": items,
        "total": total,
        "status": "Confirmed"
    }


# -----------------------------
# ORDER HISTORY
# -----------------------------

@app.get("/api/orders")
def list_orders():

    with get_connection() as conn:

        orders = conn.execute("""
            SELECT * FROM orders
            WHERE business_id = ?
            ORDER BY created_at DESC
            LIMIT 100
        """, (DEFAULT_BUSINESS_ID,)).fetchall()

        result = []

        for order in orders:

            items = conn.execute("""
                SELECT p.catalog_key AS product, p.name,
                       oi.quantity, oi.unit, oi.unit_price, oi.total
                FROM order_items oi
                JOIN products p ON p.id = oi.product_id
                WHERE oi.order_id = ?
            """, (order["id"],)).fetchall()

            result.append({
                "id": order["id"],
                "customer": order["customer"],
                "created_at": order["created_at"],
                "transcript": order["transcript"],
                "items": [dict(item) for item in items],
                "total": order["total"],
                "status": order["status"]
            })

    return result


# -----------------------------
# DASHBOARD
# -----------------------------

@app.get("/api/dashboard")
def dashboard():

    with get_connection() as conn:

        sales = conn.execute("""
            SELECT COALESCE(SUM(total), 0) AS total_sales,
                   COUNT(*) AS order_count
            FROM orders
            WHERE business_id = ? AND status = 'Confirmed'
        """, (DEFAULT_BUSINESS_ID,)).fetchone()

        low_stock = conn.execute("""
            SELECT COUNT(*) AS count
            FROM products
            WHERE business_id = ?
              AND stock <= low_stock_threshold
        """, (DEFAULT_BUSINESS_ID,)).fetchone()

    return {
        "total_sales": sales["total_sales"],
        "order_count": sales["order_count"],
        "low_stock_count": low_stock["count"]
    }


# -----------------------------
# STOCK MOVEMENT HISTORY
# -----------------------------

@app.get("/api/stock-movements")
def stock_movements():

    with get_connection() as conn:

        rows = conn.execute("""
            SELECT sm.id, p.name AS product, sm.movement_type,
                   sm.quantity, sm.note, sm.created_at
            FROM stock_movements sm
            JOIN products p ON p.id = sm.product_id
            WHERE sm.business_id = ?
            ORDER BY sm.id DESC
            LIMIT 100
        """, (DEFAULT_BUSINESS_ID,)).fetchall()

    return [dict(row) for row in rows]
