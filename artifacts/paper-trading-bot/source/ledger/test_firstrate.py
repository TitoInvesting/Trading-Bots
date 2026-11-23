import os, tempfile, unittest, zipfile
from market_data import load_firstrate

ROWS = "2026-11-02 09:30:00,100.5,101,100,100.75,12\n2026-11-02 09:31:00,100.75,101.5,100.5,101,8\n"

class T(unittest.TestCase):
    def _w(self, text, name="a.txt"):
        d = tempfile.mkdtemp(); p = os.path.join(d, name); open(p, "w").write(text); return p
    def test_no_header_converts_et_to_utc(self):
        out, bad = load_firstrate(self._w(ROWS), "MNQ")
        b = out["MNQ"]
        self.assertEqual((len(b), bad), (2, 0))
        self.assertEqual(b[0]["ts"], "2026-11-02T14:30:00Z")  # EST = UTC-5 in Nov
        self.assertEqual(b[0]["c"], 100.75)
    def test_header_and_bad_rows_counted(self):
        out, bad = load_firstrate(self._w("timestamp,open,high,low,close,volume\nxx,1\n" + ROWS), "MNQ")
        self.assertEqual((len(out["MNQ"]), bad), (2, 2))
    def test_zip(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "a.zip")
        with zipfile.ZipFile(p, "w") as z: z.writestr("MNQ_1min.txt", ROWS)
        self.assertEqual(len(load_firstrate(p, "MNQ")[0]["MNQ"]), 2)
    def test_summer_offset(self):
        out, _ = load_firstrate(self._w("2026-07-01 09:30:00,1,2,0.5,1.5,1\n"), "MNQ")
        self.assertEqual(out["MNQ"][0]["ts"], "2026-07-01T13:30:00Z")  # EDT = UTC-4

if __name__ == "__main__": unittest.main()
