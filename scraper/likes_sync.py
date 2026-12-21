#!/usr/bin/env python3
"""Compact v2 cloud vote ledger encoder/decoder and daily snapshot sync.

Keeps the live restful-api.dev object strictly <= 850 bytes (avoiding the
service's ~1 KB HTTP 500 limit) using deterministic 5-character FNV-1a base36
cat keys and newline-delimited per-device rows, while preserving full
historical adopted-kitten records in public/data/community_likes.json.
"""

import json
import logging
import os
import re
import time
from typing import Dict, Iterable, List, Optional, Tuple

import requests

logger = logging.getLogger("bosbos_likes_sync")

CLOUD_SYNC_URL = "https://api.restful-api.dev/objects/ff808181a09d98f701a1e0ce608e33ed"
CLOUD_STORE_NAME = "bosbos_community_likes_store"
DEFAULT_SNAPSHOT_PATH = "public/data/community_likes.json"
DEFAULT_CATS_JSON_PATH = "public/data/cats.json"
DEFAULT_MAX_BYTES = 850
TOMBSTONE_TTL_MS = 14 * 24 * 60 * 60 * 1000

BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def cat_key5(cat_id: str) -> str:
    """Deterministic 5-char base36 FNV-1a hash matching public/app.js catKey5()."""
    s = str(cat_id or "").strip().lower()
    if len(s) == 5 and s.isascii() and s.isalnum():
        return s
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    out = []
    for _ in range(5):
        out.append(BASE36[h % 36])
        h //= 36
    return "".join(out)


def to_base36(value: int) -> str:
    n = max(0, int(value))
    if n == 0:
        return "0"
    digits = []
    while n > 0:
        digits.append(BASE36[n % 36])
        n //= 36
    return "".join(reversed(digits))


def from_base36(raw: str) -> int:
    s = str(raw or "").strip().lower()
    if not s:
        return 0
    try:
        return max(0, int(s, 36))
    except ValueError:
        return 0


def sanitize_voter_name(name: str, max_len: int = 20) -> str:
    cleaned = re.sub(r"[|\r\n:;,]+", " ", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len].strip()


def sanitize_device_id(dev_id: str, max_len: int = 10) -> str:
    cleaned = re.sub(r"[^a-z0-9_]", "", str(dev_id or "").strip().lower())
    return cleaned[:max_len]


def _resolve_cat_id(token: str, key5_to_id: Optional[Dict[str, str]]) -> str:
    t = str(token or "").strip()
    if not t:
        return ""
    if key5_to_id:
        tl = t.lower()
        if tl in key5_to_id:
            return key5_to_id[tl]
        k = cat_key5(t)
        if k in key5_to_id:
            return key5_to_id[k]
    return t


def _dedup_names(names: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for n in names or []:
        ns = str(n or "").strip()
        if ns and ns.lower() not in seen:
            seen.add(ns.lower())
            out.append(ns)
    return out


def _empty_state() -> dict:
    return {
        "version": 2,
        "baselineLikes": {},
        "baselineVoters": {},
        "devices": {},
        "likes": {},
        "voters": {},
        "lastUpdated": 0,
    }


def _to_ms_timestamp(raw) -> int:
    try:
        val = int(raw or 0)
    except (TypeError, ValueError):
        return 0
    if val <= 0:
        return 0
    # Treat values under 1e12 as epoch seconds.
    return val * 1000 if val < 1_000_000_000_000 else val


def decode_compact_wire(wire_data: Optional[dict], key5_to_id: Optional[Dict[str, str]] = None) -> dict:
    """Decode compact v2 wire JSON, full archive v2 JSON, or legacy v1 JSON."""
    state = _empty_state()
    if not isinstance(wire_data, dict):
        return state

    payload = wire_data.get("data") if isinstance(wire_data.get("data"), dict) else wire_data

    # Case 1: Compact flat v2 wire format {v: 2, b: "...", d: "...", t: ...}
    if payload.get("v") == 2 and any(k in payload for k in ("b", "d", "t")):
        state["lastUpdated"] = _to_ms_timestamp(payload.get("t"))
        b_raw = str(payload.get("b") or "")
        for entry in b_raw.split(";"):
            entry = entry.strip()
            if not entry:
                continue
            parts = entry.split(":", 2)
            if len(parts) < 2:
                continue
            raw_key = parts[0].strip()
            try:
                cnt = int(parts[1])
            except ValueError:
                continue
            if not raw_key or cnt <= 0:
                continue
            cid = _resolve_cat_id(raw_key, key5_to_id)
            state["baselineLikes"][cid] = max(state["baselineLikes"].get(cid, 0), cnt)
            if len(parts) == 3 and parts[2].strip():
                names = [n.strip() for n in parts[2].split(",") if n.strip()]
                existing = state["baselineVoters"].get(cid, [])
                state["baselineVoters"][cid] = _dedup_names(existing + names)

        d_raw = str(payload.get("d") or "")
        for line in d_raw.split("\n"):
            line = line.strip()
            if not line:
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            dev_id = sanitize_device_id(parts[0])
            if not dev_id:
                continue
            dev_name = sanitize_voter_name(parts[1])
            updated_ms = from_base36(parts[2]) * 1000
            picks_csv = parts[3] if len(parts) >= 4 else ""
            picks = []
            seen_picks = set()
            for tok in picks_csv.split(","):
                tok = tok.strip()
                if not tok:
                    continue
                resolved = _resolve_cat_id(tok, key5_to_id)
                rk = resolved.lower()
                if resolved and rk not in seen_picks:
                    seen_picks.add(rk)
                    picks.append(resolved)
            prev = state["devices"].get(dev_id)
            if not prev or updated_ms > prev["updatedAt"]:
                state["devices"][dev_id] = {
                    "name": dev_name,
                    "picks": picks[:60],
                    "updatedAt": updated_ms,
                }
        return recompute_derived_totals(state, key5_to_id=key5_to_id)

    # Case 2: Full v2 archive format
    if payload.get("version") == 2:
        state["lastUpdated"] = _to_ms_timestamp(payload.get("lastUpdated"))
        for k, v in (payload.get("baselineLikes") or {}).items():
            try:
                cnt = int(v or 0)
            except (TypeError, ValueError):
                continue
            if cnt > 0:
                cid = _resolve_cat_id(k, key5_to_id)
                state["baselineLikes"][cid] = max(state["baselineLikes"].get(cid, 0), cnt)

        for k, names in (payload.get("baselineVoters") or {}).items():
            if isinstance(names, list):
                cid = _resolve_cat_id(k, key5_to_id)
                existing = state["baselineVoters"].get(cid, [])
                state["baselineVoters"][cid] = _dedup_names(existing + names)

        for raw_dev_id, dev in (payload.get("devices") or {}).items():
            if not isinstance(dev, dict):
                continue
            dev_id = sanitize_device_id(raw_dev_id)
            if not dev_id:
                continue
            picks = []
            seen_picks = set()
            for p in dev.get("picks") or []:
                rp = _resolve_cat_id(p, key5_to_id)
                if rp and rp.lower() not in seen_picks:
                    seen_picks.add(rp.lower())
                    picks.append(rp)
            updated_ms = _to_ms_timestamp(dev.get("updatedAt"))
            prev = state["devices"].get(dev_id)
            if not prev or updated_ms > prev["updatedAt"]:
                state["devices"][dev_id] = {
                    "name": sanitize_voter_name(dev.get("name", "")),
                    "picks": picks[:60],
                    "updatedAt": updated_ms,
                }
        return recompute_derived_totals(state, key5_to_id=key5_to_id)

    # Case 3: Legacy v1 format {likes, voters, lastUpdated}
    state["lastUpdated"] = _to_ms_timestamp(payload.get("lastUpdated"))
    for k, v in (payload.get("likes") or {}).items():
        try:
            cnt = int(v or 0)
        except (TypeError, ValueError):
            continue
        if cnt > 0:
            cid = _resolve_cat_id(k, key5_to_id)
            state["baselineLikes"][cid] = max(state["baselineLikes"].get(cid, 0), cnt)

    for k, names in (payload.get("voters") or {}).items():
        if isinstance(names, list):
            cid = _resolve_cat_id(k, key5_to_id)
            existing = state["baselineVoters"].get(cid, [])
            state["baselineVoters"][cid] = _dedup_names(existing + names)

    return recompute_derived_totals(state, key5_to_id=key5_to_id)


def recompute_derived_totals(state: dict, key5_to_id: Optional[Dict[str, str]] = None) -> dict:
    """Recompute derived likes and voters from baseline + per-device votes."""
    baseline_likes: Dict[str, int] = {}
    for k, v in (state.get("baselineLikes") or {}).items():
        try:
            cnt = int(v or 0)
        except (TypeError, ValueError):
            continue
        if cnt > 0:
            cid = _resolve_cat_id(k, key5_to_id)
            baseline_likes[cid] = max(baseline_likes.get(cid, 0), cnt)

    baseline_voters: Dict[str, List[str]] = {}
    for k, names in (state.get("baselineVoters") or {}).items():
        if isinstance(names, list):
            cid = _resolve_cat_id(k, key5_to_id)
            dedup = _dedup_names(baseline_voters.get(cid, []) + names)
            if dedup:
                baseline_voters[cid] = dedup

    devices: Dict[str, dict] = {}
    for raw_dev_id, dev in (state.get("devices") or {}).items():
        if not isinstance(dev, dict):
            continue
        dev_id = sanitize_device_id(raw_dev_id)
        if not dev_id:
            continue
        picks = []
        seen_picks = set()
        for p in dev.get("picks") or []:
            rp = _resolve_cat_id(p, key5_to_id)
            if rp and rp.lower() not in seen_picks:
                seen_picks.add(rp.lower())
                picks.append(rp)
        devices[dev_id] = {
            "name": sanitize_voter_name(dev.get("name", "")),
            "picks": picks[:60],
            "updatedAt": _to_ms_timestamp(dev.get("updatedAt")),
        }

    all_cat_ids = set(baseline_likes.keys()) | set(baseline_voters.keys())
    for dev in devices.values():
        all_cat_ids.update(dev["picks"])

    likes: Dict[str, int] = {}
    voters: Dict[str, List[str]] = {}

    for cid in sorted(all_cat_ids):
        base_count = baseline_likes.get(cid, 0)
        base_names = list(baseline_voters.get(cid, []))
        base_names_lower = {n.lower() for n in base_names}
        names = list(base_names)
        names_lower = set(base_names_lower)
        extra_count = 0

        for dev_id in sorted(devices.keys()):
            dev = devices[dev_id]
            if cid not in dev["picks"]:
                continue
            dev_name = dev["name"]
            if dev_name and dev_name.lower() in base_names_lower:
                continue
            extra_count += 1
            if dev_name and dev_name.lower() not in names_lower:
                names_lower.add(dev_name.lower())
                names.append(dev_name)

        total = base_count + extra_count
        if total > 0:
            likes[cid] = total
        if names:
            voters[cid] = names

    return {
        "version": 2,
        "baselineLikes": baseline_likes,
        "baselineVoters": baseline_voters,
        "devices": devices,
        "likes": likes,
        "voters": voters,
        "lastUpdated": _to_ms_timestamp(state.get("lastUpdated")),
    }


def merge_vote_states(
    state_a: Optional[dict],
    state_b: Optional[dict],
    key5_to_id: Optional[Dict[str, str]] = None,
) -> dict:
    """Merge two vote states (any wire/archive/legacy shape) deterministically."""
    a = decode_compact_wire(state_a, key5_to_id=key5_to_id)
    b = decode_compact_wire(state_b, key5_to_id=key5_to_id)

    merged = _empty_state()
    merged["lastUpdated"] = max(a["lastUpdated"], b["lastUpdated"])

    for src in (a, b):
        for cid, cnt in src["baselineLikes"].items():
            merged["baselineLikes"][cid] = max(merged["baselineLikes"].get(cid, 0), cnt)
        for cid, names in src["baselineVoters"].items():
            merged["baselineVoters"][cid] = _dedup_names(merged["baselineVoters"].get(cid, []) + names)

    all_dev_ids = set(a["devices"].keys()) | set(b["devices"].keys())
    for dev_id in all_dev_ids:
        da = a["devices"].get(dev_id)
        db = b["devices"].get(dev_id)
        if da and not db:
            merged["devices"][dev_id] = da
        elif db and not da:
            merged["devices"][dev_id] = db
        elif da and db:
            if db["updatedAt"] > da["updatedAt"]:
                merged["devices"][dev_id] = db
            elif da["updatedAt"] > db["updatedAt"]:
                merged["devices"][dev_id] = da
            else:
                # Tie-breaker: prefer more picks, then non-empty name
                if len(db["picks"]) > len(da["picks"]) or (
                    len(db["picks"]) == len(da["picks"]) and db["name"] and not da["name"]
                ):
                    merged["devices"][dev_id] = db
                else:
                    merged["devices"][dev_id] = da

    return recompute_derived_totals(merged, key5_to_id=key5_to_id)


def _wire_payload_size(wire: dict) -> int:
    payload = {"name": CLOUD_STORE_NAME, "data": wire}
    return len(json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def encode_compact_wire(
    state: dict,
    active_cat_ids: Optional[Iterable[str]] = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict:
    """Encode canonical state into flat compact v2 wire format <= max_bytes."""
    canonical = recompute_derived_totals(state)
    active_keys = None
    if active_cat_ids is not None:
        active_list = [str(c) for c in active_cat_ids if c]
        if active_list:
            active_keys = {cat_key5(cid) for cid in active_list}

    # Aggregate baseline by 5-char key
    base_by_key: Dict[str, Tuple[int, List[str]]] = {}
    for cid, cnt in canonical["baselineLikes"].items():
        k5 = cat_key5(cid)
        if active_keys is not None and k5 not in active_keys:
            continue
        names = [sanitize_voter_name(n) for n in canonical["baselineVoters"].get(cid, [])]
        names = _dedup_names(names)
        if k5 in base_by_key:
            prev_cnt, prev_names = base_by_key[k5]
            base_by_key[k5] = (max(prev_cnt, cnt), _dedup_names(prev_names + names))
        else:
            base_by_key[k5] = (cnt, names)

    base_entries = []
    for k5 in sorted(base_by_key.keys()):
        cnt, names = base_by_key[k5]
        names_str = ",".join(names)
        base_entries.append((k5, cnt, names))

    def _build_b(entries) -> str:
        parts = []
        for k5, cnt, names in entries:
            if names:
                parts.append(f"{k5}:{cnt}:{','.join(names)}")
            else:
                parts.append(f"{k5}:{cnt}")
        return ";".join(parts)

    t_sec = int((canonical["lastUpdated"] or int(time.time() * 1000)) // 1000)
    b_str = _build_b(base_entries)
    wire = {"v": 2, "b": b_str, "d": "", "t": t_sec}

    # If baseline alone exceeds budget, trim voter names from baseline until it fits.
    if _wire_payload_size(wire) > max_bytes:
        trimmed_entries = [(k5, cnt, list(names)) for k5, cnt, names in base_entries]
        while _wire_payload_size(wire) > max_bytes:
            removed = False
            for idx in range(len(trimmed_entries) - 1, -1, -1):
                if trimmed_entries[idx][2]:
                    trimmed_entries[idx][2].pop()
                    removed = True
                    break
            if not removed:
                break
            wire["b"] = _build_b(trimmed_entries)

    # Prepare device lines: active-pick rows first (newest first), then recent empty tombstones
    now_ref_ms = max(canonical["lastUpdated"], int(time.time() * 1000))
    active_rows = []
    tombstone_rows = []
    for dev_id, dev in canonical["devices"].items():
        clean_id = sanitize_device_id(dev_id)
        if not clean_id:
            continue
        clean_name = sanitize_voter_name(dev.get("name", ""))
        updated_ms = _to_ms_timestamp(dev.get("updatedAt"))
        ts_b36 = to_base36(updated_ms // 1000)
        raw_keys = []
        seen_k = set()
        for p in dev.get("picks") or []:
            k5 = cat_key5(p)
            if active_keys is not None and k5 not in active_keys:
                continue
            if k5 not in seen_k:
                seen_k.add(k5)
                raw_keys.append(k5)
        line = f"{clean_id}|{clean_name}|{ts_b36}|{','.join(raw_keys)}"
        if raw_keys:
            active_rows.append((updated_ms, clean_id, line))
        elif updated_ms > 0 and (now_ref_ms - updated_ms) <= TOMBSTONE_TTL_MS:
            tombstone_rows.append((updated_ms, clean_id, line))

    active_rows.sort(key=lambda x: (-x[0], x[1]))
    tombstone_rows.sort(key=lambda x: (-x[0], x[1]))

    kept_lines: List[str] = []
    for _, _, line in active_rows + tombstone_rows:
        candidate = "\n".join(kept_lines + [line])
        wire_candidate = {"v": 2, "b": wire["b"], "d": candidate, "t": t_sec}
        if _wire_payload_size(wire_candidate) <= max_bytes:
            kept_lines.append(line)

    wire["d"] = "\n".join(kept_lines)
    return wire


def build_key5_map(cat_ids: Iterable[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for cid in cat_ids or []:
        c = str(cid or "").strip()
        if c:
            mapping[cat_key5(c)] = c
            mapping[c.lower()] = c
    return mapping


def _collect_state_ids(state: Optional[dict]) -> List[str]:
    if not isinstance(state, dict):
        return []
    payload = state.get("data") if isinstance(state.get("data"), dict) else state
    ids: List[str] = []
    for field in ("baselineLikes", "baselineVoters", "likes", "voters"):
        val = payload.get(field)
        if isinstance(val, dict):
            ids.extend(str(k) for k in val.keys())
    devices = payload.get("devices")
    if isinstance(devices, dict):
        for dev in devices.values():
            if isinstance(dev, dict):
                ids.extend(str(p) for p in (dev.get("picks") or []))
    return ids


def sync_community_likes_snapshot(
    snapshot_path: str = DEFAULT_SNAPSHOT_PATH,
    cats_json_path: str = DEFAULT_CATS_JSON_PATH,
    sync_url: str = CLOUD_SYNC_URL,
) -> Optional[dict]:
    """Sync live compact votes with public/data/community_likes.json daily snapshot.

    Never raises: logs warnings on network/IO errors so daily scraping proceeds safely.
    """
    try:
        active_cat_ids: List[str] = []
        if cats_json_path and os.path.exists(cats_json_path):
            with open(cats_json_path, "r", encoding="utf-8") as f:
                cats_data = json.load(f)
            active_cat_ids = [
                str(c["id"])
                for c in (cats_data.get("cats") or [])
                if isinstance(c, dict) and c.get("id") and (not c.get("status") or c.get("status") == "active")
            ]

        local_raw = None
        if snapshot_path and os.path.exists(snapshot_path):
            with open(snapshot_path, "r", encoding="utf-8") as f:
                local_raw = json.load(f)

        # Build key5 -> canonical cat_id mapping from active + archived IDs
        key5_to_id = build_key5_map(active_cat_ids + _collect_state_ids(local_raw))

        remote_wire = None
        remote_raw = None
        try:
            res = requests.get(sync_url, timeout=10)
            if res.status_code == 200:
                remote_raw = res.json()
                payload = remote_raw.get("data") if isinstance(remote_raw, dict) and isinstance(remote_raw.get("data"), dict) else remote_raw
                if isinstance(payload, dict) and payload.get("v") == 2:
                    remote_wire = payload
            else:
                logger.warning(f"Likes sync GET returned HTTP {res.status_code}; keeping local snapshot.")
        except Exception as exc:
            logger.warning(f"Likes sync GET skipped due to error: {exc}")

        merged = merge_vote_states(local_raw, remote_raw, key5_to_id=key5_to_id)
        compact_wire = encode_compact_wire(merged, active_cat_ids=active_cat_ids or None)
        merged_snapshot = dict(merged)
        merged_snapshot["compactWire"] = compact_wire

        os.makedirs(os.path.dirname(snapshot_path) or ".", exist_ok=True)
        with open(snapshot_path, "w", encoding="utf-8") as f:
            json.dump(merged_snapshot, f, indent=2, ensure_ascii=False)
            f.write("\n")

        # Update cloud object only if remote was readable and compact wire differs
        # (e.g. pruning newly adopted cats to free space inside the 850-byte budget).
        if remote_raw is not None and remote_wire != compact_wire:
            try:
                put_res = requests.put(
                    sync_url,
                    json={"name": CLOUD_STORE_NAME, "data": compact_wire},
                    timeout=10,
                )
                if put_res.status_code >= 400:
                    logger.warning(f"Likes sync PUT returned HTTP {put_res.status_code}.")
            except Exception as exc:
                logger.warning(f"Likes sync PUT skipped due to error: {exc}")

        return merged_snapshot
    except Exception as exc:
        logger.warning(f"Community likes snapshot sync skipped: {exc}")
        return None
