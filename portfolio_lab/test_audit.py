import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import audit


class Audit(unittest.TestCase):
    def test_collision(self):
        with self.assertRaises(ValueError):
            audit.unique([("ABC","1"),("ABC","2")])

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(audit,"PINS",{}), patch.object(
                audit,"audit",return_value={"test":True}) as build:
            root = Path(tmp)
            out = root/"private"
            self.assertEqual(audit.cached(root,out)[1],"created")
            self.assertEqual(audit.cached(root,out)[1],"unchanged")
            build.assert_called_once()
            (root/("a"*64+".pdf")).write_bytes(b"new")
            audit.cached(root,out)
            self.assertEqual(build.call_count,2)
            next(out.glob("*.json")).write_text("{}")
            with self.assertRaises(ValueError):
                audit.cached(root,out)

    def test_bad_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/next(iter(audit.PINS))).write_bytes(b"not the artifact")
            with self.assertRaises(ValueError):
                audit.audit(root)
