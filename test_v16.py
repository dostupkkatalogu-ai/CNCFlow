import json,tempfile,unittest
from pathlib import Path
from presets import *
class PresetTests(unittest.TestCase):
 def test_defaults_and_empty(self):
  self.assertEqual(len(defaults()['setup']),4);self.assertEqual(len(defaults()['onec']),4)
  self.assertEqual(load_lists(save_lists({'setup':[],'onec':[]})),{'setup':[],'onec':[]})
  self.assertNotEqual(defaults()['setup'],defaults()['onec'])
 def test_append_match_remove(self):
  text='Ручная операция.'
  text=append_template(text,'Наладка.')
  text=append_template(text,'Токарная обработка.')
  self.assertEqual(append_template(text,'наладка'),text)
  self.assertTrue(contains(text,'Токарная обработка.'))
  self.assertFalse(contains(text,'Обработка.'))
  self.assertTrue(contains('Написание УП. Наладка. Обработка.','Наладка'))
  self.assertEqual(remove_template(text,'Наладка.'),'Ручная операция.\nТокарная обработка.')
  self.assertEqual(remove_template('Наладка. Обработка.','Наладка.'),'Обработка.')
  self.assertEqual(remove_template('Наладка.','Наладка.'),'')
 def test_json_roundtrip_and_validation(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'settings.json';data=defaults()
   data['setup'].append('Новая операция')
   write_portable(p,data,'glass_light')
   self.assertEqual(read_portable(p),portable_data(data,'glass_light'))
   p.write_text('{"format":"other"}')
   with self.assertRaises(ValueError):read_portable(p)
   for invalid in [None,{'setup':['Наладка','наладка.'],'onec':[]},{'setup':[123],'onec':[]}]:
    with self.assertRaises(ValueError):validate_lists(invalid)
if __name__=='__main__':unittest.main(verbosity=2)
