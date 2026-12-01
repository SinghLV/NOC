"""Screen module for the Audit Ledger: a hash-chained, append-only log with integrity checks and a tamper demo."""
import pandas as pd
import psycopg2
import streamlit as st
from modules import data_access as db, ledger
from modules.ui_common import q, err

TAMPER_MODES = {
    "edit": "Edit one value in a block",
    "delete": "Delete a block",
    "forge": "Edit a block and rehash every later block",
}


def _short(value):
    return f"{value[:10]}…{value[-6:]}"


def _chain_view(rows, count=5):
    """The newest blocks as linked cards: each one's prev_hash is the block before's record_hash."""
    st.markdown("**Newest blocks**")
    cols = st.columns(count)
    for col, row in zip(cols, rows.tail(count).itertuples()):
        change = " → ".join("∅" if pd.isna(v) else str(v) for v in (row.old_value, row.new_value))
        col.markdown(
            f"**#{row.audit_id}** {row.entity_type} {row.entity_id}  \n{row.action}  \n{change}  \n"
            f"<small>prev `{_short(row.prev_hash)}`<br>hash `{_short(row.record_hash)}`</small>",
            unsafe_allow_html=True)


def _tamper_demo(rows):
    st.markdown("#### Tamper demo (always rolled back)")
    st.caption("Plays an attacker who owns the table: switches off the append-only trigger, changes history, runs "
               "fn_verify_audit_chain(), then rolls everything back.")
    c1, c2 = st.columns([1, 2])
    ids = rows["audit_id"].tolist()
    audit_id = c1.selectbox("Block", ids, index=len(ids) // 2)
    mode = c2.radio("Attack", list(TAMPER_MODES), format_func=TAMPER_MODES.get, horizontal=True)
    if not st.button("Run tamper demo"):
        return
    try:
        result = db.ledger_tamper(int(audit_id), mode)
    except psycopg2.Error as exc:
        err(exc)
        return
    except ValueError as exc:
        st.warning(str(exc))
        return
    valid, broken_at, checked = result["verify_during"]
    head_changed = result["head_before"] != result["head_during"]
    if not valid:
        st.error(f"Detected: the chain breaks at block #{broken_at} (checked {checked} blocks).")
    else:
        st.warning("The chain check still passes: every link is consistent.")
    if head_changed:
        st.error(f"The head hash changed from `{_short(result['head_before'][1])}` to "
                 f"`{_short(result['head_during'][1])}` although no new event was recorded. "
                 "Comparing it with a saved anchor exposes the rewrite.")
    st.markdown({
        "edit": "Changing a value changes that block's SHA-256, so its stored hash no longer matches.",
        "delete": "Removing a block leaves the next block pointing at a hash that no longer exists. Deleting the "
                  "newest block leaves no next block, so only the head-hash anchor reveals it.",
        "forge": "Rehashing every later block makes the chain consistent again. This is the limit of a hash chain on "
                 "its own; publishing the head hash somewhere the attacker cannot change (an anchor) catches it.",
    }[mode])
    valid_after = result["verify_after"][0]
    st.success(f"Rolled back. Chain check now: {'valid' if valid_after else 'BROKEN'} "
               f"({result['verify_after'][2]} blocks).")


def render():
    st.subheader("Audit Ledger")
    st.caption("Triggers on incident and alert append a row for every creation, status change and incident link. "
               "Each row stores the previous row's hash and its own SHA-256 over prev_hash | entity | id | action | "
               "old | new | time, like blocks in a blockchain. Triggers refuse UPDATE, DELETE and TRUNCATE.")
    rows = q(db.ADDON_SQL["ledger_rows"])
    if rows.empty:
        st.info("The ledger is empty. Change an incident or alert, or run python db/seed.py.")
        return
    db_valid, db_broken, db_checked = q(db.ADDON_SQL["ledger_verify"]).iloc[0]
    py_valid, py_broken, _ = ledger.verify(rows)
    head = rows.iloc[-1]

    agrees = (py_valid, py_broken) == (bool(db_valid), db_broken)
    c1, c2, c3 = st.columns(3)
    c1.metric(f"PostgreSQL check ({db_checked} blocks)", "VALID" if db_valid else f"BROKEN at #{db_broken}")
    c2.metric(f"Independent Python check ({'agrees' if agrees else 'DISAGREES'})",
              "VALID" if py_valid else f"BROKEN at #{py_broken}")
    c3.metric("Head block", f"#{head.audit_id}")
    st.markdown("**Anchor**: write down or publish the head hash. If it later changes without new events, history was rewritten.")
    st.code(head.record_hash, language="text")
    _chain_view(rows)

    st.markdown("#### Ledger")
    c1, c2 = st.columns(2)
    entity = c1.selectbox("Entity type", ["All", "INCIDENT", "ALERT"])
    view = rows if entity == "All" else rows[rows["entity_type"] == entity]
    if entity != "All":
        entity_id = c2.selectbox("Entity id", ["All"] + sorted(view["entity_id"].unique().tolist()))
        view = view if entity_id == "All" else view[view["entity_id"] == entity_id]
    st.dataframe(view, use_container_width=True, hide_index=True)

    incidents = sorted(rows.loc[rows["entity_type"] == "INCIDENT", "entity_id"].unique().tolist())
    if incidents:
        trail = db.named_queries()["12"]
        with st.expander(f"Query 12: {trail.title}"):
            incident_id = st.selectbox("Incident", incidents, key="ledger_incident")
            st.code(trail.display_sql, language="sql")
            st.dataframe(q(trail.sql, (incident_id,)), use_container_width=True, hide_index=True)

    st.markdown("#### Append-only guard")
    cols = st.columns(3)
    for col, kind in zip(cols, ("update", "delete", "truncate")):
        if col.button(f"Try {kind.upper()} on audit_log", key=f"ledger_try_{kind}"):
            refusal = db.ledger_try_change(kind)
            if refusal is None:
                st.warning(f"{kind.upper()} was not refused (rolled back anyway).")
            else:
                st.error(f"{kind.upper()} refused: {str(refusal).splitlines()[0]}")
    _tamper_demo(rows)
