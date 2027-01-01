"""Uploading customers, typing one in, and the blocked list."""
import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import insert, select

from ..importer import MAX_BYTES, parse_file
from ..models import Block, Customer, Upload, audit
from ..work import add_block
from .common import current_user, database, iso, owned

router = APIRouter(prefix="/api")


def upload_info(item):
    return {"id": item.id, "filename": item.filename, "total": item.total, "valid": item.valid, "created_at": iso(item.created_at)}


def save_rows(db, user, filename, rows):
    entry = Upload(business_id=user.business_id, filename=filename, total=len(rows), valid=sum(not x["error"] for x in rows))
    db.add(entry)
    db.flush()
    db.execute(insert(Customer), [{"upload_id": entry.id, **row} for row in rows])
    audit(db, user.business_id, user.id, "add_customers", entry.id)
    db.commit()
    return upload_info(entry)


@router.get("/uploads")
def uploads(offset: int = 0, limit: int = 50, user=Depends(current_user), db=Depends(database)):
    return [upload_info(x) for x in db.scalars(
        select(Upload).where(Upload.business_id == user.business_id).order_by(Upload.created_at.desc(), Upload.id)
        .offset(max(0, offset)).limit(min(max(1, limit), 100)))]


@router.post("/uploads")
def upload(file: UploadFile = File(...), user=Depends(current_user), db=Depends(database)):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1][:180]
    try:
        rows = parse_file(filename, file.file.read(MAX_BYTES + 1))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return save_rows(db, user, filename, rows)


class TypedCustomer(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(max_length=120)
    reference: str = Field(default="", max_length=100)
    due_date: str = Field(default="", max_length=10)
    amount: str = Field(default="", max_length=30)
    currency: str = Field(default="", max_length=3)
    language: str = Field(default="en", max_length=2)


@router.post("/customers")
def typed_customer(data: TypedCustomer, user=Depends(current_user), db=Depends(database)):
    """Turn the form into a one-row CSV, so typed and uploaded customers pass exactly the same checks."""
    values = data.model_dump()
    text = io.StringIO(newline="")
    csv.writer(text).writerows([values.keys(), values.values()])
    rows = parse_file("typed.csv", text.getvalue().encode())
    if rows[0]["error"]:
        raise HTTPException(422, rows[0]["error"])
    return save_rows(db, user, "Typed: " + rows[0]["name"], rows)


@router.get("/uploads/{ident}")
def upload_detail(ident: str, user=Depends(current_user), db=Depends(database)):
    return upload_info(owned(db, Upload, ident, user.business_id))


@router.get("/uploads/{ident}/rows")
def upload_rows(ident: str, offset: int = 0, limit: int = 100, user=Depends(current_user), db=Depends(database)):
    owned(db, Upload, ident, user.business_id)
    # Rows with problems come first, because those are the ones to look at.
    items = db.scalars(select(Customer).where(Customer.upload_id == ident)
                       .order_by(Customer.error == "", Customer.row_number)
                       .offset(max(0, offset)).limit(min(max(1, limit), 200)))
    fields = ("row_number", "email", "name", "reference", "due_date", "amount", "currency", "language", "error")
    return [{field: getattr(x, field) for field in fields} for x in items]


class BlockInput(BaseModel):
    email: EmailStr


@router.get("/blocks")
def blocks(user=Depends(current_user), db=Depends(database)):
    return [{"email": x.email, "reason": x.reason} for x in db.scalars(
        select(Block).where(Block.business_id == user.business_id).order_by(Block.created_at.desc()).limit(200))]


@router.post("/blocks")
def block_address(data: BlockInput, user=Depends(current_user), db=Depends(database)):
    add_block(db, user.business_id, str(data.email).lower(), "manual")
    audit(db, user.business_id, user.id, "block_address")
    db.commit()
    return {"ok": True}
