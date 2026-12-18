import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage00 as s


def check():
    paths, ar, en = s.load()
    pairs, scale, offset, residuals = s.align(ar,en)
    assert len(pairs) == 775 and pairs[1]['status'] == 'unmatched'
    assert pairs[18]['english_ids'] == [2]
    assert pairs[19]['status'] == 'ambiguous' and pairs[767]['english_ids'] == [786]
    targets = ar[17:19]
    rows = [{'id': 18, 'text': targets[0].clean}, {'id': 19, 'text': 'هل أصبت بنوبة ذعر؟'}]
    def response(value):
        return {'message': {'content':json.dumps({'cues': value})}, 'done_reason':'stop'}
    assert list(s.validate(response(rows), targets)) == [18,19]
    for invalid in (rows[:1], list(reversed(rows)), rows + rows[:1], [{'id':18,'text':'abc'},rows[1]], [{'id':18,'text':'أ\nب\nج'},rows[1]], [{'id':18,'text':''},rows[1]], [{'id':18,'text':'أ'*49},rows[1]], [{'id':18,'text':'ملاحظة: نص'},rows[1]]):
        try:
            s.validate(response(invalid), targets)
        except ValueError:
            continue
        raise AssertionError(f'Invalid output accepted: {invalid!r}')
    assert all(len(c.text.splitlines()) <= 2 for c in ar)
    print('PASS input fingerprints, expected alignment anchors, ambiguity, IDs, missing/duplicate/reordered cues, blank/overlong/non-Arabic/commentary/three-line rejection')


if __name__ == '__main__':
    check()
