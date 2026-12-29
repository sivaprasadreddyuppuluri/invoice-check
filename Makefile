# Standard entry points: make setup | dev | test | lint | deploy.
# Extra: make check-samples (measures the accuracy on the sample invoices) and
# make test-workflow (tests the real n8n workflow with a stand-in for Gemini).
.PHONY: setup dev test test-workflow lint deploy check-samples

# The browser tests drive the app in Playwright's Chromium. On CI (GitHub Actions
# sets CI=true) its system libraries are installed too; GitHub's machines don't have them.
PLAYWRIGHT_DEPS := $(if $(CI),--with-deps,)

setup:
	uv sync
	uv run playwright install $(PLAYWRIGHT_DEPS) chromium
ifndef CI
	uv run python -m invoice_check.tools
else
	@echo "CI: skipping n8n and Qdrant, the automated tests don't need them"
endif

dev:
	uv run python -m invoice_check.run

check-samples:
	uv run python -m invoice_check.evaluate

test:
	uv run pytest

test-workflow:
	uv run pytest -m live

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run pyright

deploy:
	@echo "not deployed yet"
