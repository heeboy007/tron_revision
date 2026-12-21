#!/bin/sh
# numbers.tex, tables.tex, figures/ 가 있는 상태에서 main.pdf 와 supplementary.pdf 를 만든다.
set -e
cd "$(dirname "$0")"
pdflatex -interaction=nonstopmode main >/dev/null || true
bibtex main >/dev/null 2>&1 || true
pdflatex -interaction=nonstopmode main >/dev/null || true
pdflatex -interaction=nonstopmode main >/dev/null || true
pdflatex -interaction=nonstopmode supplementary >/dev/null || true
pdflatex -interaction=nonstopmode supplementary >/dev/null || true
for name in main supplementary; do
    echo "$name: $(pdfinfo $name.pdf 2>/dev/null | awk '/Pages/{print $2}') pages"
    grep -E "^!|undefined" $name.log | grep -v "Font shape" | sort | uniq | head -20
done
