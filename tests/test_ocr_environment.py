import os
import sys
import unittest
from unittest.mock import patch
from quartet.vision import ocr_runtime


class OCREnvironmentTests(unittest.TestCase):
    def test_external_ocr_does_not_load_frozen_python_openssl(self):
        for original in ('/system/lib',''):
            with patch.object(sys,'frozen',True,create=True),patch.dict(os.environ,{'LD_LIBRARY_PATH':'/bundle/internal','LD_LIBRARY_PATH_ORIG':original}),patch('quartet.vision.shutil.which',return_value='/usr/bin/tesseract'),patch('quartet.vision.Path.is_file',return_value=True),patch('quartet.vision.Path.exists',return_value=False):
                executable,environment=ocr_runtime()
                self.assertEqual(environment.get('LD_LIBRARY_PATH',''),original)
                self.assertNotIn('/bundle/internal',environment.get('LD_LIBRARY_PATH',''))
                self.assertEqual(os.environ['LD_LIBRARY_PATH'],'/bundle/internal')
