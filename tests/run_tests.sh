#!/usr/bin/env bash
# run_tests.sh - test the filter without a printer and without CUPS.
#
# Builds synthetic raster files in many formats, runs them through
# rastertothermagull and checks the ESC/POS output. Pictures of the output
# end up in tests/out/*.pgm so you can look at them.
#
# Usage: tests/run_tests.sh

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FILTER="$HERE/../filter/rastertothermagull"
OUT="$HERE/out"
mkdir -p "$OUT"
FAILS=0

# check NAME EXPECTED_COMMANDS FILTER_OPTIONS MAKE_RASTER_ARGS...
check() {
    local name="$1" expect="$2" opts="$3"; shift 3
    python3 "$HERE/make_raster.py" "$OUT/$name.ras" "$@"
    if ! python3 "$FILTER" 1 test test 1 "$opts" "$OUT/$name.ras" \
            > "$OUT/$name.bin" 2> "$OUT/$name.log"; then
        echo "FAIL $name: filter exited with an error"; FAILS=$((FAILS + 1)); return
    fi
    local got
    got="$(python3 "$HERE/decode_escpos.py" "$OUT/$name.bin" "$OUT/$name.pgm")"
    if [[ "$got" == "$expect" ]]; then
        echo "ok   $name: $got"
    else
        echo "FAIL $name: expected '$expect', got '$got'"; FAILS=$((FAILS + 1))
    fi
}

# Default: cut after each page, blank paper trimmed top+bottom -> 300 rows/page
check v3-big      "INIT CUT@300 CUT@600 rows=600" ""  --version 3
check v3-little   "INIT CUT@300 CUT@600 rows=600" ""  --version 3 --little
check v2-big      "INIT CUT@300 CUT@600 rows=600" ""  --version 2
check v2-little   "INIT CUT@300 CUT@600 rows=600" ""  --version 2 --little
check v1          "INIT CUT@300 CUT@600 rows=600" ""  --version 1
check k-space     "INIT CUT@300 CUT@600 rows=600" ""  --space K
check v2-k-space  "INIT CUT@300 CUT@600 rows=600" ""  --version 2 --space K
check 1bit-w      "INIT CUT@300 CUT@600 rows=600" ""  --bits 1
check 1bit-k      "INIT CUT@300 CUT@600 rows=600" ""  --bits 1 --space K

# Options
check cut-job     "INIT CUT@600 rows=600"         "CutMode=Job"
check cut-none    "INIT FEED rows=600"            "CutMode=None"
check no-trim     "INIT CUT@400 CUT@800 rows=800" "TrimMode=None"
check top-trim    "INIT CUT@300 CUT@600 rows=600" ""                --blank-top 150
check top-bottom  "INIT CUT@450 CUT@900 rows=900" "TrimMode=Bottom" --blank-top 150
# 80xAuto: a long page with lots of blank paper. Even with TrimMode=None
# the filter must trim it, so the receipt is only as long as the content.
check auto-forces "INIT CUT@300 CUT@600 rows=600" "PageSize=80xAuto TrimMode=None" --blank-top 2000
check threshold   "INIT CUT@300 CUT@600 rows=600" "DitherMode=Threshold"

# The same picture must give the same bytes in every raster version
for n in v3-little v2-big v2-little v1 k-space v2-k-space; do
    cmp -s "$OUT/v3-big.bin" "$OUT/$n.bin" \
        && echo "ok   same output: v3-big == $n" \
        || { echo "FAIL output differs: v3-big vs $n"; FAILS=$((FAILS + 1)); }
done

# Wrong dpi should print, but log a warning
check dpi-203     "INIT CUT@300 CUT@600 rows=600" "" --dpi 203
grep -q "WARNING" "$OUT/dpi-203.log" \
    && echo "ok   dpi-203: warning logged" \
    || { echo "FAIL dpi-203: no warning"; FAILS=$((FAILS + 1)); }

# A missing input file must fail cleanly (exit 1, no Python traceback)
if python3 "$FILTER" 1 t t 1 "" /nonexistent 2> "$OUT/missing.log" >/dev/null; then
    echo "FAIL missing-file: exit code 0"; FAILS=$((FAILS + 1))
elif grep -q Traceback "$OUT/missing.log"; then
    echo "FAIL missing-file: traceback"; FAILS=$((FAILS + 1))
else
    echo "ok   missing-file: clean error"
fi

# Garbage input must fail cleanly too
echo "hello" > "$OUT/garbage.ras"
if python3 "$FILTER" 1 t t 1 "" "$OUT/garbage.ras" 2>/dev/null >/dev/null; then
    echo "FAIL garbage: exit code 0"; FAILS=$((FAILS + 1))
else
    echo "ok   garbage: rejected"
fi

echo
if [[ $FAILS -eq 0 ]]; then echo "All tests passed"; else echo "$FAILS test(s) failed"; fi
exit $(( FAILS > 0 ))
