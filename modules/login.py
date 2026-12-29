"""The sign-in page shown before anything else: operators run the network, managers supervise it."""
import psycopg2
import streamlit as st
from modules import auth, theme


def render():
    _, middle, _ = st.columns([1, 1.15, 1])
    with middle:
        st.html(theme.login_header())
        reason = st.session_state.pop("signed_out_reason", None)
        if reason:
            st.info(reason)
        with st.form("sign_in", border=True):
            username = st.text_input("Username", max_chars=40, autocomplete="username")
            password = st.text_input("Password", type="password", max_chars=128, autocomplete="current-password")
            submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
        if submitted:
            try:
                user, message = auth.authenticate(username, password)
            except (psycopg2.Error, RuntimeError) as exc:
                st.error(f"Cannot reach the database: {str(exc).strip().splitlines()[0]}. Start PostgreSQL and try again.")
                return
            if user is None:
                st.error(message)
            else:
                auth.sign_in(user)
                st.rerun()
        st.caption("Operators monitor the network and handle alerts and incidents. Managers supervise with read-only "
                   "access to analysis and reports. Five wrong passwords lock an account for 15 minutes.")
