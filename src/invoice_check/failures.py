"""Turns technical errors from the workflow into messages that say what to do next."""

import re

AGAIN = "Start Invoice Check again with 'make dev'."

DAILY_LIMIT = (
    "If that does not help, the limit for today is reached. It starts again at about 9:00 in the "
    "morning in Germany."
)
# n8n replaces most original errors with its own short sentences, so both are listed here.
# The first pattern that fits wins.
GEMINI = [
    (
        r"api[ _]key|\b40[013]\b|bad request|authorization failed|forbidden|PERMISSION_DENIED",
        (
            "Google did not accept the request. Most likely the Gemini key is wrong. Check "
            "GEMINI_API_KEY in the file .env, or create a new key at "
            f"https://aistudio.google.com/apikey. {AGAIN}"
        ),
    ),
    (
        r"\b429\b|quota|RESOURCE_EXHAUSTED|too many requests|rate limit",
        (
            f"The free limit of Gemini is used up for now. Wait a minute and try again. {DAILY_LIMIT}"
        ),
    ),
    (
        r"\b50[0234]\b|overloaded|UNAVAILABLE|not able to process|gateway|failed to process",
        "Gemini is overloaded at the moment. Try again in a minute.",
    ),
    (
        r"ENOTFOUND|ECONN|ETIMEDOUT|fetch failed|network|timed? ?out|connection|offline",
        "Gemini cannot be reached. Check your internet connection and try again.",
    ),
    (
        r"\b404\b|not found|could not be found",
        (
            "The Gemini model used in the workflow is no longer offered. Put the name of a current "
            f"model into the file .env, after GEMINI_MODEL=. {AGAIN}"
        ),
    ),
    (
        r"required format|pars|json|schema",
        "The AI model gave an answer that could not be used. Try again.",
    ),
]
REFUSED = (
    "Google did not answer for all contract clauses, often because the free limit was reached. "
    f"Wait a minute. {AGAIN} {DAILY_LIMIT}"
)
SEARCH = [
    (r"vector dimension|dimension error", REFUSED),
    (
        r"(GoogleGenerativeAI|googleapis).*(fetch failed|ENOTFOUND|ECONN|ETIMEDOUT)",
        "Gemini cannot be reached. Check your internet connection and try again.",
    ),
    (
        r"not been loaded|doesn't exist|does not exist",
        f"The contracts have not been loaded for the search yet. {AGAIN}",
    ),
    (
        r"ECONNREFUSED|fetch failed|ECONNRESET|refused the connection",
        f"The contract search is not running. {AGAIN}",
    ),
]


def explain(step: str, error: str) -> str:
    """A message for the person at the screen. The original error belongs in the log."""
    causes = [*SEARCH, *GEMINI] if step == "search" else GEMINI
    for pattern, message in causes:
        if re.search(pattern, error, re.IGNORECASE):
            return message
    return "The check stopped because of an unexpected error. Try again."
