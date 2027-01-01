import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from export_1c import write_txt


class TextExportTests(unittest.TestCase):
    def test_replace_txt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Смена.txt'
            path.write_bytes(b'old')
            text = 'Вал Ø12,5 мм\nНаладка M12×1,5\n'
            write_txt(path, text)
            self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbf'))
            self.assertEqual(path.read_text(encoding='utf-8-sig'), text)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_replace_preserves_previous_txt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Смена.txt'
            path.write_bytes(b'old')
            with patch('export_1c.os.replace', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    write_txt(path, 'Новые данные')
            self.assertEqual(path.read_bytes(), b'old')
            self.assertEqual(list(path.parent.iterdir()), [path])
