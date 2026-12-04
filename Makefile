.PHONY: setup generate check-data demo test

PYTHON ?= python3
export PYTHONDONTWRITEBYTECODE = 1

setup:
	@echo "Nothing to install: demo, test and check-data use only the Python 3.12 standard library."

generate:
	$(PYTHON) data/generate.py

check-data:
	@$(PYTHON) -m crm.checkdata

demo:
	@$(PYTHON) -m crm.demo

test:
	@$(PYTHON) -m unittest discover -s tests -t .
