"""Exports are served exclusively behind the verified HTTPS listener."""
import os
from urllib.parse import urlencode
import streamlit as st


def render_export(df):
    st.subheader("Download processed news")
    origin = os.getenv("PUBLIC_ORIGIN")
    if not origin or "id" not in df or df.empty:
        st.info("No exports available.")
        return
    st.caption("Sign in with a verified email. Up to 250 filtered articles from approved publishers.")
    ids = ",".join(str(int(i)) for i in df.id.dropna().head(250))
    for fmt in ("csv", "json"):
        st.link_button(f"Download {fmt.upper()}", f"{origin}/exports/{fmt}?" + urlencode({"ids": ids}))
