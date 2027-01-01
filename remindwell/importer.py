"""Reading a customer file. Every row is kept, with a clear reason if it is wrong."""
import csv
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from email_validator import EmailNotValidError, validate_email
from openpyxl import load_workbook

MAX_BYTES = 4_300_000  # Vercel refuses requests above 4.5 MB
MAX_ROWS = 50_000
FIELDS = {"email", "name", "reference", "due_date", "amount", "currency", "language"}
# Other names people commonly give these columns.
ALIASES = {"email_address": "email", "e-mail": "email", "customer": "name", "customer_name": "name", "full_name": "name",
           "invoice": "reference", "invoice_number": "reference", "invoice_no": "reference", "appointment_number": "reference",
           "date": "due_date", "appointment_date": "due_date", "lang": "language"}
LANGUAGES = {"": "en", "english": "en", "urdu": "ur"}


def parse_file(filename, content):
    if len(content) > MAX_BYTES:
        raise ValueError("File exceeds the 4.3 MB limit. Split it, or remove columns that are not needed.")
    extension = filename.rsplit(".", 1)[-1].lower()
    if extension == "csv":
        try:
            encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            rows = list(csv.reader(io.StringIO(content.decode(encoding), newline="")))
        except (UnicodeError, csv.Error) as exc:
            raise ValueError("Use a UTF-8 or UTF-16 CSV file.") from exc
    elif extension == "xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(x.file_size for x in archive.infolist()) > 80 * 1024 * 1024:
                    raise ValueError("Expanded workbook is too large.")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
            sheet = workbook.active
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > 30:
                workbook.close()
                raise ValueError("Workbook exceeds 50,000 rows or 30 columns.")
            rows = []
            for row in sheet.iter_rows():
                if len(rows) > MAX_ROWS:
                    break
                rows.append(["=FORMULA" if cell.data_type == "f" else cell.value for cell in row])
            workbook.close()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Could not read this Excel workbook.") from exc
    else:
        raise ValueError("Upload a .csv or .xlsx file.")
    if not rows:
        raise ValueError("The file is empty.")
    if len(rows) > MAX_ROWS + 1:
        raise ValueError("The file exceeds 50,000 customer rows.")
    headers = [str(x or "").strip().lower().replace(" ", "_") for x in rows[0]]
    headers = [ALIASES.get(x, x) for x in headers]
    while headers and not headers[-1]:  # spreadsheets often leave empty columns at the end
        headers.pop()
    if len(headers) > 30 or len(set(headers)) != len(headers) or not {"email", "name"}.issubset(headers):
        raise ValueError("The header must contain unique email and name columns.")
    result, seen = [], set()
    for number, values in enumerate(rows[1:], 2):
        if not any(v is not None and str(v).strip() for v in values):
            continue
        raw = dict(zip(headers, values))
        item = {key: "" for key in FIELDS}
        errors = []
        for key in FIELDS:
            value = raw.get(key)
            if isinstance(value, (datetime, date)):
                value = value.strftime("%Y-%m-%d")
            item[key] = str(value if value is not None else "").strip()
            if item[key].startswith(("=", "+", "@", "\t")):
                errors.append(f"{key} contains a spreadsheet formula or unsafe value")
        try:
            item["email"] = validate_email(item["email"], check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            errors.append("invalid email")
        if not item["name"] or len(item["name"]) > 120 or any(c in item["name"] for c in "\r\n"):
            errors.append("name is required and must be at most 120 characters")
        if len(item["reference"]) > 100 or re.search(r"https?://|www\.|[\r\n]", item["reference"], re.I):
            errors.append("reference must be short text without links or line breaks")
        if item["due_date"]:
            try:
                item["due_date"] = date.fromisoformat(item["due_date"]).isoformat()
            except ValueError:
                errors.append("due_date must look like 2027-01-31 (year-month-day)")
        if item["amount"]:
            try:
                amount = Decimal(item["amount"])
                if not amount.is_finite() or amount < 0 or amount > 999999999 or amount.as_tuple().exponent < -2:
                    raise InvalidOperation
                item["amount"] = format(amount, ".2f")
            except InvalidOperation:
                errors.append("amount must be a nonnegative number with up to two decimals")
        item["currency"] = item["currency"].upper()
        if item["amount"] and not re.fullmatch(r"[A-Z]{3}", item["currency"]):
            errors.append("amount requires a three-letter currency")
        item["language"] = LANGUAGES.get(item["language"].lower(), item["language"].lower())
        if item["language"] not in {"en", "ur"}:
            errors.append("language must be en (English) or ur (Urdu)")
        if not item["reference"] and not item["due_date"]:
            errors.append("provide a reference or due_date to identify this reminder")
        key = (item["email"], item["reference"].casefold() or (item["name"].casefold(), item["due_date"]))
        if not errors and key in seen:
            errors.append("duplicate customer and reference in this file")
        if not errors:
            seen.add(key)
        # Invalid oversized values are never stored in bounded database columns.
        for field, limit in {"email": 254, "name": 120, "reference": 100, "due_date": 10,
                             "amount": 30, "currency": 3, "language": 2}.items():
            item[field] = item[field][:limit]
        result.append({**item, "row_number": number, "error": "; ".join(errors)})
    if not result:
        raise ValueError("The file contains no customer rows.")
    return result
