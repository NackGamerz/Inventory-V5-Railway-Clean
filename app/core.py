"""Inventory conversion and validation rules; no database or web dependency."""
import hashlib, hmac, secrets

def password_hash(password: str) -> str:
    if len(password)<10: raise ValueError('Password minimal 10 karakter')
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,250000)
    return 'pbkdf2_sha256$250000$'+salt.hex()+'$'+digest.hex()

def verify_password(password: str, encoded: str) -> bool:
    try:
        algo,loops,salt,expected=encoded.split('$')
        if algo!='pbkdf2_sha256':return False
        actual=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(loops))
        return hmac.compare_digest(actual,bytes.fromhex(expected))
    except (ValueError,TypeError):return False

def conversion_factor(unit: str, item: dict) -> int:
    base=item.get('base_unit') or 'Pcs'
    pack=item.get('pack_name')
    box=item.get('box_name')
    if unit==base:return 1
    if pack and unit==pack and item.get('pack_qty'):return int(item['pack_qty'])
    if box and unit==box and item.get('pack_qty') and item.get('box_packs'):
        return int(item['pack_qty'])*int(item['box_packs'])
    raise ValueError('Satuan tidak tersedia untuk barang tersebut')

def as_base(qty: int, unit: str, item: dict) -> int:
    if not isinstance(qty,int) or isinstance(qty,bool) or qty<=0:raise ValueError('Jumlah harus bilangan bulat positif')
    total=qty*conversion_factor(unit,item)
    if total>9_000_000_000_000_000:raise ValueError('Jumlah terlalu besar')
    return total

def available_units(item: dict) -> list[str]:
    out=[item.get('base_unit') or 'Pcs']
    if item.get('pack_name') and item.get('pack_qty'):out.append(item['pack_name'])
    if item.get('box_name') and item.get('box_packs') and item.get('pack_qty'):out.append(item['box_name'])
    return list(dict.fromkeys(out))
