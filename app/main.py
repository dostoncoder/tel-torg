from decimal import Decimal, InvalidOperation
import hashlib, hmac, json, secrets, os, urllib.request, urllib.error
from fastapi import FastAPI, Request, Depends, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
from .config import settings
from .db import Base, engine, get_db
from .models import Warehouse, Partner, PartnerAccount, Product, StockMovement, Payment, AuditLog
from .security import is_authenticated
from .devsms import send_incoming_stock_sms

Base.metadata.create_all(bind=engine)
app = FastAPI(title=settings.app_name)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, https_only=False, same_site="lax")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

def page(request, name, **context):
    return templates.TemplateResponse(request=request, name=name, context={"user": is_authenticated(request), **context})

def dec(value):
    try:
        d = Decimal(str(value))
        if not d.is_finite() or d <= 0: raise ValueError()
        return d
    except (InvalidOperation, ValueError):
        raise ValueError("Miqdor va summa noldan katta bo‘lishi kerak")

def hash_partner_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 260000).hex()
    return salt + "$" + digest

def verify_partner_password(password, stored):
    try:
        salt, expected = stored.split("$", 1)
        actual = hash_partner_password(password, salt).split("$", 1)[1]
        return hmac.compare_digest(actual, expected)
    except (ValueError, AttributeError):
        return False

def partner_balances(db, partner_id):
    balances = {"USD": Decimal("0"), "UZS": Decimal("0"), "RUB": Decimal("0")}
    for movement in db.query(StockMovement).filter(
        StockMovement.partner_id == partner_id,
        StockMovement.movement_type.in_(("IN", "OUT"))
    ).all():
        if movement.currency in balances:
            value = movement.quantity * movement.unit_price
            balances[movement.currency] += value if movement.movement_type == "IN" else -value
    for payment in db.query(Payment).filter_by(partner_id=partner_id).all():
        if payment.currency in balances:
            balances[payment.currency] += -payment.amount if payment.direction == "TO_PARTNER" else payment.amount
    return balances

def telegram_send(chat_id, message):
    if not settings.telegram_bot_token or not str(chat_id).strip():
        return False
    payload = json.dumps({"chat_id": str(chat_id).strip(), "text": message, "parse_mode": "HTML"}).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
        data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return bool(json.loads(response.read().decode("utf-8")).get("ok"))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False


def send_partner_telegram(partner, movement):
    if not partner.telegram_chat_id.strip():
        return False
    direction = "KIRIM" if movement.movement_type == "IN" else "CHIQIM"
    message = (
        f"<b>📦 MAHSULOT {direction} QILINDI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🤝 <b>Hamkor:</b> {partner.name}\n"
        f"📱 <b>Mahsulot:</b> {movement.product.name}\n"
        f"📊 <b>Miqdori:</b> {movement.quantity} {movement.product.unit}\n"
        f"💰 <b>Birlik narxi:</b> {movement.unit_price:,.2f} {movement.currency}\n"
        f"🏬 <b>Ombor:</b> {movement.warehouse.name}\n"
        f"📅 <b>Sana:</b> {movement.created_at.strftime('%d.%m.%Y')}\n"
        f"🕒 <b>Vaqt:</b> {movement.created_at.strftime('%H:%M')}"
    )
    return telegram_send(partner.telegram_chat_id, message)


def notify_admins_telegram(message):
    admin_ids = [x.strip() for x in os.getenv("ADMIN_TELEGRAM_IDS", "").split(",") if x.strip()]
    results = [telegram_send(chat_id, message) for chat_id in admin_ids]
    return all(results) if results else False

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

@app.get("/partner/login", response_class=HTMLResponse)
def partner_login_page(request: Request):
    return page(request, "partner_login.html", error=None)

@app.post("/partner/login")
def partner_login(request: Request, username: str = Form(...), password: str = Form(...),
                  db: Session = Depends(get_db)):
    account = db.query(PartnerAccount).filter_by(username=username.strip()).first()
    if account and verify_partner_password(password, account.password_hash):
        request.session.clear()
        request.session["partner_id"] = account.partner_id
        return RedirectResponse("/partner", status_code=303)
    return page(request, "partner_login.html", error="Login yoki parol noto‘g‘ri")

@app.get("/partner/logout")
def partner_logout(request: Request):
    request.session.clear()
    return RedirectResponse("/partner/login", status_code=303)

@app.get("/partner", response_class=HTMLResponse)
def partner_portal(request: Request, db: Session = Depends(get_db)):
    partner_id = request.session.get("partner_id")
    if not partner_id:
        return RedirectResponse("/partner/login", status_code=303)
    partner = db.get(Partner, partner_id)
    if not partner:
        request.session.clear()
        return RedirectResponse("/partner/login", status_code=303)
    movements = db.query(StockMovement).filter_by(partner_id=partner_id).order_by(
        StockMovement.created_at.desc()).limit(100).all()
    payments = db.query(Payment).filter_by(partner_id=partner_id).order_by(
        Payment.created_at.desc()).limit(100).all()
    return page(request, "partner_portal.html", partner=partner, movements=movements,
                payments=payments, balances=partner_balances(db, partner_id))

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
    accounts = {x.partner_id: x for x in db.query(PartnerAccount).all()}
    return page(request, "partners.html", items=db.query(Partner).order_by(Partner.id.desc()).all(), accounts=accounts)

@app.post("/partners")
def add_partner(request: Request, name: str = Form(...), phone: str = Form(""),
                telegram_chat_id: str = Form(""), account_username: str = Form(""),
                account_password: str = Form(""), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    username, password = account_username.strip(), account_password
    if bool(username) != bool(password) or (username and len(password) < 10):
        return RedirectResponse("/partners?error=account", status_code=303)
    if username and db.query(PartnerAccount).filter_by(username=username).first():
        return RedirectResponse("/partners?error=username", status_code=303)
    try:
        partner = Partner(name=name.strip(), phone=phone.strip(), telegram_chat_id=telegram_chat_id.strip())
        db.add(partner)
        db.flush()
        if username:
            db.add(PartnerAccount(partner_id=partner.id, username=username, password_hash=hash_partner_password(password)))
        db.add(AuditLog(action="partner_created", details=name.strip()))
        db.commit()
    except Exception:
        db.rollback()
        return RedirectResponse("/partners?error=save", status_code=303)
    return RedirectResponse("/partners", status_code=303)

@app.post("/partners/{partner_id}/account")
def create_partner_account(request: Request, partner_id: int, account_username: str = Form(...),
                           account_password: str = Form(...), db: Session = Depends(get_db)):
    if not is_authenticated(request): return RedirectResponse("/login", status_code=303)
    username = account_username.strip()
    if len(username) < 3 or len(account_password) < 10:
        return RedirectResponse("/partners?error=account", status_code=303)
    if not db.get(Partner, partner_id) or db.query(PartnerAccount).filter(
        (PartnerAccount.username == username) | (PartnerAccount.partner_id == partner_id)
    ).first():
        return RedirectResponse("/partners?error=username", status_code=303)
    db.add(PartnerAccount(partner_id=partner_id, username=username,
                          password_hash=hash_partner_password(account_password)))
    db.add(AuditLog(action="partner_account_created", details=f"partner={partner_id}"))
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
        movement = StockMovement(product_id=product_id, warehouse_id=warehouse_id,
            partner_id=p_id, movement_type=movement_type, quantity=qty,
            unit_price=price, currency=currency, note=note.strip())
        db.add(movement)
        db.add(AuditLog(action="stock_"+movement_type.lower(), details=f"product={product_id}, qty={qty}, warehouse={warehouse_id}"))
        db.commit()
        if p_id:
            partner = db.get(Partner, p_id)
            if partner:
                send_partner_telegram(partner, movement)
                if movement_type == "IN":
                    send_incoming_stock_sms(partner, movement)
        direction_label = "KIRIM" if movement_type == "IN" else "CHIQIM"
        notify_admins_telegram(
            f"<b>📦 MAHSULOT {direction_label} QILINDI</b>\n"
            f"Mahsulot: {movement.product.name}\n"
            f"Miqdor: {movement.quantity} {movement.product.unit}\n"
            f"Hamkor: {db.get(Partner, p_id).name if p_id and db.get(Partner, p_id) else '-'}\n"
            f"Ombor: {movement.warehouse.name}\n"
            f"Vaqt: {movement.created_at.strftime('%d.%m.%Y %H:%M')}"
        )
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
    balances = partner_balances(db, partner_id)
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
