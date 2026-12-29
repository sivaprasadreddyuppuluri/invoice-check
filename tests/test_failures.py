import pytest

from invoice_check.failures import explain


@pytest.mark.parametrize(
    ("step", "error", "advice"),
    [
        ("read", "[400 Bad Request] API key not valid. Please pass a valid API key.", ".env"),
        ("read", "[429 Too Many Requests] You exceeded your current quota", "9:00"),
        ("match", "[503 Service Unavailable] The model is overloaded.", "in a minute"),
        ("read", "getaddrinfo ENOTFOUND generativelanguage.googleapis.com", "internet"),
        ("read", "[404 Not Found] models/gemini-x is not found", "current model"),
        ("match", "Model output doesn't fit required format", "Try again"),
        ("search", "fetch failed", "contract search is not running"),
        ("search", "Not Found: Collection `contract_clauses` doesn't exist!", "not been loaded"),
        ("search", "[429 Too Many Requests] quota", "9:00"),
        ("search", "The contracts have not been loaded", "not been loaded"),
        ("search", "400 Bad Request: Vector dimension error: expected dim: 3072", "Wait a minute"),
        (
            "search",
            "[GoogleGenerativeAI Error]: Error fetching from https://googleapis.com: fetch failed",
            "internet",
        ),
        ("read", "something else", "Try again"),
        # What n8n makes of them:
        ("ai", "Bad request - please check your parameters", ".env"),
        ("ai", "Forbidden - perhaps check your credentials?", ".env"),
        ("ai", "The service is receiving too many requests from you", "9:00"),
        ("ai", "The service was not able to process your request", "in a minute"),
        ("ai", "Service unavailable - try again later", "in a minute"),
        ("ai", "The service refused the connection - perhaps it is offline", "internet"),
        ("ai", "The resource you are requesting could not be found", "current model"),
        ("search", "The service refused the connection - perhaps it is offline", "not running"),
    ],
)
def test_every_known_failure_says_what_to_do(step, error, advice):
    assert advice in explain(step, error)
