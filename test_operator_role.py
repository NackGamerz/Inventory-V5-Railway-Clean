"""Static checks of the user's patched local Inventory V5.0 source (no DB/network)."""
from pathlib import Path
import ast

root=Path(__file__).resolve().parent
source=(root/'app/main.py').read_text(encoding='utf-8')
tree=ast.parse(source)
func={n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}

for name,should_allow in [
    ('add_item', True), ('movement', True), ('edit_item', False),
    ('cancel_movement', False), ('import_preview', False),
    ('import_commit', False), ('add_user', False), ('update_user', False),
    ('add_reference', False), ('add_wish', False),
]:
    role_calls=[x for x in ast.walk(func[name]) if isinstance(x,ast.Call)
                and isinstance(x.func,ast.Name) and x.func.id=='ensure_role']
    assert len(role_calls)==1, (name, role_calls)
    allowed=role_calls[0].args[1] if len(role_calls[0].args)>1 else None
    if should_allow:
        assert isinstance(allowed,ast.Tuple) and 'Operator' in ast.literal_eval(allowed), name
    else:
        assert allowed is None or 'Operator' not in ast.literal_eval(allowed), name
assert "('Developer','Admin','Operator')" in source
assert "STAGING_GATE_PASSWORD" in source
html=(root/'app/static/index.html').read_text(encoding='utf-8')
assert '<option>Operator</option>' in html
assert 'data-tab="other" data-admin-only' in html
assert 'data-tab="wishlist" data-admin-only' in html
assert "r.cancelled_at || user?.role==='Operator'" in html
assert "user?.role==='Operator'?'—'" in html
assert "Manajemen'" not in html
for sql in ['app/schema.sql','sql/001_schema.sql']:
    assert "role IN ('Developer','Admin','Operator')" in (root/sql).read_text(encoding='utf-8')
print('OK: role permissions and UI static checks passed')
