.PHONY: eval-holdout setup setup-llm generate check-data demo review test eval eval-llm demo-llm cost-estimate quickstart try

# Keep command-line input paths out of make's automatic recursive export.
unexport EMAIL NOTE

PYTHON ?= python3
# Syntax-checked for Python 3.8+ and tested on 3.12.3; older interpreters get a clear message.
PYOK := $(shell $(PYTHON) -c 'import sys; print(1 if sys.version_info >= (3, 8) else 0)' 2>/dev/null)
ifneq ($(PYOK),1)
$(error approval-first-crm needs Python 3.8 or newer (tested on 3.12.3); found: $(shell $(PYTHON) --version 2>&1). Set PYTHON=/path/to/python3)
endif
export PYTHONDONTWRITEBYTECODE = 1

setup:
	@echo "Nothing to install: demo, test and check-data use only the Python standard library."

generate:
	$(PYTHON) data/generate.py

check-data:
	@$(PYTHON) -m crm.checkdata

demo:
	@$(PYTHON) -m crm.demo

quickstart: demo eval

# Pass paths literally via the environment, without expanding them as make or shell code.
try: export CRM_TRY_EMAIL := $(value EMAIL)
try: export CRM_TRY_NOTE := $(value NOTE)
try:
	@$(PYTHON) -m crm.try_email

review:
	@$(PYTHON) -m crm.review --db out/review.sqlite interactive --set dev

test:
	@$(PYTHON) -m unittest discover -s tests -t .

# Offline measurement on the frozen test set; the manifest is checked first. results/offline.json has no times or paths.
eval:
	@$(PYTHON) -m crm.eval --data-dir data --set test --manifest data/manifest.sha256 --out results/offline.json

eval-holdout:
	@$(PYTHON) -m crm.eval --data-dir . --set holdout --manifest data/holdout.sha256 --out results/holdout.json

# The optional SDK lives in the local .venv, never in the user or system Python.
LLM_PYTHON = $(if $(wildcard .venv/bin/python),.venv/bin/python,$(PYTHON))

# The model path: needs ANTHROPIC_API_KEY and the optional SDK; without them it says "not measured" and changes no file.
eval-llm:
	@$(LLM_PYTHON) -m crm.llm_cli eval

demo-llm:
	@$(LLM_PYTHON) -m crm.llm_cli demo

# No network, no key: estimates the cost of a full model run on the test set.
cost-estimate:
	@$(PYTHON) -m crm.cost_estimate

# The only target that installs anything: the optional SDK for the model path. Pin the version after the first measured run.
setup-llm:
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install anthropic
