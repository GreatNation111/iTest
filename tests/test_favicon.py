import struct
import unittest
from pathlib import Path

from app import create_app


class FaviconTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.client = self.app.test_client()

    def test_root_favicon(self):
        response = self.client.get('/favicon.ico')
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/x-icon')
        expected = Path(self.app.static_folder, 'brand', 'favicon.ico').read_bytes()
        data = response.get_data()
        self.assertEqual(data, expected)
        self.assertEqual(struct.unpack_from('<HHH', data), (0, 1, 3))
        sizes = [struct.unpack_from('<BB', data, 6 + 16 * i) for i in range(3)]
        self.assertEqual(sorted(sizes), [(16, 16), (32, 32), (48, 48)])

    def test_root_favicon_head(self):
        response = self.client.head('/favicon.ico')
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/x-icon')
        self.assertEqual(response.get_data(), b'')
