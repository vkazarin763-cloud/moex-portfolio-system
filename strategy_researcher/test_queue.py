import json,tempfile,unittest,shutil
from pathlib import Path
from .queue import verify,ROOT

class QueueTests(unittest.TestCase):
    def test_existing_batches(self):self.assertEqual(verify().name,'batch_20261226.json')
    def test_duplicate_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d)
            for f in ('seeds.json','batch_20261226.json','queue.json'):shutil.copy(ROOT/f,r/f)
            shutil.copy(r/'batch_20261226.json',r/'batch_20261227.json')
            with self.assertRaises(ValueError):verify(r)
            (r/'batch_20261227.json').unlink();(r/'queue.json').write_text(json.dumps({'active':'../../anything'}))
            with self.assertRaises(ValueError):verify(r)
