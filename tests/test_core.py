import unittest, sys, pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
from core import as_base, available_units, password_hash, verify_password

class CoreTests(unittest.TestCase):
 def setUp(self):self.item={'base_unit':'Pcs','display_unit':'Box','pack_name':'Pack','pack_qty':5,'box_name':'Box','box_packs':12}
 def test_box(self):self.assertEqual(as_base(2,'Box',self.item),120)
 def test_pack(self):self.assertEqual(as_base(2,'Pack',self.item),10)
 def test_final(self):self.assertEqual(as_base(2,'Box',self.item)-as_base(2,'Pack',self.item),110)
 def test_piece(self):self.assertEqual(as_base(5,'Pcs',self.item),5)
 def test_units(self):self.assertEqual(available_units(self.item),['Pcs','Pack','Box'])
 def test_invalid_unit(self):
  with self.assertRaises(ValueError):as_base(1,'Dus',self.item)
 def test_zero(self):
  with self.assertRaises(ValueError):as_base(0,'Box',self.item)
 def test_negative(self):
  with self.assertRaises(ValueError):as_base(-1,'Box',self.item)
 def test_bool(self):
  with self.assertRaises(ValueError):as_base(True,'Box',self.item)
 def test_hash(self):
  h=password_hash('password-ku-yang-panjang');self.assertTrue(verify_password('password-ku-yang-panjang',h));self.assertFalse(verify_password('salah',h))
 def test_password_salt(self):self.assertNotEqual(password_hash('password-ku-yang-panjang'),password_hash('password-ku-yang-panjang'))
if __name__=='__main__':unittest.main()
