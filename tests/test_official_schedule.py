import json
from pathlib import Path

from scripts.import_goae_schedule import import_schedule

ROOT = Path(__file__).resolve().parents[1]


def test_official_snapshot_rebuild_and_reference_positions():
    rebuilt = import_schedule((ROOT / "reference" / "goae-official.zip").read_bytes())
    saved = json.loads((ROOT / "data" / "goae_schedule.json").read_text(encoding="utf-8"))
    assert rebuilt == saved
    positions = {entry["code"]: entry for entry in saved["services"]}
    assert len(positions) == 2844
    assert {entry["section"] for entry in positions.values()} == set("BCDEFGHIJKLMNOP")
    anchors = {"1": ("B", 80), "34": ("B", 300), "K 1": ("B", 120), "1311": ("I", 1110),
               "1403": ("J", 158), "3504": ("M", None), "3562": ("M", 40), "6000": ("P", 1710)}
    for code, expected in anchors.items():
        row = positions[code]
        assert (row["section"], row["points"]) == expected
    assert positions["3562"]["marker"] == "H1"
