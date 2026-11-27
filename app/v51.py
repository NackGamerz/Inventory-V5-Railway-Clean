"""Inventory V5.1 additive routes. Database schema: sql/003_v51_features.sql.

No schema changes are performed on startup. Stocktake and approvals use row locks.
"""
import csv
import io
from datetime import date
from typing import Optional
from fastapi import APIRouter, Header, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.utils import simpleSplit
from psycopg.types.json import Jsonb
import psycopg


def register_v51(app, database, actor, ensure_role, fail, audit, get_item,
                 insert_movement, MovementIn, as_base):
    router = APIRouter(prefix='/api')
    def admin(auth):
        u=actor(auth);ensure_role(u);return u

    def validate_member(c,member_id,team_id):
        if member_id is None:return None
        if team_id is None:fail('Pilih Divisi terlebih dahulu')
        r=c.execute('SELECT id,name FROM team_members WHERE id=%s AND team_id=%s AND active=TRUE',
                    (member_id,team_id)).fetchone()
        if not r:fail('Anggota tidak aktif atau tidak sesuai Divisi',409)
        return r

    class MemberIn(BaseModel):
        team_id:int
        name:str=Field(min_length=1,max_length=150)

    @router.get('/team-members')
    def members(team_id:Optional[int]=None, include_inactive:bool=False, authorization:Optional[str]=Header(None)):
        u=actor(authorization)
        if include_inactive:ensure_role(u)
        with database() as c:
            return c.execute('''SELECT m.id,m.team_id,t.name AS team_name,m.name,m.active
                FROM team_members m JOIN teams t ON t.id=m.team_id
                WHERE (%s::bigint IS NULL OR m.team_id=%s::bigint) AND (%s OR m.active=TRUE)
                ORDER BY t.name,m.name''',(team_id,team_id,include_inactive)).fetchall()

    @router.post('/team-members')
    def add_member(d:MemberIn,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            if not c.execute('SELECT 1 FROM teams WHERE id=%s',(d.team_id,)).fetchone():fail('Divisi tidak ada',404)
            try:r=c.execute('INSERT INTO team_members(team_id,name) VALUES(%s,%s) RETURNING *',
                            (d.team_id,d.name.strip())).fetchone()
            except psycopg.errors.UniqueViolation:fail('Anggota tersebut sudah tercatat dalam Divisi',409)
            audit(c,u,'team_member.create',{'id':r['id'],'team_id':d.team_id})
            return r

    class MemberPatch(BaseModel):
        name:Optional[str]=Field(default=None,min_length=1,max_length=150)
        active:Optional[bool]=None

    @router.patch('/team-members/{member_id}')
    def patch_member(member_id:int,d:MemberPatch,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            r=c.execute('SELECT * FROM team_members WHERE id=%s FOR UPDATE',(member_id,)).fetchone()
            if not r:fail('Anggota tidak ada',404)
            name=d.name.strip() if d.name is not None else r['name']
            active=d.active if d.active is not None else r['active']
            try:c.execute('UPDATE team_members SET name=%s,active=%s WHERE id=%s',(name,active,member_id))
            except psycopg.errors.UniqueViolation:fail('Nama anggota sudah digunakan',409)
            audit(c,u,'team_member.update',{'id':member_id,'active':active})
        return {'ok':True}

    class ItemPolicy(BaseModel):
        min_stock_base:int=Field(ge=0)
        approval_threshold_base:Optional[int]=Field(default=None,gt=0)

    @router.patch('/items/{item_id}/policy')
    def item_policy(item_id:int,d:ItemPolicy,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            get_item(c,item_id,lock=True)
            c.execute('UPDATE items SET min_stock_base=%s,approval_threshold_base=%s WHERE id=%s',
                      (d.min_stock_base,d.approval_threshold_base,item_id))
            audit(c,u,'item.policy',{'item_id':item_id,'min_stock_base':d.min_stock_base,
                                     'approval_threshold_base':d.approval_threshold_base})
        return {'ok':True}

    @router.get('/stock-alerts')
    def stock_alerts(authorization:Optional[str]=Header(None)):
        actor(authorization)
        with database() as c:
            return c.execute('''SELECT id,code,name,stock_base,min_stock_base,base_unit,
                     (min_stock_base-stock_base) AS deficit
                FROM items WHERE active=TRUE AND min_stock_base>0 AND stock_base<=min_stock_base
                ORDER BY deficit DESC,code''').fetchall()

    class OutRequest(BaseModel):
        request_key:str=Field(min_length=8,max_length=100)
        item_id:int
        qty:int=Field(gt=0)
        unit:str
        note:str=''
        team_id:Optional[int]=None
        supplier_id:Optional[int]=None
        responsible_member_id:Optional[int]=None  # hanya untuk kompatibilitas; tidak diterima untuk transaksi baru
        receiver_member_id:Optional[int]=None

    @router.post('/outgoing-requests')
    def request_out(d:OutRequest,authorization:Optional[str]=Header(None)):
        u=actor(authorization);ensure_role(u,('Developer','Admin','Operator'))
        with database() as c:
            old=c.execute('SELECT id,status FROM outgoing_requests WHERE request_key=%s',(d.request_key,)).fetchone()
            if old:return {**old,'duplicate':True}
            item=get_item(c,d.item_id)
            as_base(d.qty,d.unit,item)
            if d.team_id is not None and not c.execute('SELECT 1 FROM teams WHERE id=%s',(d.team_id,)).fetchone():fail('Divisi tidak ada',404)
            if d.responsible_member_id is not None:
                fail('Penanggung Jawab harus dipilih dari Supplier',400)
            supplier=None
            if d.supplier_id is not None:
                supplier=c.execute('SELECT name FROM suppliers WHERE id=%s',(d.supplier_id,)).fetchone()
                if not supplier:fail('Supplier tidak ditemukan',404)
            rc=validate_member(c,d.receiver_member_id,d.team_id)
            try:r=c.execute('''INSERT INTO outgoing_requests
                (request_key,item_id,qty_input,unit,note,team_id,supplier_id,responsible_member_id,receiver_member_id,responsible_name,receiver_name,requested_by)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,status''',
                (d.request_key,d.item_id,d.qty,d.unit,d.note,d.team_id,d.supplier_id,None,
                 d.receiver_member_id,supplier['name'] if supplier else '',rc['name'] if rc else '',u['id'])).fetchone()
            except psycopg.errors.UniqueViolation:
                r=c.execute('SELECT id,status FROM outgoing_requests WHERE request_key=%s',(d.request_key,)).fetchone()
                return {**r,'duplicate':True}
            audit(c,u,'outgoing.request',{'id':r['id'],'item_id':d.item_id})
        return {**r,'duplicate':False}

    @router.get('/outgoing-requests')
    def requests(status:str='pending',authorization:Optional[str]=Header(None)):
        u=actor(authorization)
        if status not in ('pending','approved','rejected','all'):fail('Status tidak valid')
        with database() as c:
            return c.execute('''SELECT r.*,i.code,i.name AS item_name, t.name AS team_name,
                 u.username AS requested_by_name FROM outgoing_requests r
                 JOIN items i ON i.id=r.item_id LEFT JOIN teams t ON t.id=r.team_id
                 LEFT JOIN users u ON u.id=r.requested_by
                 WHERE (%s='all' OR r.status=%s) AND (%s<>'Operator' OR r.requested_by=%s)
                 ORDER BY r.id DESC LIMIT 200''',(status,status,u['role'],u['id'])).fetchall()

    class Decision(BaseModel):
        approve:bool
        note:str=''

    @router.post('/outgoing-requests/{request_id}/decision')
    def decide_request(request_id:int,d:Decision,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            r=c.execute('SELECT * FROM outgoing_requests WHERE id=%s FOR UPDATE',(request_id,)).fetchone()
            if not r:fail('Permintaan tidak ditemukan',404)
            if r['status']!='pending':fail('Permintaan sudah diputuskan',409)
            if d.approve:
                # insert_movement locks item and changes stock atomically with status update.
                payload=MovementIn(request_key='approved-v51-'+str(request_id),item_id=r['item_id'],
                     direction='out',qty=r['qty_input'],unit=r['unit'],note=r['note'],team_id=r['team_id'],
                     supplier_id=r['supplier_id'],receiver_member_id=r['receiver_member_id'])
                m=insert_movement(c,u,payload,skip_approval=True)
                c.execute('''UPDATE outgoing_requests SET status='approved',movement_id=%s,
                     decided_by=%s,decided_at=NOW(),decision_note=%s WHERE id=%s''',
                     (m['id'],u['id'],d.note,request_id))
            else:
                c.execute('''UPDATE outgoing_requests SET status='rejected',decided_by=%s,
                     decided_at=NOW(),decision_note=%s WHERE id=%s''',(u['id'],d.note,request_id))
            audit(c,u,'outgoing.decision',{'request_id':request_id,'approved':d.approve})
        return {'ok':True,'status':'approved' if d.approve else 'rejected'}

    class StocktakeCreate(BaseModel):
        name:str=Field(min_length=1,max_length=150)

    @router.post('/stocktakes')
    def stocktake_create(d:StocktakeCreate,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            r=c.execute('INSERT INTO stocktakes(name,created_by) VALUES(%s,%s) RETURNING id,status',
                         (d.name.strip(),u['id'])).fetchone()
            audit(c,u,'stocktake.create',{'id':r['id']})
        return r

    @router.get('/stocktakes')
    def stocktakes(authorization:Optional[str]=Header(None)):
        actor(authorization)
        with database() as c:
            return c.execute('''SELECT s.*,u.username AS creator FROM stocktakes s LEFT JOIN users u ON u.id=s.created_by
                ORDER BY s.id DESC LIMIT 100''').fetchall()

    @router.get('/stocktakes/{stocktake_id}/lines')
    def stocktake_lines(stocktake_id:int,authorization:Optional[str]=Header(None)):
        actor(authorization)
        with database() as c:
            return c.execute('''SELECT l.*,i.code,i.name,i.base_unit,i.stock_base AS current_stock
                FROM stocktake_lines l JOIN items i ON i.id=l.item_id
                WHERE stocktake_id=%s ORDER BY i.code''',(stocktake_id,)).fetchall()

    class StocktakeLine(BaseModel):
        item_id:int
        counted_base:int=Field(ge=0)

    @router.put('/stocktakes/{stocktake_id}/lines')
    def stocktake_set_line(stocktake_id:int,d:StocktakeLine,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            s=c.execute('SELECT status FROM stocktakes WHERE id=%s FOR UPDATE',(stocktake_id,)).fetchone()
            if not s:fail('Stock opname tidak ditemukan',404)
            if s['status']!='draft':fail('Stock opname sudah ditutup',409)
            item=get_item(c,d.item_id)
            c.execute('''INSERT INTO stocktake_lines(stocktake_id,item_id,counted_base,snapshot_base)
                VALUES(%s,%s,%s,%s) ON CONFLICT(stocktake_id,item_id)
                DO UPDATE SET counted_base=EXCLUDED.counted_base''',
                (stocktake_id,d.item_id,d.counted_base,item['stock_base']))
            audit(c,u,'stocktake.line',{'stocktake_id':stocktake_id,'item_id':d.item_id})
        return {'ok':True}

    @router.post('/stocktakes/{stocktake_id}/post')
    def stocktake_post(stocktake_id:int,authorization:Optional[str]=Header(None)):
        u=admin(authorization)
        with database() as c:
            s=c.execute('SELECT * FROM stocktakes WHERE id=%s FOR UPDATE',(stocktake_id,)).fetchone()
            if not s:fail('Stock opname tidak ditemukan',404)
            if s['status']!='draft':fail('Stock opname sudah diproses',409)
            lines=c.execute('SELECT * FROM stocktake_lines WHERE stocktake_id=%s ORDER BY item_id',
                            (stocktake_id,)).fetchall()
            if not lines:fail('Minimal satu item harus dihitung',409)
            # Reject stale counts rather than silently overwriting post-count transactions.
            for line in lines:
                item=get_item(c,line['item_id'],lock=True)
                if item['stock_base']!=line['snapshot_base']:
                    fail('Stok berubah sejak penghitungan. Buat sesi stock opname baru atau perbarui snapshot.',409)
                delta=line['counted_base']-item['stock_base']
                c.execute('UPDATE items SET stock_base=%s WHERE id=%s',(line['counted_base'],line['item_id']))
                c.execute('UPDATE stocktake_lines SET applied_delta=%s WHERE id=%s',(delta,line['id']))
                audit(c,u,'stocktake.adjust',{'stocktake_id':stocktake_id,'item_id':line['item_id'],
                                               'previous':item['stock_base'],'counted':line['counted_base'],'delta':delta})
            c.execute("UPDATE stocktakes SET status='posted',posted_by=%s,posted_at=NOW() WHERE id=%s",
                      (u['id'],stocktake_id))
        return {'ok':True,'items':len(lines)}

    @router.get('/audit-v51')
    def audit_v51(action:str='',user_id:Optional[int]=None,limit:int=Query(100,ge=1,le=500),
                  authorization:Optional[str]=Header(None)):
        admin(authorization)
        with database() as c:
            return c.execute('''SELECT a.id,a.created_at,u.username AS actor,a.action,a.details
                FROM audit_logs a LEFT JOIN users u ON u.id=a.actor_id
                WHERE (%s='' OR a.action ILIKE %s) AND (%s::bigint IS NULL OR a.actor_id=%s::bigint)
                ORDER BY a.id DESC LIMIT %s''',(action,'%'+action+'%',user_id,user_id,limit)).fetchall()

    def report_rows(date_from,date_to,c):
        if date_to<date_from or (date_to-date_from).days>366:fail('Rentang tanggal maksimal 366 hari')
        return c.execute('''SELECT m.id,m.created_at,i.code,i.name AS item_name,m.direction,m.qty_input,m.unit,
                   m.qty_base,i.base_unit,m.note,COALESCE(t.name,'') AS team,
                   COALESCE(m.responsible_name,'') AS responsible,
                   COALESCE(m.receiver_name,'') AS receiver,
                   COALESCE(s.name,'') AS supplier,COALESCE(u.username,'') AS entered_by
                FROM movements m JOIN items i ON i.id=m.item_id
                LEFT JOIN teams t ON t.id=m.team_id LEFT JOIN suppliers s ON s.id=m.supplier_id
                LEFT JOIN users u ON u.id=m.created_by
                WHERE m.cancelled_at IS NULL AND m.created_at >= %s AND
                      m.created_at < (%s::date+INTERVAL '1 day') ORDER BY m.id''',
                (date_from,date_to)).fetchall()

    report_cols=[('id','ID'),('created_at','Waktu'),('code','Kode'),('item_name','Barang'),
          ('direction','Jenis'),('qty_input','Jumlah'),('unit','Satuan'),('qty_base','Jumlah Dasar'),
          ('base_unit','Satuan Dasar'),('team','Divisi'),('responsible','Penanggung Jawab'),
          ('receiver','Penerima'),('supplier','Supplier'),('entered_by','Petugas'),('note','Catatan')]

    def safe_cell(value):
        if value is None:return ''
        s=str(value)
        return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r')) else s

    @router.get('/reports/movements.xlsx')
    def report_excel(date_from:date,date_to:date,authorization:Optional[str]=Header(None)):
        actor(authorization)
        with database() as c:rows=report_rows(date_from,date_to,c)
        wb=Workbook();ws=wb.active;ws.title='Transaksi'
        ws.append([label for _,label in report_cols])
        ws.freeze_panes='A2';ws.auto_filter.ref=f'A1:O{len(rows)+1}'
        for r in rows:ws.append([safe_cell(r.get(key)) for key,_ in report_cols])
        for col in 'ABCDEFGHIJKLMNO':ws.column_dimensions[col].width=19
        from openpyxl.styles import Font, PatternFill
        for cell in ws[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='24354A')
        data=io.BytesIO();wb.save(data);data.seek(0)
        return StreamingResponse(data,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          headers={'Content-Disposition':'attachment; filename="inventory_v51_transaksi.xlsx"'})

    @router.get('/reports/movements.pdf')
    def report_pdf(date_from:date,date_to:date,authorization:Optional[str]=Header(None)):
        actor(authorization)
        with database() as c:rows=report_rows(date_from,date_to,c)
        buf=io.BytesIO();doc=SimpleDocTemplate(buf,pagesize=landscape(A4),leftMargin=25,rightMargin=25,topMargin=28,bottomMargin=28)
        styles=getSampleStyleSheet();elements=[Paragraph('Laporan Transaksi Inventory V5.1',styles['Heading2']),
              Paragraph(f'{date_from} s.d. {date_to} | {len(rows)} transaksi',styles['Normal']),Spacer(1,10)]
        headings=['Tanggal','Kode','Barang','Jenis','Jumlah','Divisi','P. Jawab','Penerima']
        data=[headings]
        for r in rows[:1200]:
            vals=[str(r['created_at'])[:16],r['code'],r['item_name'],r['direction'],
                f"{r['qty_input']} {r['unit']}",r['team'],r['responsible'],r['receiver']]
            data.append([Paragraph('<br/>'.join(simpleSplit(str(v).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;'),
                    'Helvetica',7,[75,60,140,38,70,90,90,90][i])),styles['Normal']) for i,v in enumerate(vals)])
        if len(rows)>1200:elements.append(Paragraph('PDF dibatasi 1.200 baris; gunakan Excel untuk seluruh data.',styles['Normal']))
        table=Table(data,repeatRows=1,colWidths=[80,65,150,42,75,95,100,100],hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#24354A')),
            ('TEXTCOLOR',(0,0),(-1,0),colors.white),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F1F5F9')]),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('FONTSIZE',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
        elements.append(table);doc.build(elements);buf.seek(0)
        return StreamingResponse(buf,media_type='application/pdf',
             headers={'Content-Disposition':'attachment; filename="inventory_v51_transaksi.pdf"'})

    app.include_router(router)
