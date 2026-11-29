"""Streamlit chat for the local analytics API."""

import os
from datetime import date

import httpx
import streamlit as st


API_URL = os.environ.get("ANALYTICS_API_URL", "http://127.0.0.1:8000").rstrip("/")
EXAMPLES = (
    "What was average order value in June 2025?",
    "Show June 2025 sales by product category.",
    "What share of customers bought again in June 2025?",
)


def ask_api(question: str, as_of: date | None) -> dict:
    payload = {"question": question}
    if as_of is not None:
        payload["as_of"] = as_of.isoformat()
    try:
        response = httpx.post(
            f"{API_URL}/ask",
            json=payload,
            timeout=httpx.Timeout(100.0, connect=5.0),
            trust_env=False,
        )
        if response.status_code == 503:
            failure = response.json()
            if isinstance(failure, dict) and isinstance(failure.get("detail"), str):
                return {"status": "error", "answer": failure["detail"]}
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or "status" not in result or not isinstance(result.get("answer"), str):
            raise ValueError("Invalid analytics response")
        return result
    except httpx.TimeoutException:
        message = "The request timed out. Try again with a shorter date range."
    except httpx.RequestError:
        message = "The analytics API is unreachable. Start FastAPI and try again."
    except httpx.HTTPStatusError as error:
        message = "The analytics API could not complete the request."
        if error.response.status_code == 422:
            message = "Enter a shorter question or check the as-of date."
    except ValueError:
        message = "The analytics API returned an unreadable response."
    return {"status": "error", "answer": message}


def table_data(columns: list[str], rows: list[list]) -> dict[str, list]:
    data = {}
    for index, column in enumerate(columns):
        label = column.replace("_", " ").strip().capitalize() or "Column"
        heading = label
        suffix = 2
        while heading in data:
            heading = f"{label} ({suffix})"
            suffix += 1
        data[heading] = [row[index] for row in rows]
    return data


def show_response(result: dict) -> None:
    if result["status"] == "error":
        st.error(result["answer"])
    else:
        st.text(result["answer"])

    if result.get("rows") and result.get("columns"):
        st.dataframe(table_data(result["columns"], result["rows"]), hide_index=True, width="stretch")
    if result.get("truncated"):
        st.caption("The table shows the first 200 rows.")

    if result.get("sql") or result.get("run_id"):
        with st.expander("SQL and run details"):
            if result.get("sql"):
                st.code(result["sql"], language="sql")
            if result.get("run_id"):
                st.caption(f"Run ID {result['run_id']}")
    if result.get("sources"):
        with st.expander("Glossary sources"):
            for source in result["sources"]:
                st.markdown(f"#### {source['title']}")
                st.caption(source["id"])
                st.markdown(source["text"].split("\n\n", 2)[-1])


def main() -> None:
    st.set_page_config(page_title="E-commerce analytics", page_icon=":material/monitoring:", layout="centered")
    messages = st.session_state.setdefault("analytics_messages", [])

    with st.sidebar:
        st.header("Report settings")
        st.caption("Synthetic data from January through June 2025, UTC.")
        as_of = st.date_input(
            "As-of date",
            value=None,
            help="Sets the reference date for phrases like last month. Defaults to July 1, 2025.",
        )
        if st.button("Clear conversation", disabled=not messages):
            messages.clear()
            st.rerun()

    st.title("E-commerce analytics")
    st.caption("Explore paid sales, orders, and repeat purchases.")

    example = None
    if not messages:
        st.write("Try a question")
        for question in EXAMPLES:
            if st.button(question, width="stretch"):
                example = question

    for turn in messages:
        with st.chat_message("user"):
            st.text(turn["question"])
        with st.chat_message("assistant"):
            show_response(turn["result"])

    submitted = st.chat_input("Ask about sales, orders, or customers", max_chars=1_000)
    question = (submitted or example or "").strip()
    if question:
        request_question = question
        if messages and messages[-1]["result"]["status"] == "clarification":
            request_question = f"{messages[-1]['request_question']}\nClarification: {question}"
        with st.chat_message("user"):
            st.text(question)
        with st.spinner("Checking the data..."):
            result = ask_api(request_question, as_of)
        messages.append({"question": question, "request_question": request_question, "result": result})
        st.rerun()


if __name__ == "__main__":
    main()
