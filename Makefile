.PHONY: setup generate check-data demo review test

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

review:
	@$(PYTHON) -m crm.review --db out/review.sqlite interactive --set dev

test:
	@$(PYTHON) -m unittest discover -s tests -t .
