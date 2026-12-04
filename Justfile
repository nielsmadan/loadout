[private]
default:
    @just --list

# Prepare this checkout for work: dependencies, hooks, then verify.
setup:
    @uv sync
    @lefthook install
    @just doctor

# Verify the tools and checkout state this repo needs.
doctor:
    #!/usr/bin/env bash
    set -uo pipefail
    fail=0
    need() {
        if command -v "$1" >/dev/null 2>&1; then
            printf '  ok       %s\n' "$1"
        else
            printf '  MISSING  %-12s install: %s\n' "$1" "$2"; fail=1
        fi
    }
    need uv "https://docs.astral.sh/uv/getting-started/installation/"
    [ "$fail" -eq 0 ] && printf 'Everything in place.\n'
    exit $fail

install:
    @uv tool install --reinstall --force .

install-editable:
    @uv tool install --reinstall --force --editable .

uninstall:
    @uv tool uninstall loadout

test:
    @uv run pytest -q -m "not integration and not migration_integration"

test-unit:
    @uv run pytest -q -m "not integration and not migration_integration"

test-integration:
    @uv run pytest -q -m "integration and not migration_integration"

test-migration:
    @uv run pytest -q -m migration_integration

test-all:
    @uv run pytest -q

# Every tier's tests with branch coverage; a report, not a gate.
coverage:
    @uv run pytest -q --cov --cov-report=term-missing:skip-covered

lint:
    @uv run ruff check

format:
    @uv run ruff format

typecheck:
    @uv run mypy

serve-docs:
    @uv run --group docs zensical serve -f mkdocs.yml

build-docs:
    @uv run --group docs zensical build -f mkdocs.yml --strict

build:
    @uv build

# Lock check, build, then install the wheel as an isolated uv tool and run the installation checker.
check-dist: build
    #!/usr/bin/env bash
    set -euo pipefail
    uv lock --check
    version=$(uv version --short)
    wheel="dist/loadout-${version}-py3-none-any.whl"
    if [ ! -f "$wheel" ]; then
        echo "check-dist: $wheel was not built" >&2
        exit 1
    fi
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    export UV_TOOL_DIR="$work/tool/tools" UV_TOOL_BIN_DIR="$work/tool/bin"
    uv tool install --quiet --python 3.13 "$wheel"
    "$UV_TOOL_DIR/loadout/bin/python" tests/manual/verify_installation.py "$work/tool" "$work/install-check"

# Render dist/formula/loadout.rb from HEAD's source archive, or from a release tag's GitHub archive.
render-formula tag="":
    #!/usr/bin/env bash
    set -euo pipefail
    name=loadout
    tag={{quote(tag)}}
    formula="dist/formula/$name.rb"
    mkdir -p dist/formula
    if [ -z "$tag" ]; then
        version=$(uv version --short)
        archive="$PWD/dist/formula/$name-$version.tar.gz"
        git archive --format=tar.gz --prefix="$name-$version/" -o "$archive" HEAD
        sha=$(shasum -a 256 "$archive" | cut -d' ' -f1)
        python3 {{quote(justfile_directory() / "scripts" / "homebrew.py")}} render "$version" "$sha" "$formula.tmp"
        awk -v url="file://$archive" -v version="$version" '
            /^  url / && !found { print "  url \"" url "\""; print "  version \"" version "\""; found = 1; next }
            { print }
            END { if (!found) { print "render-formula: no url line in the rendered formula" > "/dev/stderr"; exit 1 } }
        ' "$formula.tmp" > "$formula"
        rm "$formula.tmp"
    else
        work=$(mktemp -d)
        trap 'rm -rf "$work"' EXIT
        curl --fail --location --retry 3 --silent --show-error --output "$work/source.tar.gz" \
            "https://github.com/nielsmadan/$name/archive/refs/tags/$tag.tar.gz"
        sha=$(shasum -a 256 "$work/source.tar.gz" | cut -d' ' -f1)
        python3 {{quote(justfile_directory() / "scripts" / "homebrew.py")}} render "${tag#v}" "$sha" "$formula"
    fi

# Install and test dist/formula/loadout.rb through a throwaway Homebrew tap; CI only.
check-formula:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -z "${CI:-}" ]; then
        echo "check-formula installs into Homebrew, so it runs only in CI (with CI set)" >&2
        exit 1
    fi
    name=loadout
    tap="nielsmadan/$name-check"
    formula="dist/formula/$name.rb"
    if [ ! -f "$formula" ]; then
        echo "check-formula: $formula is missing; run just render-formula first" >&2
        exit 1
    fi
    cleanup() {
        brew uninstall --force "$tap/$name" > /dev/null 2>&1 || true
        brew untap --force "$tap" > /dev/null 2>&1 || true
    }
    trap cleanup EXIT
    cleanup
    brew tap-new --no-git "$tap"
    cp "$formula" "$(brew --repository "$tap")/Formula/$name.rb"
    brew install --build-from-source "$tap/$name"
    brew test "$tap/$name"

[positional-arguments]
release *args:
    @curtains "$@"

# Unit checks for local work.
check:
    @uv run ruff check
    @uv run ruff format --check
    @uv run mypy
    @uv run pytest -q -m "not integration and not migration_integration"
