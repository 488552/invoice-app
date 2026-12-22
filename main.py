import base64
import hashlib
import json
import secrets
import uuid
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import db
from checks import validate
from config import APP_PASSWORD, APP_USER, ENABLE_DOCS, now_cst
from ocr import recognize_invoice

app = FastAPI(
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_SUFFIX = {".jpg", ".jpeg", ".png", ".bmp"}
MAX_BYTES = 6 * 1024 * 1024

db.init_db()

app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

PUBLIC_PATHS = {"/health"}

if not APP_PASSWORD:
    print("[警告] 未设置 APP_PASSWORD：服务对所有人开放，仅适合本机或局域网测试")


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """HTTP Basic 认证：浏览器会自己弹窗，不需要写登录页。"""
    if not APP_PASSWORD or request.url.path in PUBLIC_PATHS:
        return await call_next(request)

    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8")
        except Exception:
            raw = ""
        user, _, password = raw.partition(":")
        if secrets.compare_digest(user, APP_USER) and secrets.compare_digest(password, APP_PASSWORD):
            return await call_next(request)

    return Response(
        status_code=401,
        content="需要登录",
        headers={"WWW-Authenticate": 'Basic realm="invoice"'},
    )


def row_to_invoice(row: dict) -> dict:
    """数据库行 -> 给前端看的结构（金额从"分"还原成"元"）"""
    return {
        "id": row["id"],
        "file_name": row["file_name"],
        "invoice_num": row["invoice_num"],
        "invoice_date": row["invoice_date"],
        "invoice_type": row["invoice_type"],
        "invoice_tag": row["invoice_tag"],
        "seller_name": row["seller_name"],
        "buyer_name": row["buyer_name"],
        "buyer_tax_num": row["buyer_tax_num"],
        "total_yuan": round((row["total_cents"] or 0) / 100, 2),
        "tax_yuan": round((row["tax_cents"] or 0) / 100, 2),
        "status": row["status"],
        "warnings": json.loads(row["warnings"] or "[]"),
        "created_at": row["created_at"],
    }


@app.get("/")
def read_root():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/invoices")
def get_invoices(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {
        "total": db.count_invoices(),
        "limit": limit,
        "offset": offset,
        "items": [row_to_invoice(row) for row in db.list_invoices(limit=limit, offset=offset)],
    }


@app.get("/stats")
def get_stats():
    return db.stats(now_cst().strftime("%Y-%m"))


XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _build_export():
    rows = db.rows_for_export()

    wb = Workbook()
    ws = wb.active
    ws.title = "报销单"

    headers = ["序号", "开票日期", "销售方", "发票号码", "发票类型", "金额(元)", "税额(元)", "状态", "备注"]
    ws.append(headers)

    for index, row in enumerate(rows, 1):
        notes = json.loads(row["warnings"] or "[]")
        ws.append([
            index,
            row["invoice_date"] or "",
            row["seller_name"] or "",
            row["invoice_num"] or "",
            row["invoice_type"] or "",
            (row["total_cents"] or 0) / 100,
            (row["tax_cents"] or 0) / 100,
            "需复核" if row["status"] == "warn" else "正常",
            "；".join(notes),
        ])

    if rows:
        total_row = ws.max_row + 1
        ws.cell(row=total_row, column=5, value="合计")
        ws.cell(row=total_row, column=6,
                value=sum((r["total_cents"] or 0) for r in rows) / 100)
        ws.cell(row=total_row, column=7,
                value=sum((r["tax_cents"] or 0) for r in rows) / 100)
        for col in (5, 6, 7):
            ws.cell(row=total_row, column=col).font = Font(bold=True)

    header_fill = PatternFill("solid", fgColor="0F172A")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"

    for i, width in enumerate([6, 13, 30, 24, 20, 12, 11, 10, 44], 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=6).number_format = "#,##0.00"
        ws.cell(row=r, column=7).number_format = "#,##0.00"

    buffer = BytesIO()
    wb.save(buffer)

    filename = "invoices_" + now_cst().date().isoformat() + ".xlsx"
    return buffer.getvalue(), filename


# 浏览器在下载前可能先发 HEAD，GET 路由默认不响应 HEAD 会返回 405
@app.api_route("/export.xlsx", methods=["GET", "HEAD"])
def export_xlsx(request: Request):
    content, filename = _build_export()
    headers = {"Content-Disposition": 'attachment; filename="' + filename + '"'}

    if request.method == "HEAD":
        return Response(status_code=200, media_type=XLSX_MEDIA_TYPE, headers=headers)

    return Response(content=content, media_type=XLSX_MEDIA_TYPE, headers=headers)


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIX:
        raise HTTPException(status_code=400, detail=f"不支持的格式：{suffix or '(无扩展名)'}")

    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="文件超过 6MB，请压缩后再传")

    file_hash = hashlib.sha256(data).hexdigest()
    existing = db.find_by_hash(file_hash)

    # 分支 1：已经成功识别过 -> 直接返回，不存文件、不调百度
    if existing and existing["status"] in ("ok", "warn"):
        return {
            "ok": True,
            "duplicated": True,
            "saved_as": existing["file_name"],
            "invoice": row_to_invoice(existing),
        }

    # 分支 2/3：新文件，或之前失败过（文件已在磁盘上）
    if existing:
        name = existing["file_name"]
        saved_path = UPLOAD_DIR / name
    else:
        name = f"{uuid.uuid4().hex}{suffix}"
        saved_path = UPLOAD_DIR / name
        saved_path.write_bytes(data)

    try:
        result = recognize_invoice(saved_path)
        fields = result["words_result"]
    except Exception as exc:
        db.save_failed(file_hash, name, len(data), exc)
        return JSONResponse(
            status_code=502,
            content={"ok": False, "saved_as": name, "error": str(exc)},
        )

    warns = validate(fields)
    db.save_ok(
        file_hash,
        name,
        len(data),
        fields,
        json.dumps(result, ensure_ascii=False),
        str(result.get("log_id", "")),
        warnings=json.dumps(warns, ensure_ascii=False),
        status="warn" if warns else "ok",
    )

    row = db.find_by_hash(file_hash)
    return {
        "ok": True,
        "duplicated": False,
        "saved_as": name,
        "invoice": row_to_invoice(row),
    }

