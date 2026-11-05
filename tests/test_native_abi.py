import ctypes as C
import json
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from native_engine import NoteExpression, verify_native_layouts


class NativeAbiTests(unittest.TestCase):
    def test_all_fields_match_vendor_metadata_snapshot(self):
        verify_native_layouts()

    def test_opening_is_not_written_into_portamento_flags(self):
        value = NoteExpression(accent=0, decay=0, bend_depth=0, bend_length=0,
            opening=127, rise_port=False, fall_port=False)
        snapshot = json.loads((ROOT / "fixtures/native_abi_6_1.json").read_text(encoding="utf-8-sig"))
        fields = next(s["fields"] for s in snapshot["structs"] if s["name"] == "VSMNoteExpression")
        offsets = {f["name"]: f["offset"] for f in fields}
        raw = bytes(value)
        self.assertEqual(struct.unpack_from("<i", raw, offsets["<Opening>k__BackingField"])[0], 127)
        self.assertEqual(raw[offsets["RisePort"]], 0)
        self.assertEqual(raw[offsets["FallPort"]], 0)


if __name__ == "__main__":
    unittest.main()
