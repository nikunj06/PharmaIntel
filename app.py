import streamlit as st

from src import ui

st.set_page_config(page_title="PharmaIntel", page_icon="💊", layout="wide")
st.navigation([
    st.Page(ui.overview, title="Executive overview", default=True),
    st.Page(ui.inventory, title="Inventory intelligence", url_path="inventory"),
    st.Page(ui.forecasting, title="Demand forecasting", url_path="forecasting"),
    st.Page(ui.procurement, title="Procurement", url_path="procurement"),
    st.Page(ui.impact, title="Business impact", url_path="impact"),
    st.Page(ui.settings, title="Data and settings", url_path="settings"),
]).run()
