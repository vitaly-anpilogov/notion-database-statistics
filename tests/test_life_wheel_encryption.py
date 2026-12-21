"""Tests for encrypted Life Wheel radar feed."""
import base64
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    stub = types.ModuleType("requests")
    stub.RequestException = Exception
    stub.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("No HTTP in tests"))
    sys.modules["requests"] = stub

from notion_stats.adapters.life_wheel_analysis import encrypt_life_wheel_data

class EncryptionTests(unittest.TestCase):
    def test_envelope_round_trip_and_random_nonce(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key = bytes(range(32))
        key_text = base64.b64encode(key).decode()
        data = {"periods": [{"name": "private direction", "score": 7}], "updated_at": "test"}
        first = encrypt_life_wheel_data(data, key_text)
        second = encrypt_life_wheel_data(data, key_text)
        self.assertEqual((first["v"], first["alg"]), (1, "A256GCM"))
        self.assertNotEqual(first["nonce"], second["nonce"])
        plain = AESGCM(key).decrypt(
            base64.b64decode(first["nonce"]),
            base64.b64decode(first["ciphertext"]),
            None,
        )
        self.assertEqual(json.loads(plain), data)

    def test_rejects_missing_or_invalid_key(self):
        for key in ("", "not-base64", base64.b64encode(b"short").decode()):
            with self.subTest(key=key), self.assertRaises(ValueError):
                encrypt_life_wheel_data({"x": 1}, key)

if __name__ == "__main__":
    unittest.main()
