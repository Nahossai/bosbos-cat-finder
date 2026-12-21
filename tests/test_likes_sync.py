"""Unit tests for scraper.likes_sync compact flat v2 vote ledger."""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from scraper.likes_sync import (
    CLOUD_STORE_NAME,
    build_key5_map,
    cat_key5,
    decode_compact_wire,
    encode_compact_wire,
    merge_vote_states,
    recompute_derived_totals,
    sync_community_likes_snapshot,
)

DULCE_ID = "pmrf-70c2cf3a-728c-458f-b58e-d4a3e891049f"


class TestLikesSync(unittest.TestCase):
    def test_cat_key5_parity_and_idempotency(self):
        self.assertEqual(cat_key5(DULCE_ID), "l4098")
        self.assertEqual(cat_key5("l4098"), "l4098")
        self.assertEqual(cat_key5(DULCE_ID.upper()), "l4098")

    def test_compact_wire_round_trip(self):
        active_ids = [DULCE_ID, "meow_14888", "aarcs_a2000510431"]
        key5_map = build_key5_map(active_ids)

        state = {
            "version": 2,
            "baselineLikes": {DULCE_ID: 2, "cochrane_skye": 3},
            "baselineVoters": {
                DULCE_ID: ["Basbousa 😂", "Nona"],
                "cochrane_skye": ["Basbousa 😂", "abe", "Coz"],
            },
            "devices": {
                "dev001": {
                    "name": "Sarah",
                    "picks": [DULCE_ID, "meow_14888"],
                    "updatedAt": 1797836500000,
                },
                "dev002": {
                    "name": "",
                    "picks": ["aarcs_a2000510431"],
                    "updatedAt": 1797836510000,
                },
            },
            "lastUpdated": 1797836510000,
        }

        wire = encode_compact_wire(state, active_cat_ids=active_ids)
        self.assertEqual(wire["v"], 2)
        # Adopted cat cochrane_skye should be pruned from hot cloud wire
        self.assertNotIn(cat_key5("cochrane_skye"), wire["b"])
        self.assertIn("l4098:2:Basbousa 😂,Nona", wire["b"])

        payload_bytes = len(
            json.dumps(
                {"name": CLOUD_STORE_NAME, "data": wire},
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        )
        self.assertLessEqual(payload_bytes, 850)

        decoded = decode_compact_wire({"data": wire}, key5_to_id=key5_map)
        self.assertEqual(decoded["likes"][DULCE_ID], 3)
        self.assertEqual(decoded["voters"][DULCE_ID], ["Basbousa 😂", "Nona", "Sarah"])
        self.assertEqual(decoded["likes"]["meow_14888"], 1)
        self.assertEqual(decoded["voters"]["meow_14888"], ["Sarah"])
        self.assertEqual(decoded["likes"]["aarcs_a2000510431"], 1)
        self.assertNotIn("aarcs_a2000510431", decoded["voters"])

    def test_unlike_propagation_via_newer_updated_at(self):
        cat_id = "wildrose_misty"
        key5_map = build_key5_map([cat_id])

        older = {
            "version": 2,
            "baselineLikes": {},
            "baselineVoters": {},
            "devices": {
                "abc123": {
                    "name": "Maya",
                    "picks": [cat_id],
                    "updatedAt": 1797836000000,
                }
            },
            "lastUpdated": 1797836000000,
        }
        newer_unliked = {
            "version": 2,
            "baselineLikes": {},
            "baselineVoters": {},
            "devices": {
                "abc123": {
                    "name": "Maya",
                    "picks": [],
                    "updatedAt": 1797836600000,
                }
            },
            "lastUpdated": 1797836600000,
        }

        merged = merge_vote_states(older, newer_unliked, key5_to_id=key5_map)
        self.assertEqual(merged["likes"].get(cat_id, 0), 0)
        self.assertNotIn(cat_id, merged["voters"])

    def test_baseline_voter_dedup_prevents_double_count(self):
        key5_map = build_key5_map([DULCE_ID])
        state = {
            "version": 2,
            "baselineLikes": {DULCE_ID: 2},
            "baselineVoters": {DULCE_ID: ["Basbousa 😂", "Nona"]},
            "devices": {
                "nona01": {
                    "name": "nona",
                    "picks": [DULCE_ID],
                    "updatedAt": 1797836500000,
                },
                "sarah1": {
                    "name": "Sarah",
                    "picks": [DULCE_ID],
                    "updatedAt": 1797836505000,
                },
            },
            "lastUpdated": 1797836505000,
        }
        recomputed = recompute_derived_totals(state, key5_to_id=key5_map)
        self.assertEqual(recomputed["likes"][DULCE_ID], 3)
        self.assertEqual(recomputed["voters"][DULCE_ID], ["Basbousa 😂", "Nona", "Sarah"])

    def test_encode_compact_wire_enforces_850_byte_cap(self):
        active_ids = [f"cat_active_{i}" for i in range(10)]
        devices = {}
        for i in range(40):
            devices[f"dev{i:03d}"] = {
                "name": f"FriendNumber{i}",
                "picks": active_ids,
                "updatedAt": 1797836000000 + i * 1000,
            }
        state = {
            "version": 2,
            "baselineLikes": {DULCE_ID: 2},
            "baselineVoters": {DULCE_ID: ["Basbousa 😂", "Nona"]},
            "devices": devices,
            "lastUpdated": 1797836999000,
        }
        wire = encode_compact_wire(state, active_cat_ids=[DULCE_ID] + active_ids)
        payload_bytes = len(
            json.dumps(
                {"name": CLOUD_STORE_NAME, "data": wire},
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        )
        self.assertLessEqual(payload_bytes, 850)
        # Most recent voter should be kept
        self.assertIn("dev039|FriendNumber39|", wire["d"])

    def test_sync_snapshot_preserves_adopted_history_and_updates_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot_path = os.path.join(tmp, "community_likes.json")
            cats_path = os.path.join(tmp, "cats.json")
            with open(cats_path, "w", encoding="utf-8") as f:
                json.dump({"cats": [{"id": DULCE_ID, "status": "active"}, {"id": "meow_new", "status": "active"}]}, f)

            initial_snapshot = {
                "version": 2,
                "baselineLikes": {DULCE_ID: 2, "cochrane_skye": 3},
                "baselineVoters": {DULCE_ID: ["Basbousa 😂", "Nona"], "cochrane_skye": ["Coz"]},
                "devices": {},
                "likes": {DULCE_ID: 2, "cochrane_skye": 3},
                "voters": {DULCE_ID: ["Basbousa 😂", "Nona"], "cochrane_skye": ["Coz"]},
                "lastUpdated": 1796713252000,
            }
            with open(snapshot_path, "w", encoding="utf-8") as f:
                json.dump(initial_snapshot, f)

            mock_get = MagicMock()
            mock_get.status_code = 200
            mock_get.json.return_value = {
                "data": {
                    "v": 2,
                    "b": "l4098:2:Basbousa 😂,Nona",
                    "d": f"abc123|Zoe|trj9kw|{cat_key5('meow_new')}",
                    "t": 1797836500,
                }
            }
            mock_put = MagicMock()
            mock_put.status_code = 200

            with patch("scraper.likes_sync.requests.get", return_value=mock_get), \
                 patch("scraper.likes_sync.requests.put", return_value=mock_put):
                result = sync_community_likes_snapshot(
                    snapshot_path=snapshot_path,
                    cats_json_path=cats_path,
                    sync_url="https://example.invalid/likes",
                )

            self.assertIsNotNone(result)
            # Adopted history kept in snapshot archive
            self.assertEqual(result["baselineLikes"]["cochrane_skye"], 3)
            # New active friend vote merged
            self.assertEqual(result["likes"]["meow_new"], 1)
            self.assertEqual(result["voters"]["meow_new"], ["Zoe"])


if __name__ == "__main__":
    unittest.main()
