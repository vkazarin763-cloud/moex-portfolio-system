import json,tempfile,unittest,shutil
from pathlib import Path
from .queue import verify,ROOT

class QueueTests(unittest.TestCase):
    def test_existing_batches(self):
        active=json.loads((ROOT/'queue.json').read_text())['active']
        self.assertEqual(verify(), ROOT/active)

    def test_advance_and_duplicate_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d)
            for f in ('seeds.json','batch_20261226.json'):shutil.copy(ROOT/f,r/f)
            (r/'queue.json').write_text(json.dumps({'active':'batch_20261226.json'}))
            self.assertEqual(verify(r),r/'batch_20261226.json')
            proposals=json.loads((r/'batch_20261226.json').read_text())
            proposal=dict(proposals[0],lookback=21)
            (r/'batch_20261227.json').write_text(json.dumps([proposal]))
            (r/'queue.json').write_text(json.dumps({'active':'batch_20261227.json'}))
            self.assertEqual(verify(r),r/'batch_20261227.json')
            shutil.copy(r/'batch_20261226.json',r/'batch_20261227.json')
            with self.assertRaisesRegex(ValueError,'duplicate or empty hypothesis batch'):verify(r)
            (r/'batch_20261227.json').unlink();(r/'queue.json').write_text(json.dumps({'active':'../../anything'}))
            with self.assertRaisesRegex(ValueError,'invalid active batch'):verify(r)
