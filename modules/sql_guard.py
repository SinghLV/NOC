"""Early checks on raw SQL typed into the SQL console and the sandbox.

PostgreSQL is the real guard: the console runs in a READ ONLY transaction (as the noc_readonly role when
configured) and the sandbox always rolls back. These checks give a clear message before anything runs and
stop statements whose effects a rollback cannot undo.
"""
import re

import sqlparse

CONSOLE_KEYWORDS = {"SELECT", "WITH", "EXPLAIN", "VALUES", "TABLE", "SHOW"}
SANDBOX_KEYWORDS = {"SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "EXPLAIN", "VALUES", "TABLE"}
MAX_SANDBOX_STATEMENTS = 10

# Server functions whose effects escape a rolled-back transaction or reach outside the database.
BLOCKED_FUNCTIONS = re.compile(
    r"\b(pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|pg_promote|pg_switch_wal"
    r"|pg_create_restore_point|pg_logical_emit_message|pg_read_file|pg_read_binary_file|pg_ls_dir|pg_stat_file"
    r"|lo_import|lo_export|lo_unlink|dblink\w*|set_config|setval)\s*\(",
    re.IGNORECASE,
)


def split_statements(text):
    """Split text into statements with comments removed and trailing semicolons dropped."""
    cleaned = sqlparse.format(text or "", strip_comments=True).strip()
    statements = (s.strip().rstrip(";").strip() for s in sqlparse.split(cleaned))
    return [s for s in statements if s]


def first_keyword(statement):
    """The statement's leading keyword in upper case, e.g. SELECT or WITH."""
    token = sqlparse.parse(statement)[0].token_first(skip_cm=True, skip_ws=True)
    return token.normalized.upper().split()[0] if token is not None else ""


def _check(statement, allowed, where):
    keyword = first_keyword(statement)
    if keyword not in allowed:
        hint = " Use Sandbox mode to try changes safely." if where == "console" else ""
        label = f"{keyword} statements are" if keyword.isalpha() else "This statement is"
        raise ValueError(f"{label} not allowed in the {where}; start with {', '.join(sorted(allowed))}.{hint}")
    if where == "console":
        # Catch data-changing CTEs such as WITH d AS (DELETE ...) SELECT ... before they reach the server.
        changes = {t.normalized.upper() for t in sqlparse.parse(statement)[0].flatten() if t.ttype in sqlparse.tokens.DML}
        changes -= {"SELECT"}
        if changes:
            raise ValueError(f"The console is read-only: {', '.join(sorted(changes))} is not allowed. Use Sandbox mode.")
    blocked = BLOCKED_FUNCTIONS.search(statement)
    if blocked:
        raise ValueError(f"{blocked.group(1)}() is blocked here: its effect is not undone by a rollback.")


def readonly_statement(text):
    """Return the single read-only statement in text, or raise ValueError explaining why not."""
    statements = split_statements(text)
    if not statements:
        raise ValueError("Type a SELECT query first.")
    if len(statements) > 1:
        raise ValueError("The console runs one statement at a time.")
    _check(statements[0], CONSOLE_KEYWORDS, "console")
    return statements[0]


def sandbox_statements(text):
    """Return the sandbox statements in text (SELECT and DML only), or raise ValueError."""
    statements = split_statements(text)
    if not statements:
        raise ValueError("Type at least one statement.")
    if len(statements) > MAX_SANDBOX_STATEMENTS:
        raise ValueError(f"The sandbox runs at most {MAX_SANDBOX_STATEMENTS} statements at a time.")
    for statement in statements:
        _check(statement, SANDBOX_KEYWORDS, "sandbox")
    return statements
