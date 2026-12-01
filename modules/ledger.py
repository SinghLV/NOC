"""Independent Python check of the audit ledger's SHA-256 hash chain.

It recomputes each record_hash exactly as fn_audit_hash() does in db/extensions.sql, so the viva can show
that the chain does not depend on trusting the database's own verification function.
"""
import hashlib
from datetime import timezone

import pandas as pd

GENESIS_HASH = "0" * 64


def _text(value):
    """NULL (None or pandas NaN) hashes as an empty string, like COALESCE(value, '')."""
    return "" if value is None or pd.isna(value) else str(value)


def record_hash(prev_hash, entity_type, entity_id, action, old_value, new_value, logged_at):
    """SHA-256 of prev|type|id|action|old|new|UTC time, matching fn_audit_hash()."""
    stamp = logged_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")
    text = "|".join([prev_hash, entity_type, str(entity_id), action, _text(old_value), _text(new_value), stamp])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify(rows):
    """Walk ledger rows in audit_id order; returns (is_valid, first_broken_id, rows_checked)."""
    expected_prev = GENESIS_HASH
    checked = 0
    for row in rows.itertuples(index=False):
        checked += 1
        recomputed = record_hash(row.prev_hash, row.entity_type, row.entity_id, row.action,
                                 row.old_value, row.new_value, row.logged_at.to_pydatetime())
        if row.prev_hash != expected_prev or row.record_hash != recomputed:
            return False, int(row.audit_id), checked
        expected_prev = row.record_hash
    return True, None, checked
