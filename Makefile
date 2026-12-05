.PHONY: run test
run:
	./run.sh
test:
	@[ -d .venv ] || python3 -m venv .venv
	.venv/bin/pip install -q -r requirements-dev.txt
	.venv/bin/pytest -q
