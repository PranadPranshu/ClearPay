import streamlit as st
from sqlalchemy.exc import SQLAlchemyError
from streamlit.errors import StreamlitSecretNotFoundError

from core.config import Settings
from core.repository import Repository
from views.dashboard import show_dashboard
from views.process_invoice import show_process_invoice
from views.procurement import show_procurement


PAGES = ("Process Invoice", "Operations Dashboard", "Procurement Data")


@st.cache_resource
def open_repository(database_url):
    repository = Repository(database_url)
    repository.initialize()
    return repository


def active_workspace(repository: Repository, start_new: bool) -> str:
    tokens = st.query_params.get_all("workspace")
    if not start_new and len(tokens) == 1 and repository.workspace_exists(tokens[0]):
        workspace_id = tokens[0]
    else:
        workspace_id = repository.create_workspace()
        st.query_params["workspace"] = workspace_id
        if tokens and not start_new:
            st.info("The workspace link is unavailable. A fresh demo workspace was opened.")

    if workspace_id != st.session_state.get("workspace_id"):
        for key in tuple(st.session_state.keys()):
            if key.startswith(("invoice_", "history_")) or key == "last_invoice_run_id":
                del st.session_state[key]
        st.session_state.workspace_id = workspace_id
    return workspace_id


def main() -> None:
    st.set_page_config(page_title="ClearPay", page_icon=":material/receipt_long:", layout="wide")
    try:
        settings = Settings.load(st.secrets)
    except StreamlitSecretNotFoundError:
        settings = Settings.load()

    with st.sidebar:
        st.title("ClearPay")
        st.caption("Accounts Payable Intelligence")
        page = st.radio("Navigation", PAGES, key="navigation")
        st.divider()
        start_new = st.button("New Demo Workspace", key="new_workspace", width="stretch")

    try:
        repository = open_repository(settings.database_url)
        workspace_id = active_workspace(repository, start_new)
        with st.sidebar:
            st.caption(f"Workspace {workspace_id[:8]}")
            st.caption("Use synthetic invoices. Anyone with this demo link can open the workspace without signing in. Keep it private.")
        if page == PAGES[0]:
            show_process_invoice(repository, workspace_id, settings)
        elif page == PAGES[1]:
            show_dashboard(repository, workspace_id)
        else:
            show_procurement(repository, workspace_id)
    except (SQLAlchemyError, ModuleNotFoundError):
        st.error("The database is unavailable. Check the database configuration and retry.")


if __name__ == "__main__":
    main()
