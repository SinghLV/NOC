"""Sign-in and roles: password hashing, the password policy, lockout, the signed-in user and the idle timeout.

OPERATORs run the network (they record readings, acknowledge alerts, open and resolve incidents). MANAGERs supervise:
they see everything and change nothing, and their database connection is read-only, so PostgreSQL itself refuses a
write even if one were attempted. The SQL lives in data_access; this module holds the rules.
"""
import hashlib
import hmac
import os
import re
import time

import streamlit as st
from modules import data_access as db

ITERATIONS = 200_000
MAX_FAILED = 5        # failed attempts before the account is locked
LOCK_MINUTES = 15
IDLE_MINUTES = 30     # signed out after this long without activity
SESSION_KEY = "user"
USERNAME_RULE = re.compile(r"^[a-z][a-z0-9_.]{2,39}$")
GENERIC_FAILURE = "Wrong username or password."


def hash_password(password, salt=None, iterations=ITERATIONS):
    """A salted PBKDF2-SHA256 hash, stored as pbkdf2_sha256$iterations$salt$digest."""
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    """True when password matches the stored hash; compared in constant time."""
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def password_problems(password):
    """The password-policy rules this password breaks (an empty list means it is acceptable)."""
    rules = [
        (len(password) >= 8, "at least 8 characters"),
        (re.search(r"[A-Z]", password), "an upper-case letter"),
        (re.search(r"[a-z]", password), "a lower-case letter"),
        (re.search(r"\d", password), "a digit"),
        (re.search(r"[^A-Za-z0-9\s]", password), "a symbol such as @ or #"),
        (not re.search(r"\s", password), "no spaces"),
    ]
    return [message for ok, message in rules if not ok]


def authenticate(username, password):
    """Check a sign-in attempt; returns (user dict or None, message). Every attempt is recorded in login_event."""
    name = (username or "").strip().lower()
    if not USERNAME_RULE.match(name) or not password:
        db.record_login(name[:40] or "(blank)", False, "invalid input")
        return None, GENERIC_FAILURE
    user = db.user_for_login(name)
    if user is None or not user["is_active"]:
        db.record_login(name, False, "unknown or inactive user")
        return None, GENERIC_FAILURE
    if user["locked_minutes_left"]:
        db.record_login(name, False, "locked")
        return None, f"This account is locked for {user['locked_minutes_left']} more minute(s) after too many failed attempts."
    if not verify_password(password, user["password_hash"]):
        locked = db.record_failed_login(user["user_id"], name, MAX_FAILED, LOCK_MINUTES)
        if locked:
            return None, f"Too many failed attempts: this account is locked for {LOCK_MINUTES} minutes."
        left = MAX_FAILED - user["failed_attempts"] - 1
        return None, f"{GENERIC_FAILURE} {left} attempt(s) left before the account is locked."
    db.record_successful_login(user["user_id"], name)
    return {key: user[key] for key in ("user_id", "username", "full_name", "role")}, "Signed in."


def change_password(user_id, current, new, confirm):
    """Change the signed-in user's password after checking the current one and the policy; returns (ok, message)."""
    if new != confirm:
        return False, "The new passwords do not match."
    problems = password_problems(new)
    if problems:
        return False, "The new password needs " + ", ".join(problems) + "."
    if not verify_password(current, db.password_hash_of(user_id)):
        return False, "The current password is wrong."
    db.set_password_hash(user_id, hash_password(new))
    return True, "Password changed."


# ---------- the signed-in session ----------
def current_user():
    return st.session_state.get(SESSION_KEY)


def role():
    user = current_user()
    return user["role"] if user else None


def can_edit():
    """Only operators change data; managers supervise read-only."""
    return role() == "OPERATOR"


def sign_in(user):
    st.session_state[SESSION_KEY] = {**user, "last_seen": time.time()}


def sign_out():
    st.session_state.pop(SESSION_KEY, None)


def still_active():
    """Signs the user out after IDLE_MINUTES without activity; otherwise records this activity. Returns True if signed in."""
    user = current_user()
    if user is None:
        return False
    if time.time() - user["last_seen"] > IDLE_MINUTES * 60:
        sign_out()
        st.session_state["signed_out_reason"] = f"You were signed out after {IDLE_MINUTES} minutes without activity."
        return False
    user["last_seen"] = time.time()
    return True
