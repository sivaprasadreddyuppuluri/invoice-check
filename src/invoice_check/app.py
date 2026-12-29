"""The screens: check an invoice, see the result, decide, look back."""

import streamlit as st

from invoice_check import view
from invoice_check.client import Client, ServiceProblem
from invoice_check.config import Settings
from invoice_check.samples import load_samples
from invoice_check.storage import Run


@st.cache_resource
def client() -> Client:
    return Client(Settings())


def page_top(path: str, title: str) -> None:
    st.set_page_config(page_title=f"{title} | Invoice Check", layout="wide")
    st.html(view.STYLE)
    st.html(view.menu(path))


def check_page() -> None:
    run_id = st.query_params.get("run")
    if run_id:
        try:
            show_run(client().run(run_id))
        except ServiceProblem as problem:
            page_top("/", "No result")
            st.title("This check cannot be shown", anchor="content")
            st.error(str(problem))
            another_invoice()
    else:
        choose_invoice()


def choose_invoice() -> None:
    page_top("/", "Check an invoice")
    st.title("Check a supplier's invoice against the contract", anchor="content")
    st.write("See for every line what was billed, what was agreed, and the clause that proves it.")
    sample_column, upload_column = st.columns(2, gap="medium")
    with sample_column, st.container(border=True, height="stretch"):
        st.header("Try a sample")
        samples = load_samples(client().settings.samples_dir)
        sample = st.selectbox("Sample invoice", samples, format_func=lambda s: s.label)
        if st.button("Check this sample", type="primary"):
            start_check(sample.file.name, sample.file.read_bytes())
    with upload_column, st.container(border=True, height="stretch"):
        st.header("Upload an invoice")
        file = st.file_uploader("Invoice as PDF, up to 10 MB", type="pdf")
        if st.button("Check this file", disabled=file is None) and file:
            start_check(file.name, file.getvalue())
    st.caption(
        "The text of the invoice is sent to Google Gemini. This is a demo with made-up suppliers, "
        "so please do not upload real invoices."
    )


def start_check(file_name: str, pdf: bytes) -> None:
    try:
        with st.spinner("Reading the invoice and searching the contract. This can take a minute."):
            run = client().check(file_name, pdf)
    except ServiceProblem as problem:
        st.error(str(problem))
        return
    if run.problem:
        st.error(run.problem)
        return
    st.query_params["run"] = run.id
    st.rerun()


def show_run(run: Run) -> None:
    if run.result is None:
        page_top("/", "No result")
        st.title("This invoice could not be checked", anchor="content")
        st.text(run.file_name)
        st.error(run.problem or "This check has not finished. Please check the invoice again.")
        another_invoice()
        return
    page_top("/", view.headline(run.result))
    result_column, picture_column = st.columns([3, 2], gap="large")
    with result_column:
        st.html(view.verdict(run.result))
        st.html(view.facts(run))
        for warning in view.warnings(run.result):
            st.html(warning)
        st.header("Lines")
        st.html(view.lines(run.result))
        if run.result.e_invoice == "same":
            st.caption("This is an e-invoice. The data inside matches the printed page.")
        st.header("Your decision")
        decide(run)
    with picture_column:
        number = 1
        while picture := client().page(run.id, number):
            st.html(view.page_picture(picture, run, number))
            number += 1
    another_invoice()


def decide(run: Run) -> None:
    changing = st.session_state.get("changing") == run.id
    if run.decision and run.decided_at and not changing:
        st.html(view.decided(run))
        if run.note:
            st.text(f"Note: {run.note}")
        if st.button("Change the decision"):
            st.session_state["changing"] = run.id
            st.rerun()
        return
    with st.form("decision", border=False):
        note = st.text_area("Note (optional)", value=run.note, max_chars=1000, height=80)
        with st.container(horizontal=True):
            approved = st.form_submit_button("Approve", type="primary")
            rejected = st.form_submit_button("Reject")
    if approved or rejected:
        client().decide(run.id, "approved" if approved else "rejected", note)
        st.session_state.pop("changing", None)
        st.rerun()


def another_invoice() -> None:
    if st.button("Check another invoice"):
        st.query_params.clear()
        st.rerun()


def history_page() -> None:
    page_top("/history", "History")
    st.title("History", anchor="content")
    try:
        runs = client().runs()
    except ServiceProblem as problem:
        st.error(str(problem))
        return
    if runs:
        st.html(view.history(runs))
    else:
        st.write(
            "No invoice has been checked yet. Checked invoices and your decisions appear here."
        )


page = st.navigation(
    [
        st.Page(check_page, title="Check an invoice", default=True),
        st.Page(history_page, title="History", url_path="history"),
    ],
    position="hidden",  # view.menu replaces it
)
page.run()
