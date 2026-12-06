from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
import hmac

from aiogram import Bot
from aiogram.types import Update
from fastapi import FastAPI, Request, Depends, Form, Header, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
from .config import settings
from .db import Base, engine, get_db
from .models import Warehouse, Partner, Product, StockMovement, Payment, AuditLog
from .security import is_authenticated
from . import telegram_bot as telegram


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.telegram_bot_token:
        telegram.bot = Bot(token=settings.telegram_bot_token)
        if settings.web_app_url and settings.webhook_secret:
            await telegram.bot.set_webhook(
                url=settings.web_app_url.rstrip("/") + "/telegram/webhook",
                secret_token=settings.webhook_secret,
                allowed_updates=telegram.dp.resolve_used_update_types(),
            )
    try:
        yield
    finally:
        if telegram.bot is not None:
            await telegram.bot.session.close()
            telegram.bot = None


Base.metadata.create_all(bind=engine)
app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, https_only=settings.environment.lower() == "production", same_site="lax")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@app.get("/health")
def health():
    return {"status": "ok", "service": "tel-torg-web"}


@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    secret_token: str | None = Header(default=None, alias="X-Telegram-Bot-Api-Secret-Token"),
):
    if telegram.bot is None or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Telegram webhook is not configured")
    if not secret_token or not hmac.compare_digest(secret_token, settings.webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    update = Update.model_validate(await request.json(), context={"bot": telegram.bot})
    await telegram.dp.feed_update(telegram.bot, update)
    return {"ok": True}

def page(request, name, **context):
    return templates.TemplateResponse(request=request, name=name, context={"user": is_authenticated(request), **context})

def dec(value):
    try:
        d = Decimal(str(value))
        if not d.is_finite() or d <= 0: raise ValueError()
        return d
    except (InvalidOperation, ValueError):
        raise ValueError("Miqdor va summa noldan katta bo‘lishi kerak")

def stock_balance(db, product_id, warehouse_id):
    rows = db.query(StockMovement.movement_type, func.sum(StockMovement.quantity)).filter(
        StockMovement.product_id == product_id,
        StockMovement.warehouse_id == warehouse_id
    ).group_by(StockMovement.movement_type).all()
    plus = sum((v or 0) for t,v in rows if t in ("IN","TRANSFER_IN"))
    minus = sum((v or 0) for t,v in rows if t in ("OUT","TRANSFER_OUT"))
    return Decimal(plus) - Decimal(minus)

@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request):
        return RedirectResponse("/login", status_code=303)
    return page(request, "dashboard.html",
        warehouses=db.query(Warehouse).count(),
        products=db.query(Product).count(),
        partners=db.query(Partner).count(),
        movements=db.query(StockMovement).order_by(StockMovement.created_at.desc()).limit(8).all())

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return page(request, "login.html", error=None)

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    import hmac
    if hmac.compare_digest(username, settings.admin_username) and hmac.compare_digest(password, settings.admin_password):
        request.session["user"] = username
        return RedirectResponse("/", status_code=303)
    return page(request, "login.html", error="Login yoki parol noto‘g‘ri")

@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)

@app.get("/warehouses", response_class=HTMLResponse)
def warehouses_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    items = db.query(Warehouse).order_by(Warehouse.id.desc()).all()
    return page(request, "warehouses.html", items=items)

@app.post("/warehouses")
def add_warehouse(request: Request, name: str = Form(...), location: str = Form(""), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    if name.strip() and not db.query(Warehouse).filter_by(name=name.strip()).first():
        db.add(Warehouse(name=name.strip(), location=location.strip()))
        db.add(AuditLog(action="warehouse_created", details=name.strip()))
        db.commit()
    return RedirectResponse("/warehouses", status_code=303)

@app.get("/partners", response_class=HTMLResponse)
def partners_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    return page(request, "partners.html", items=db.query(Partner).order_by(Partner.id.desc()).all())

@app.post("/partners")
def add_partner(request: Request, name: str = Form(...), phone: str = Form(""), telegram_chat_id: str = Form(""), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    db.add(Partner(name=name.strip(), phone=phone.strip(), telegram_chat_id=telegram_chat_id.strip()))
    db.add(AuditLog(action="partner_created", details=name.strip()))
    db.commit()
    return RedirectResponse("/partners", status_code=303)

@app.get("/products", response_class=HTMLResponse)
def products_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    items = db.query(Product).order_by(Product.id.desc()).all()
    return page(request, "products.html", items=items)

@app.post("/products")
def add_product(request: Request, sku: str = Form(...), name: str = Form(...), unit: str = Form("dona"), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    if not db.query(Product).filter_by(sku=sku.strip()).first():
        db.add(Product(sku=sku.strip(), name=name.strip(), unit=unit.strip()))
        db.add(AuditLog(action="product_created", details=f"{sku}: {name}"))
        db.commit()
    return RedirectResponse("/products", status_code=303)

@app.get("/movements", response_class=HTMLResponse)
def movements_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    return page(request, "movements.html",
        products=db.query(Product).all(), warehouses=db.query(Warehouse).all(),
        partners=db.query(Partner).all(),
        items=db.query(StockMovement).order_by(StockMovement.created_at.desc()).limit(100).all())

@app.post("/movements")
def add_movement(request: Request, product_id: int = Form(...), warehouse_id: int = Form(...),
                 movement_type: str = Form(...), quantity: str = Form(...), unit_price: str = Form("0"),
                 currency: str = Form("UZS"), partner_id: str = Form(""), note: str = Form(""),
                 db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    try:
        qty = dec(quantity)
        price = Decimal(unit_price or "0")
        if price < 0: raise ValueError()
        if movement_type not in ("IN", "OUT"): raise ValueError()
        if currency not in ("UZS", "USD", "RUB"): raise ValueError()
        if movement_type == "OUT" and stock_balance(db, product_id, warehouse_id) < qty:
            return RedirectResponse("/movements?error=stock", status_code=303)
        p_id = int(partner_id) if partner_id else None
        db.add(StockMovement(product_id=product_id, warehouse_id=warehouse_id,
            partner_id=p_id, movement_type=movement_type, quantity=qty,
            unit_price=price, currency=currency, note=note.strip()))
        db.add(AuditLog(action="stock_"+movement_type.lower(), details=f"product={product_id}, qty={qty}, warehouse={warehouse_id}"))
        db.commit()
    except Exception:
        db.rollback()
        return RedirectResponse("/movements?error=invalid", status_code=303)
    return RedirectResponse("/movements", status_code=303)

@app.get("/stock", response_class=HTMLResponse)
def stock_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    rows = []
    for w in db.query(Warehouse).all():
        for p in db.query(Product).all():
            qty = stock_balance(db, p.id, w.id)
            if qty:
                rows.append({"warehouse": w.name, "product": p.name, "sku": p.sku, "qty": qty, "unit": p.unit})
    return page(request, "stock.html", rows=rows)

@app.get("/payments", response_class=HTMLResponse)
def payments_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    return page(request, "payments.html", partners=db.query(Partner).all(),
        items=db.query(Payment).order_by(Payment.created_at.desc()).limit(100).all())

@app.post("/payments")
def add_payment(request: Request, partner_id: int = Form(...), direction: str = Form(...),
                 amount: str = Form(...), currency: str = Form(...), note: str = Form(""),
                 db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    try:
        amt = dec(amount)
        if direction not in ("TO_PARTNER", "FROM_PARTNER") or currency not in ("UZS", "USD", "RUB"): raise ValueError()
        db.add(Payment(partner_id=partner_id, direction=direction, amount=amt, currency=currency, note=note.strip()))
        db.add(AuditLog(action="payment_created", details=f"partner={partner_id}, amount={amt} {currency}, direction={direction}"))
        db.commit()
    except Exception:
        db.rollback()
    return RedirectResponse("/payments", status_code=303)

@app.get("/partners/{partner_id}/balance", response_class=HTMLResponse)
def partner_balance(request: Request, partner_id: int, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    partner = db.get(Partner, partner_id)
    if not partner: return RedirectResponse("/partners", status_code=303)
    # Positive balance means we owe partner; negative means partner owes us.
    balances = {"USD": Decimal("0"), "UZS": Decimal("0"), "RUB": Decimal("0")}
    # IN: goods received from partner (we owe them); OUT: goods delivered to partner (they owe us).
    for m in db.query(StockMovement).filter(StockMovement.partner_id == partner_id,
            StockMovement.movement_type.in_(("IN", "OUT"))).all():
        if m.currency in balances:
            value = m.quantity * m.unit_price
            balances[m.currency] += value if m.movement_type == "IN" else -value
    for pay in db.query(Payment).filter_by(partner_id=partner_id).all():
        if pay.direction == "TO_PARTNER": balances[pay.currency] -= pay.amount
        else: balances[pay.currency] += pay.amount
    return page(request, "balance.html", partner=partner, balances=balances)

@app.get("/transfers", response_class=HTMLResponse)
def transfers_page(request: Request, db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    return page(request, "transfers.html", products=db.query(Product).all(), warehouses=db.query(Warehouse).all())

@app.post("/transfers")
def transfer(request: Request, product_id: int = Form(...), from_warehouse: int = Form(...),
             to_warehouse: int = Form(...), quantity: str = Form(...), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    try:
        qty = dec(quantity)
        if from_warehouse == to_warehouse or stock_balance(db, product_id, from_warehouse) < qty: raise ValueError()
        db.add(StockMovement(product_id=product_id, warehouse_id=from_warehouse, movement_type="TRANSFER_OUT", quantity=qty))
        db.add(StockMovement(product_id=product_id, warehouse_id=to_warehouse, movement_type="TRANSFER_IN", quantity=qty))
        db.add(AuditLog(action="stock_transfer", details=f"product={product_id}, qty={qty}, {from_warehouse}->{to_warehouse}"))
        db.commit()
    except Exception:
        db.rollback()
    return RedirectResponse("/transfers", status_code=303)
