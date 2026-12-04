.PHONY: setup generate check-data demo review test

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

review:
	@$(PYTHON) -m crm.review --db out/review.sqlite interactive --set dev

test:
	@$(PYTHON) -m unittest discover -s tests -t .
