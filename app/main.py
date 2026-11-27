import os, secrets, hashlib, hmac, json, time, io, csv
from urllib.parse import parse_qs
from datetime import datetime, timezone, timedelta, date
from contextlib import contextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Query, Request
from fastapi.responses import FileResponse, StreamingResponse, Response, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from openpyxl import load_workbook, Workbook
from core import password_hash, verify_password, as_base, available_units

app = FastAPI(
    title="Inventory V5.1 Development",
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)
DB_CONFIG={
    'host':os.environ.get('DB_HOST','db'),
    'dbname':os.environ.get('DB_NAME','inventory_dev'),
    'user':os.environ.get('DB_USER','inventory'),
    'password':os.environ.get('DB_PASSWORD',''),
}

# ===== RAILWAY STAGING ACCESS GATE =====

STAGING_MODE = os.environ.get("STAGING_MODE", "0") == "1"
STAGING_GATE_PASSWORD = os.environ.get("STAGING_GATE_PASSWORD", "")

GATE_COOKIE = "inventory_staging_access"
GATE_SESSION_SECONDS = 8 * 60 * 60

_gate_attempts = {}

def _gate_signature(expires):
    return hmac.new(
        STAGING_GATE_PASSWORD.encode("utf-8"),
        str(expires).encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

def _gate_valid(cookie):
    if not cookie or "." not in cookie:
        return False

    try:
        expires_text, signature = cookie.split(".", 1)
        expires = int(expires_text)

        if expires <= int(time.time()):
            return False

        expected = _gate_signature(expires)
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False

def _gate_login_page(message=""):
    error_html = (
        '<p style="color:#b91c1c">Password salah atau akses ditolak.</p>'
        if message else ""
    )

    html = """
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Inventory V5.0 - Staging Access</title>
    </head>
    <body style="font-family:Arial;background:#f1f5f9;
                 display:grid;place-items:center;min-height:90vh">
        <main style="background:white;padding:30px;
                     border-radius:12px;max-width:360px;width:85%">
            <h2>Inventory V5.0</h2>
            <p>Railway Staging - Akses Terbatas</p>
            ERROR_PLACEHOLDER
            <form method="post" action="/__staging_login">
                <input type="password" name="password"
                       placeholder="Password Staging"
                       autocomplete="current-password" required
                       style="padding:12px;width:90%">
                <button type="submit"
                        style="margin-top:15px;padding:12px;
                               width:100%;cursor:pointer">
                    Masuk ke Staging
                </button>
            </form>
        </main>
    </body>
    </html>
    """
    return HTMLResponse(
        html.replace("ERROR_PLACEHOLDER", error_html),
        headers={"Cache-Control": "no-store"}
    )

@app.middleware("http")
async def staging_access_gate(request: Request, call_next):
    if not STAGING_MODE:
        return await call_next(request)

    # Jangan izinkan akses jika password belum dikonfigurasi.
    if not STAGING_GATE_PASSWORD:
        return Response(
            "Staging gate belum dikonfigurasi",
            status_code=503
        )

    # Railway menggunakan endpoint ini untuk healthcheck.
    if request.url.path == "/api/health":
        return await call_next(request)

    # Pengguna yang sudah memiliki sesi Staging valid.
    cookie = request.cookies.get(GATE_COOKIE)
    if _gate_valid(cookie):
        return await call_next(request)

    if (
        request.url.path == "/__staging_login"
        and request.method == "POST"
    ):
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()

        attempts = [
            t for t in _gate_attempts.get(ip, [])
            if now - t < 300
        ]

        if len(attempts) >= 10:
            return Response(
                "Terlalu banyak percobaan. Coba lagi nanti.",
                status_code=429
            )

        body = await request.body()
        if len(body) > 4096:
            return Response("Request terlalu besar", status_code=413)

        form = parse_qs(body.decode("utf-8", errors="replace"))
        supplied = form.get("password", [""])[0]

        if hmac.compare_digest(
            supplied.encode("utf-8"),
            STAGING_GATE_PASSWORD.encode("utf-8")
        ):
            _gate_attempts.pop(ip, None)

            expires = int(time.time()) + GATE_SESSION_SECONDS
            token = str(expires) + "." + _gate_signature(expires)

            response = RedirectResponse("/", status_code=303)
            response.set_cookie(
                key=GATE_COOKIE,
                value=token,
                max_age=GATE_SESSION_SECONDS,
                httponly=True,
                secure=True,
                samesite="strict",
                path="/"
            )
            return response

        attempts.append(now)
        _gate_attempts[ip] = attempts
        return _gate_login_page("invalid")

    if request.url.path == "/__staging_login":
        if request.method == "GET":
            return _gate_login_page()
        return Response("Method not allowed", status_code=405)

    if request.url.path.startswith("/api/"):
        return Response(
            "Akses Staging diperlukan",
            status_code=401
        )

    return _gate_login_page()

# ===== END STAGING ACCESS GATE =====

@contextmanager
def database():
    with psycopg.connect(**DB_CONFIG,row_factory=dict_row,connect_timeout=5) as c:
        with c.transaction(): yield c

def fail(message,status=400):raise HTTPException(status_code=status,detail=message)
def actor(auth: Optional[str]):
    if not auth or not auth.startswith('Bearer '):fail('Login diperlukan',401)
    token=auth[7:].strip()
    if len(token)!=64:fail('Sesi tidak valid',401)
    with database() as c:
        row=c.execute('''SELECT u.id,u.username,u.role FROM sessions s JOIN users u ON s.user_id=u.id
            WHERE s.token_hash=%s AND s.expires_at>NOW() AND u.active=TRUE''',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    if not row:fail('Sesi berakhir; login ulang',401)
    return row

def ensure_role(user,allowed=('Developer','Admin')):
    if user['role'] not in allowed:fail('Tidak memiliki hak akses',403)

def audit(c,user,action,details):
    c.execute('INSERT INTO audit_logs(actor_id,action,details) VALUES(%s,%s,%s)',(user['id'],action,Jsonb(details)))

def get_item(c,item_id,lock=False):
    r=c.execute('SELECT * FROM items WHERE id=%s AND active=TRUE'+(' FOR UPDATE' if lock else ''),(item_id,)).fetchone()
    if not r:fail('Barang tidak ditemukan',404)
    return r

def item_public(r):
    z=dict(r); z['units']=available_units(z)
    return z

@app.on_event('startup')
def init_admin():
    uname=os.environ.get('ADMIN_USERNAME','developer').strip()
    pwd=os.environ.get('ADMIN_PASSWORD','')
    if len(pwd)<10:raise RuntimeError('ADMIN_PASSWORD harus minimal 10 karakter')
    with database() as c:
        exists=c.execute('SELECT id FROM users LIMIT 1').fetchone()
        if not exists:c.execute('INSERT INTO users(username,password_hash,role) VALUES(%s,%s,%s)',(uname,password_hash(pwd),'Developer'))

class Login(BaseModel):username:str;password:str
@app.post('/api/login')
def login(d:Login):
    with database() as c:
        u=c.execute('SELECT * FROM users WHERE username=%s AND active=TRUE',(d.username.strip(),)).fetchone()
        if not u or not verify_password(d.password,u['password_hash']):fail('Username atau password salah',401)
        token=secrets.token_hex(32)
        c.execute('INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(%s,%s,%s)',(hashlib.sha256(token.encode()).hexdigest(),u['id'],datetime.now(timezone.utc)+timedelta(hours=12)))
    return {'token':token,'user':{'id':u['id'],'username':u['username'],'role':u['role']}}
@app.post('/api/logout')
def logout(authorization:Optional[str]=Header(None)):
    a=actor(authorization)
    with database() as c:c.execute('DELETE FROM sessions WHERE user_id=%s AND token_hash=%s',(a['id'],hashlib.sha256(authorization[7:].encode()).hexdigest()))
    return {'ok':True}
@app.get('/api/me')
def me(authorization:Optional[str]=Header(None)):return actor(authorization)
@app.get('/api/health')
def health():
    with database() as c:c.execute('SELECT 1')
    return {'ok':True,'service':'Inventory V5 DEV'}

class ItemIn(BaseModel):
    code:str=Field(min_length=1,max_length=60)
    name:str=Field(min_length=1,max_length=200)
    base_unit:str='Pcs';display_unit:str='Pcs'
    pack_name:Optional[str]=None; pack_qty:Optional[int]=Field(default=None,gt=0)
    box_name:Optional[str]=None; box_packs:Optional[int]=Field(default=None,gt=0)
    category_id:Optional[int]=None

def validate_units(d):
    if bool(d.pack_name)!=bool(d.pack_qty):fail('Nama pack dan isi pack harus diisi bersama')
    if bool(d.box_name)!=bool(d.box_packs):fail('Nama box dan jumlah pack/box harus diisi bersama')
    if d.box_name and not d.pack_name:fail('Konversi box membutuhkan pengaturan pack')
    units=[x for x in [d.base_unit,d.pack_name,d.box_name] if x]
    if len(units)!=len(set(units)):fail('Nama satuan tidak boleh sama')
    if d.display_unit not in units:fail('Satuan utama harus termasuk satuan yang tersedia')

@app.get('/api/items')
def items(search:str='',limit:int=Query(100,ge=1,le=500),authorization:Optional[str]=Header(None)):
    actor(authorization)
    with database() as c:
        rows=c.execute('SELECT * FROM items WHERE active=TRUE AND (code ILIKE %s OR name ILIKE %s) ORDER BY name LIMIT %s',('%'+search+'%','%'+search+'%',limit)).fetchall()
    return [item_public(r) for r in rows]
@app.post('/api/items')
def add_item(d:ItemIn,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u,('Developer','Admin','Operator'));validate_units(d)
    try:
        with database() as c:
            row=c.execute('''INSERT INTO items(code,name,base_unit,display_unit,pack_name,pack_qty,box_name,box_packs,category_id)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',(d.code.strip(),d.name.strip(),d.base_unit,d.display_unit,d.pack_name,d.pack_qty,d.box_name,d.box_packs,d.category_id)).fetchone()
            audit(c,u,'item.create',{'code':row['code']})
    except psycopg.errors.UniqueViolation:fail('Kode barang sudah ada',409)
    return item_public(row)
@app.patch('/api/items/{item_id}')
def edit_item(item_id:int,d:ItemIn,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u);validate_units(d)
    with database() as c:
        old=get_item(c,item_id,lock=True)
        old_conversion=tuple(old[k] for k in ['base_unit','pack_name','pack_qty','box_name','box_packs'])
        new_conversion=(d.base_unit,d.pack_name,d.pack_qty,d.box_name,d.box_packs)
        if old_conversion!=new_conversion and (old['stock_base']!=0 or c.execute('SELECT 1 FROM movements WHERE item_id=%s LIMIT 1',(item_id,)).fetchone()):
            fail('Konversi barang dengan stok/riwayat belum boleh diubah langsung. Gunakan prosedur migrasi terkontrol.',409)
        try:
            row=c.execute('''UPDATE items SET code=%s,name=%s,base_unit=%s,display_unit=%s,pack_name=%s,pack_qty=%s,box_name=%s,box_packs=%s,category_id=%s
                WHERE id=%s RETURNING *''',(d.code,d.name,d.base_unit,d.display_unit,d.pack_name,d.pack_qty,d.box_name,d.box_packs,d.category_id,item_id)).fetchone()
        except psycopg.errors.UniqueViolation:fail('Kode barang sudah digunakan',409)
        audit(c,u,'item.update',{'item_id':item_id})
    return item_public(row)

class MovementIn(BaseModel):
    request_key:str=Field(min_length=8,max_length=100)
    item_id:int;direction:str;qty:int=Field(gt=0);unit:str
    note:str='';supplier_id:Optional[int]=None;team_id:Optional[int]=None;wishlist_id:Optional[int]=None
    responsible_member_id:Optional[int]=None;receiver_member_id:Optional[int]=None

def insert_movement(c,u,d:MovementIn,skip_approval=False):
    existing=c.execute('SELECT id,qty_base FROM movements WHERE request_key=%s',(d.request_key,)).fetchone()
    if existing:return {'id':existing['id'],'qty_base':existing['qty_base'],'duplicate':True}
    if d.direction not in ('in','out'):fail('Arah transaksi tidak valid')
    item=get_item(c,d.item_id,lock=True)
    # Periksa ulang setelah lock untuk request paralel dengan idempotency key yang sama.
    existing=c.execute('SELECT id,qty_base FROM movements WHERE request_key=%s',(d.request_key,)).fetchone()
    if existing:return {'id':existing['id'],'qty_base':existing['qty_base'],'duplicate':True}
    base_qty=as_base(d.qty,d.unit,item)
    if d.direction=='out' and item['approval_threshold_base'] is not None and base_qty>=item['approval_threshold_base'] and not skip_approval:
        fail('Jumlah membutuhkan persetujuan Admin. Gunakan Permintaan Barang Keluar.',409)
    if d.team_id is not None and not c.execute('SELECT 1 FROM teams WHERE id=%s',(d.team_id,)).fetchone():
        fail('Divisi tidak ditemukan',404)
    # Penanggung jawab berasal dari Supplier; penerima berasal dari anggota Divisi.
    # responsible_member_id lama tetap didefinisikan supaya data historis kompatibel,
    # namun transaksi baru tidak lagi dapat memakai anggota sebagai penanggung jawab.
    if d.responsible_member_id is not None:
        fail('Penanggung Jawab harus dipilih dari Supplier, bukan Anggota Divisi',400)
    responsible_name=''
    if d.supplier_id is not None:
        supplier=c.execute('SELECT name FROM suppliers WHERE id=%s',(d.supplier_id,)).fetchone()
        if not supplier:fail('Supplier tidak ditemukan',404)
        responsible_name=supplier['name']
    receiver_name=''
    if d.receiver_member_id is not None:
        if d.team_id is None:fail('Pilih Divisi untuk Penerima Barang')
        member=c.execute('SELECT name FROM team_members WHERE id=%s AND team_id=%s AND active=TRUE',
                         (d.receiver_member_id,d.team_id)).fetchone()
        if not member:fail('Penerima tidak sesuai Divisi atau sudah nonaktif',409)
        receiver_name=member['name']
    if d.direction=='out' and item['stock_base']<base_qty:fail('Stok tidak mencukupi',409)
    if d.wishlist_id is not None:
        w=c.execute('SELECT * FROM wishlists WHERE id=%s AND archived=FALSE FOR UPDATE',(d.wishlist_id,)).fetchone()
        if not w:fail('Wishlist tidak ditemukan',404)
        if d.direction!='in' or w['item_id']!=d.item_id:fail('Wishlist tidak sesuai barang',409)
        target=as_base(w['qty_planned'],w['unit'],item)
        already=c.execute('SELECT COALESCE(SUM(qty_base),0) n FROM movements WHERE wishlist_id=%s AND cancelled_at IS NULL',(d.wishlist_id,)).fetchone()['n']
        if already+base_qty>target:fail('Jumlah diterima melebihi rencana',409)
    delta=base_qty if d.direction=='in' else -base_qty
    c.execute('UPDATE items SET stock_base=stock_base+%s WHERE id=%s',(delta,d.item_id))
    m=c.execute('''INSERT INTO movements(request_key,item_id,direction,qty_input,unit,qty_base,note,supplier_id,team_id,wishlist_id,created_by,
      responsible_member_id,receiver_member_id,responsible_name,receiver_name)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
      (d.request_key,d.item_id,d.direction,d.qty,d.unit,base_qty,d.note,d.supplier_id,d.team_id,d.wishlist_id,u['id'],
       None,d.receiver_member_id,responsible_name,receiver_name)).fetchone()
    audit(c,u,'movement.create',{'movement_id':m['id'],'direction':d.direction,'qty_base':base_qty})
    return {'id':m['id'],'qty_base':base_qty,'duplicate':False}

@app.post('/api/movements')
def movement(d:MovementIn,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u,('Developer','Admin','Operator'))
    start=time.perf_counter()
    with database() as c:result=insert_movement(c,u,d)
    result['server_ms']=round((time.perf_counter()-start)*1000,2)
    return result
@app.get('/api/movements')
def list_movements(limit:int=Query(100,ge=1,le=500),authorization:Optional[str]=Header(None)):
    actor(authorization)
    with database() as c:
        rows=c.execute('''SELECT m.id,m.direction,m.qty_input,m.unit,m.qty_base,m.note,m.created_at,m.cancelled_at,
            m.responsible_name,m.receiver_name,COALESCE(t.name,'') AS team_name,
            i.code,i.name FROM movements m JOIN items i ON m.item_id=i.id
            LEFT JOIN teams t ON t.id=m.team_id ORDER BY m.id DESC LIMIT %s''',(limit,)).fetchall()
    return rows
@app.post('/api/movements/{movement_id}/cancel')
def cancel_movement(movement_id:int,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        m=c.execute('SELECT * FROM movements WHERE id=%s FOR UPDATE',(movement_id,)).fetchone()
        if not m:fail('Transaksi tidak ditemukan',404)
        if m['cancelled_at'] is not None:return {'ok':True,'duplicate':True}
        item=get_item(c,m['item_id'],lock=True)
        reverse= -m['qty_base'] if m['direction']=='in' else m['qty_base']
        if item['stock_base']+reverse<0:fail('Pembatalan menyebabkan stok negatif',409)
        c.execute('UPDATE items SET stock_base=stock_base+%s WHERE id=%s',(reverse,item['id']))
        c.execute('UPDATE movements SET cancelled_at=NOW(),cancelled_by=%s WHERE id=%s',(u['id'],movement_id))
        audit(c,u,'movement.cancel',{'movement_id':movement_id})
    return {'ok':True,'duplicate':False}

class WishIn(BaseModel):
    week_start:date; name:str=Field(min_length=1,max_length=200)
    qty_planned:int=Field(gt=0);unit:str;item_id:Optional[int]=None
@app.get('/api/wishlist')
def wishlist(week_start:date,authorization:Optional[str]=Header(None)):
    actor(authorization)
    with database() as c:
        rows=c.execute('''SELECT w.*,i.code, COALESCE(SUM(m.qty_base) FILTER(WHERE m.cancelled_at IS NULL),0) received_base
           FROM wishlists w LEFT JOIN items i ON w.item_id=i.id LEFT JOIN movements m ON m.wishlist_id=w.id
           WHERE w.week_start=%s AND w.archived=FALSE GROUP BY w.id,i.code ORDER BY w.id''',(week_start,)).fetchall()
        for w in rows:
            if w['item_id']:
                item=get_item(c,w['item_id']);w['target_base']=as_base(w['qty_planned'],w['unit'],item)
            else:w['target_base']=None
            w['status']='Belum datang' if w['received_base']==0 else ('Diterima' if w['target_base'] is not None and w['received_base']>=w['target_base'] else 'Sebagian')
    return rows
@app.post('/api/wishlist')
def add_wish(d:WishIn,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        if d.item_id:as_base(d.qty_planned,d.unit,get_item(c,d.item_id))
        row=c.execute('''INSERT INTO wishlists(week_start,name,item_id,qty_planned,unit,created_by)
           VALUES(%s,%s,%s,%s,%s,%s) RETURNING *''',(d.week_start,d.name.strip(),d.item_id,d.qty_planned,d.unit,u['id'])).fetchone()
        audit(c,u,'wishlist.create',{'id':row['id']})
    return row
@app.post('/api/wishlist/{wish_id}/link/{item_id}')
def link_wish(wish_id:int,item_id:int,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        w=c.execute('SELECT * FROM wishlists WHERE id=%s AND archived=FALSE FOR UPDATE',(wish_id,)).fetchone()
        if not w:fail('Wishlist tidak ditemukan',404)
        item=get_item(c,item_id)
        as_base(w['qty_planned'],w['unit'],item)
        if c.execute('SELECT 1 FROM movements WHERE wishlist_id=%s LIMIT 1',(wish_id,)).fetchone():fail('Tidak bisa mengganti barang yang sudah diterima',409)
        c.execute('UPDATE wishlists SET item_id=%s WHERE id=%s',(item_id,wish_id))
        audit(c,u,'wishlist.link',{'wishlist_id':wish_id,'item_id':item_id})
    return {'ok':True}
@app.post('/api/wishlist/{wish_id}/archive')
def archive_wish(wish_id:int,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        if c.execute('SELECT 1 FROM movements WHERE wishlist_id=%s LIMIT 1',(wish_id,)).fetchone():fail('Item yang punya riwayat penerimaan tidak dapat diarsipkan',409)
        c.execute('UPDATE wishlists SET archived=TRUE WHERE id=%s',(wish_id,))
        audit(c,u,'wishlist.archive',{'id':wish_id})
    return {'ok':True}

@app.get('/api/summary')
def summary(authorization:Optional[str]=Header(None)):
    actor(authorization)
    with database() as c:
        inventory=c.execute('SELECT COUNT(*) n,COALESCE(SUM(stock_base),0) total FROM items WHERE active=TRUE').fetchone()
        incoming=c.execute("SELECT COUNT(*) n FROM movements WHERE direction='in' AND cancelled_at IS NULL").fetchone()['n']
        outgoing=c.execute("SELECT COUNT(*) n FROM movements WHERE direction='out' AND cancelled_at IS NULL").fetchone()['n']
    return {'items':inventory['n'],'stock_base_sum_mixed_units':inventory['total'],'movements_in':incoming,'movements_out':outgoing}

# V5.1 dashboard: aggregated per Master Barang item, read-only and period-scoped.
@app.get('/api/dashboard-item-charts')
def dashboard_item_charts(period:str='monthly', authorization:Optional[str]=Header(None)):
    actor(authorization)
    windows={'daily':'30 days','weekly':'16 weeks','monthly':'12 months','yearly':'5 years'}
    if period not in windows:fail('Periode grafik tidak valid',400)
    window=windows[period]
    with database() as c:
        rows=c.execute(f'''SELECT i.id,i.code,i.name,i.base_unit,
          COALESCE(SUM(m.qty_base) FILTER (WHERE m.direction='in'),0) AS qty_in,
          COALESCE(SUM(m.qty_base) FILTER (WHERE m.direction='out'),0) AS qty_out,
          COUNT(m.id) AS frequency
          FROM items i LEFT JOIN movements m ON m.item_id=i.id
            AND m.cancelled_at IS NULL AND m.created_at >= NOW()-interval '{window}'
          GROUP BY i.id,i.code,i.name,i.base_unit
          HAVING COUNT(m.id)>0
          ORDER BY COUNT(m.id) DESC,i.code''').fetchall()
    items=[{'id':r['id'],'code':r['code'],'name':r['name'],
            'base_unit':r['base_unit'],'qty_in':int(r['qty_in']),
            'qty_out':int(r['qty_out']),'frequency':int(r['frequency'])} for r in rows]
    return {'period':period,'items':items,'total_frequency':sum(r['frequency'] for r in items)}

# Milestone 4: statistik dashboard V4.6 menggunakan query agregasi PostgreSQL.
# Tidak menjumlahkan stok antar-satuan barang yang tidak kompatibel.
@app.get('/api/dashboard-v46')
def dashboard_v46(period:str='monthly',authorization:Optional[str]=Header(None)):
    actor(authorization)
    periods={
       'daily':('day','30 days'),
       'weekly':('week','16 weeks'),
       'monthly':('month','12 months'),
       'yearly':('year','5 years'),
    }
    if period not in periods:fail('Periode grafik tidak valid',400)
    bucket,window=periods[period]
    with database() as c:
        stat=c.execute('''SELECT COUNT(*) total_items,
          COUNT(*) FILTER (WHERE stock_base>0) stocked_items
          FROM items WHERE active=TRUE''').fetchone()
        move=c.execute('''SELECT direction,COUNT(*) total FROM movements
          WHERE cancelled_at IS NULL GROUP BY direction''').fetchall()
        chart=c.execute(f'''SELECT to_char(date_trunc('{bucket}',created_at AT TIME ZONE 'Asia/Jakarta'),'YYYY-MM-DD') AS bucket,
          COUNT(*) FILTER(WHERE direction='in') AS inbound,
          COUNT(*) FILTER(WHERE direction='out') AS outbound
          FROM movements WHERE cancelled_at IS NULL
           AND created_at >= NOW()-interval '{window}'
          GROUP BY 1 ORDER BY 1''').fetchall()
        categories=c.execute('''SELECT COALESCE(c.name,'Belum dikategorikan') name,
          COUNT(i.id) AS total FROM items i LEFT JOIN categories c ON c.id=i.category_id
          WHERE i.active=TRUE GROUP BY c.name ORDER BY total DESC,name''').fetchall()
        top_items=c.execute('''SELECT i.code,i.name,
          COUNT(*) FILTER(WHERE m.direction='in') AS inbound,
          COUNT(*) FILTER(WHERE m.direction='out') AS outbound,
          COUNT(*) AS total
          FROM movements m JOIN items i ON i.id=m.item_id
          WHERE m.cancelled_at IS NULL
          GROUP BY i.id,i.code,i.name ORDER BY total DESC,i.code LIMIT 5''').fetchall()
        top_suppliers=c.execute('''SELECT s.name,COUNT(m.id) AS transactions
          FROM suppliers s JOIN movements m ON m.supplier_id=s.id
          WHERE m.cancelled_at IS NULL
          GROUP BY s.id,s.name ORDER BY transactions DESC,s.name LIMIT 5''').fetchall()
    counters={x['direction']:x['total'] for x in move}
    return {'total_items':stat['total_items'], 'stocked_items':stat['stocked_items'],
      'inbound':counters.get('in',0),'outbound':counters.get('out',0),
      'chart':chart,'categories':categories,'top_items':top_items,'top_suppliers':top_suppliers}

def list_reference(kind:str,authorization:Optional[str]=Header(None)):
    actor(authorization)
    if kind not in ('categories','suppliers','teams','users','audit'):fail('Tidak ditemukan',404)
    with database() as c:
        if kind=='audit':
            ensure_role(actor(authorization))
            return c.execute('SELECT a.id,a.action,a.details,a.created_at,u.username AS actor FROM audit_logs a LEFT JOIN users u ON a.actor_id=u.id ORDER BY a.id DESC LIMIT 200').fetchall()
        if kind=='users':
            ensure_role(actor(authorization))
            return c.execute('SELECT id,username,role,active,created_at FROM users ORDER BY id').fetchall()
        return c.execute('SELECT * FROM '+kind+' ORDER BY name').fetchall()

class Named(BaseModel):name:str=Field(min_length=1,max_length=150);phone:str=''
@app.post('/api/reference/{kind}')
def add_reference(kind:str,d:Named,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if kind not in ('categories','suppliers','teams'):fail('Jenis referensi tidak valid')
    with database() as c:
        if kind=='suppliers':r=c.execute('INSERT INTO suppliers(name,phone) VALUES(%s,%s) RETURNING *',(d.name,d.phone)).fetchone()
        else:r=c.execute('INSERT INTO '+kind+'(name) VALUES(%s) RETURNING *',(d.name,)).fetchone()
        audit(c,u,kind+'.create',{'id':r['id']})
    return r
class UserIn(BaseModel):username:str;password:str=Field(min_length=10);role:str
@app.post('/api/users')
def add_user(d:UserIn,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if d.role not in ('Developer','Admin','Operator'):fail('Role tidak valid')
    try:
        with database() as c:
            r=c.execute('INSERT INTO users(username,password_hash,role) VALUES(%s,%s,%s) RETURNING id,username,role',(d.username.strip(),password_hash(d.password),d.role)).fetchone()
            audit(c,u,'user.create',{'id':r['id']})
    except psycopg.errors.UniqueViolation:fail('Username sudah digunakan',409)
    return r

@app.post('/api/import-preview')
async def import_preview(file:UploadFile=File(...),authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if not file.filename.lower().endswith('.xlsx'):fail('Hanya mendukung .xlsx')
    raw=await file.read(1_000_001)
    if len(raw)>1_000_000:fail('File maksimal 1 MB')
    try:
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        ws=wb.active;rows=list(ws.values)
    except Exception:fail('File Excel tidak dapat dibaca')
    if len(rows)>501:fail('Maksimal 500 baris data')
    expected=['Kode Barang','Nama Barang','Satuan Dasar']
    if not rows or list(rows[0][:3])!=expected:fail('Header harus: Kode Barang, Nama Barang, Satuan Dasar')
    with database() as c:existing={r['code'].casefold() for r in c.execute('SELECT code FROM items').fetchall()}
    seen=set();data=[]
    for ix,row in enumerate(rows[1:],start=2):
        if not any(v is not None and str(v).strip() for v in row):continue
        code=str(row[0] or '').strip();name=str(row[1] or '').strip();unit=str(row[2] or '').strip()
        reason='Baru'
        if not code or not name or not unit:reason='Tidak lengkap'
        elif code.casefold() in existing or code.casefold() in seen:reason='Lewati duplikat'
        elif len(code)>60 or len(name)>200 or len(unit)>40:reason='Terlalu panjang'
        seen.add(code.casefold());data.append({'row':ix,'code':code,'name':name,'base_unit':unit,'status':reason})
    return data
class ImportRows(BaseModel):rows:list[dict]
@app.post('/api/import-commit')
def import_commit(d:ImportRows,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if len(d.rows)>500:fail('Maksimal 500 baris')
    added=0;skipped=0
    with database() as c:
        for row in d.rows:
            code=str(row.get('code','')).strip();name=str(row.get('name','')).strip();unit=str(row.get('base_unit','')).strip()
            if not code or not name or not unit or len(code)>60 or len(name)>200 or len(unit)>40:skipped+=1;continue
            result=c.execute('''INSERT INTO items(code,name,base_unit,display_unit) VALUES(%s,%s,%s,%s)
              ON CONFLICT(code) DO NOTHING RETURNING id''',(code,name,unit,unit)).fetchone()
            if result:added+=1
            else:skipped+=1
        audit(c,u,'items.import',{'added':added,'skipped':skipped})
    return {'added':added,'skipped':skipped}

@app.get('/api/export/items.csv')
def export_items(authorization:Optional[str]=Header(None)):
    actor(authorization)
    with database() as c:rows=c.execute('SELECT code,name,base_unit,display_unit,stock_base FROM items WHERE active=TRUE ORDER BY code').fetchall()
    s=io.StringIO();w=csv.writer(s);w.writerow(['Kode Barang','Nama Barang','Satuan Dasar','Satuan Utama','Stok Dasar'])
    for r in rows:w.writerow([r[k] for k in ['code','name','base_unit','display_unit','stock_base']])
    return StreamingResponse(iter([s.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="inventory_items.csv"'})


# Milestone 2: administrative maintenance. These endpoints only operate on the V5 local database.
class UserChange(BaseModel):
    role:Optional[str]=None
    active:Optional[bool]=None

class PasswordChange(BaseModel):
    password:str=Field(min_length=10,max_length=256)

def valid_role(role):
    if role not in ('Developer','Admin','Operator'):fail('Role tidak valid')

def protect_last_developer(c, user_id, new_role, new_active):
    target=c.execute('SELECT id,role,active FROM users WHERE id=%s FOR UPDATE',(user_id,)).fetchone()
    if not target:fail('Akun tidak ditemukan',404)
    if target['role']=='Developer' and target['active'] and (new_role!='Developer' or not new_active):
        others=c.execute("SELECT COUNT(*) AS n FROM users WHERE role='Developer' AND active=TRUE AND id<>%s",(user_id,)).fetchone()['n']
        if others==0:fail('Developer aktif terakhir tidak boleh dinonaktifkan atau diturunkan hak aksesnya',409)
    return target

@app.patch('/api/users/{user_id}')
def update_user(user_id:int,d:UserChange,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        row=c.execute('SELECT role,active FROM users WHERE id=%s',(user_id,)).fetchone()
        if not row:fail('Akun tidak ditemukan',404)
        role=d.role if d.role is not None else row['role']
        active=d.active if d.active is not None else row['active']
        valid_role(role)
        protect_last_developer(c,user_id,role,active)
        c.execute('UPDATE users SET role=%s,active=%s WHERE id=%s',(role,active,user_id))
        if not active or role!=row['role']:
            c.execute('DELETE FROM sessions WHERE user_id=%s',(user_id,))
        audit(c,u,'user.update',{'user_id':user_id,'role':role,'active':active})
    return {'ok':True}

@app.post('/api/users/{user_id}/reset-password')
def reset_user_password(user_id:int,d:PasswordChange,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    with database() as c:
        if not c.execute('SELECT 1 FROM users WHERE id=%s',(user_id,)).fetchone():fail('Akun tidak ditemukan',404)
        c.execute('UPDATE users SET password_hash=%s WHERE id=%s',(password_hash(d.password),user_id))
        c.execute('DELETE FROM sessions WHERE user_id=%s',(user_id,))
        audit(c,u,'user.password_reset',{'user_id':user_id})
    return {'ok':True}

class ReferencePatch(BaseModel):
    name:str=Field(min_length=1,max_length=150)
    phone:str=''

@app.patch('/api/reference/{kind}/{ref_id}')
def edit_reference(kind:str,ref_id:int,d:ReferencePatch,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if kind not in ('categories','suppliers','teams'):fail('Jenis referensi tidak valid')
    with database() as c:
        try:
            if kind=='suppliers':
                row=c.execute('UPDATE suppliers SET name=%s,phone=%s WHERE id=%s RETURNING id',(d.name.strip(),d.phone.strip(),ref_id)).fetchone()
            else:
                row=c.execute('UPDATE '+kind+' SET name=%s WHERE id=%s RETURNING id',(d.name.strip(),ref_id)).fetchone()
        except psycopg.errors.UniqueViolation:fail('Nama sudah digunakan',409)
        if not row:fail('Data tidak ditemukan',404)
        audit(c,u,kind+'.update',{'id':ref_id})
    return {'ok':True}

@app.delete('/api/reference/{kind}/{ref_id}')
def delete_reference(kind:str,ref_id:int,authorization:Optional[str]=Header(None)):
    u=actor(authorization);ensure_role(u)
    if kind not in ('categories','suppliers','teams'):fail('Jenis referensi tidak valid')
    with database() as c:
        # Prevent deleting entries already used by transaction/master data.
        related={'categories':('items','category_id'),'suppliers':('movements','supplier_id'),'teams':('movements','team_id')}
        table,col=related[kind]
        if c.execute('SELECT 1 FROM '+table+' WHERE '+col+'=%s LIMIT 1',(ref_id,)).fetchone():
            fail('Data sudah digunakan dan tidak boleh dihapus. Silakan ubah nama.',409)
        if kind=='suppliers' and c.execute('SELECT 1 FROM outgoing_requests WHERE supplier_id=%s LIMIT 1',(ref_id,)).fetchone():
            fail('Supplier sudah digunakan dalam permintaan barang keluar. Ubah namanya saja.',409)
        if kind=='teams' and c.execute('SELECT 1 FROM team_members WHERE team_id=%s LIMIT 1',(ref_id,)).fetchone():
            fail('Divisi masih memiliki anggota. Nonaktifkan anggota atau ubah nama Divisi.',409)
        r=c.execute('DELETE FROM '+kind+' WHERE id=%s RETURNING id',(ref_id,)).fetchone()
        if not r:fail('Data tidak ditemukan',404)
        audit(c,u,kind+'.delete',{'id':ref_id})
    return {'ok':True}

@app.get('/api/reports/overview')
def report_overview(date_from:date,date_to:date,authorization:Optional[str]=Header(None)):
    actor(authorization)
    if date_to<date_from:fail('Tanggal akhir lebih awal dari tanggal awal')
    if (date_to-date_from).days>366:fail('Rentang maksimal 366 hari')
    with database() as c:
        totals=c.execute('''SELECT direction,COUNT(*)::integer AS transactions
            FROM movements WHERE cancelled_at IS NULL AND created_at >= %s AND created_at < (%s::date + INTERVAL '1 day')
            GROUP BY direction''',(date_from,date_to)).fetchall()
        top=c.execute('''SELECT i.code,i.name,i.base_unit,SUM(m.qty_base) AS qty_base,COUNT(*)::integer AS transactions
            FROM movements m JOIN items i ON i.id=m.item_id
            WHERE m.direction='out' AND m.cancelled_at IS NULL
              AND m.created_at >= %s AND m.created_at < (%s::date + INTERVAL '1 day')
            GROUP BY i.id ORDER BY qty_base DESC LIMIT 10''',(date_from,date_to)).fetchall()
        by_team=c.execute('''SELECT COALESCE(t.name,'Tanpa tim') AS name,COUNT(*)::integer AS transactions
            FROM movements m LEFT JOIN teams t ON t.id=m.team_id
            WHERE m.cancelled_at IS NULL AND m.created_at >= %s AND m.created_at < (%s::date + INTERVAL '1 day')
            GROUP BY t.name ORDER BY transactions DESC''',(date_from,date_to)).fetchall()
    # Never aggregate quantities from different base units into one stock total.
    return {'from':date_from,'to':date_to,'totals':totals,'top_outgoing':top,'by_team':by_team}

@app.get('/api/reports/movements.csv')
def report_movements_csv(date_from:date,date_to:date,authorization:Optional[str]=Header(None)):
    actor(authorization)
    if date_to<date_from or (date_to-date_from).days>366:fail('Rentang tanggal tidak valid / maksimal 366 hari')
    with database() as c:
        rows=c.execute('''SELECT m.id,m.created_at,i.code,i.name,m.direction,m.qty_input,m.unit,m.qty_base,i.base_unit,
            m.note,COALESCE(t.name,'') AS team,m.responsible_name AS supplier,COALESCE(u.username,'') AS actor,
            m.responsible_name AS responsible,m.receiver_name AS receiver
            FROM movements m JOIN items i ON i.id=m.item_id
            LEFT JOIN teams t ON t.id=m.team_id LEFT JOIN suppliers s ON s.id=m.supplier_id
            LEFT JOIN users u ON u.id=m.created_by
            WHERE m.cancelled_at IS NULL AND m.created_at >= %s AND m.created_at < (%s::date + INTERVAL '1 day')
            ORDER BY m.id''',(date_from,date_to)).fetchall()
    output=io.StringIO();writer=csv.writer(output)
    writer.writerow(['ID','Waktu','Kode','Nama Barang','Arah','Jumlah','Satuan','Jumlah Dasar','Satuan Dasar','Catatan','Tim','Supplier','Pengguna','Penanggung Jawab','Penerima'])
    for r in rows:
        def safe(v):
            s=str(v or '')
            return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s
        writer.writerow([safe(r[k]) for k in ['id','created_at','code','name','direction','qty_input','unit','qty_base','base_unit','note','team','supplier','actor','responsible','receiver']])
    return StreamingResponse(iter(['\ufeff',output.getvalue()]),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="inventory_laporan_transaksi.csv"'})

from v51 import register_v51
register_v51(app,database,actor,ensure_role,fail,audit,get_item,insert_movement,MovementIn,as_base)
# STEP 176E: Read-only breakdown of active Master Barang by code prefix.
@app.get('/api/dashboard-code-groups')
def dashboard_code_groups(authorization:Optional[str]=Header(None)):
    actor(authorization)
    import re
    with database() as c:
        records=c.execute('SELECT code,name FROM items WHERE active=TRUE ORDER BY code,name').fetchall()
    groups={}
    for item in records:
        raw=(item['code'] or '').strip()
        prefix=re.split(r'[-_/\.\s]+',raw,maxsplit=1)[0].upper() if raw else 'TANPA-KODE'
        name=(item['name'] or '').strip()
        family=re.split(r'\s+[-–—]\s+',name,maxsplit=1)[0].strip() or name or 'Tanpa nama'
        if prefix not in groups:
            groups[prefix]={'prefix':prefix,'family':family,'count':0}
        groups[prefix]['count']+=1
    ordered=sorted(groups.values(),key=lambda g:(-g['count'],g['prefix']))
    return {'total_items':len(records),'groups':ordered,'group_count':len(ordered)}


# STEP 176G: Read-only, complete item-level dashboard data.
# Endpoint must be registered before generic /api/{kind}.
@app.get('/api/dashboard-card-items')
def dashboard_card_items(period:str='monthly', authorization:Optional[str]=Header(None)):
    actor(authorization)
    windows={'daily':'30 days','weekly':'16 weeks','monthly':'12 months','yearly':'5 years'}
    if period not in windows:
        fail('Periode grafik tidak valid',400)
    window=windows[period]
    import re
    with database() as c:
        rows=c.execute(f'''SELECT i.id,i.code,i.name,i.base_unit,i.stock_base,
            COALESCE(SUM(m.qty_base) FILTER (WHERE m.direction='in'),0) AS qty_in,
            COALESCE(SUM(m.qty_base) FILTER (WHERE m.direction='out'),0) AS qty_out,
            COUNT(m.id) FILTER (WHERE m.direction='in') AS freq_in,
            COUNT(m.id) FILTER (WHERE m.direction='out') AS freq_out
          FROM items i LEFT JOIN movements m ON m.item_id=i.id
            AND m.cancelled_at IS NULL AND m.created_at >= NOW()-interval '{window}'
          WHERE i.active=TRUE
          GROUP BY i.id,i.code,i.name,i.base_unit,i.stock_base
          ORDER BY i.code,i.name''').fetchall()
    items=[]
    for r in rows:
        raw=(r['code'] or '').strip()
        prefix=re.split(r'[-_/\.\s]+',raw,maxsplit=1)[0].upper() if raw else 'TANPA-KODE'
        items.append({'id':r['id'],'code':r['code'],'name':r['name'],
            'prefix':prefix,'base_unit':r['base_unit'],
            'stock_base':int(r['stock_base'] or 0),
            'qty_in':int(r['qty_in'] or 0),'qty_out':int(r['qty_out'] or 0),
            'freq_in':int(r['freq_in'] or 0),'freq_out':int(r['freq_out'] or 0)})
    return {'period':period,'items':items,
        'total_items':len(items),
        'stocked_items':sum(x['stock_base']>0 for x in items),
        'total_in_events':sum(x['freq_in'] for x in items),
        'total_out_events':sum(x['freq_out'] for x in items)}

# Register generic endpoint LAST so specific V5.1 endpoints have precedence.
app.add_api_route('/api/{kind}',list_reference,methods=['GET'])

@app.get('/v51.js')
def v51_js():return FileResponse('static/v51.js',media_type='application/javascript')

@app.get('/')
def home():return FileResponse('static/index.html')