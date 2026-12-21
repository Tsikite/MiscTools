"""Entry point for the Streamlit tools site."""

import streamlit as st


def home() -> None:
    st.title("MiscTools")
    st.page_link(
        "tool_pages/electricity.py",
        label="Electricity Analysis",
        icon=":material/monitoring:",
    )
    st.caption("Analyze interval-energy CSVs, compare periods, and explore usage patterns.")


if __name__ == "__main__":
    home_page = st.Page(home, title="MiscTools", icon=":material/home:", default=True)
    electricity_page = st.Page(
        "tool_pages/electricity.py",
        title="Electricity Analysis",
        icon=":material/monitoring:",
        url_path="electricity",
    )
    st.navigation({"": [home_page], "Tools": [electricity_page]}).run()
