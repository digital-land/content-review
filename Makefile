# Build the content review pages into docs/ for GitHub Pages.

VENV   := .venv
PYTHON := $(VENV)/bin/python
SRC    := var/src
ORG    := https://github.com/digital-land
REPOS  := specification digital-land.info planning-data-design submit planning-application-data-specification

.PHONY: all sources build init format clean server

all: init sources build

init: $(VENV)/.installed

$(VENV)/.installed: requirements.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --quiet -r requirements.txt
	touch $@

# shallow clone each source repository, or fast-forward an existing clone
sources:
	@mkdir -p $(SRC)
	@for r in $(REPOS); do \
		if [ -d $(SRC)/$$r/.git ]; then \
			git -C $(SRC)/$$r pull --quiet --ff-only --depth 1; \
		else \
			git clone --quiet --depth 1 $(ORG)/$$r.git $(SRC)/$$r; \
		fi; \
	done

build: init
	$(PYTHON) bin/build.py --src $(SRC) --templates templates --data data --out docs

PORT ?= 8000

# serve docs/ locally at http://localhost:$(PORT)/
server: init
	$(PYTHON) -m http.server $(PORT) --directory docs

format: init
	$(VENV)/bin/black bin

clean:
	rm -rf docs/*.html docs/data
