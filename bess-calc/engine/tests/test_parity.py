"""Bit-parity regression: the optimised engine must reproduce the raw
per-year results of the straightforward step-by-step implementation
(reference_loop.py, saved in parity_reference.json) to within 1e-9
relative — in practice bit for bit.
"""

import json

import pytest
from parity_cases import REFERENCE_PATH, parity_cases, raw_fingerprint

from besscalc.simulate import simulate_lifetime

RTOL = 1e-9
ATOL = 1e-9  # for quantities that are exactly zero in the reference

_REFERENCE = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
_CASES = parity_cases()


def _assert_close(actual, expected, path: str) -> None:
    if isinstance(expected, dict):
        assert set(actual) == set(expected), path
        for key in expected:
            _assert_close(actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert len(actual) == len(expected), path
        for i, (a, e) in enumerate(zip(actual, expected)):
            _assert_close(a, e, f"{path}[{i}]")
    else:
        assert actual == pytest.approx(expected, rel=RTOL, abs=ATOL), path


@pytest.mark.parametrize("case_name", list(_CASES))
def test_matches_original_implementation(case_name):
    raw = simulate_lifetime(_CASES[case_name])
    _assert_close(raw_fingerprint(raw), _REFERENCE[case_name], case_name)


def test_repeated_calls_are_identical():
    """Caches must not leak state between calls."""
    req = _CASES["b_pv_battery_dk1_n1"]
    first = raw_fingerprint(simulate_lifetime(req))
    second = raw_fingerprint(simulate_lifetime(req))
    assert first == second
