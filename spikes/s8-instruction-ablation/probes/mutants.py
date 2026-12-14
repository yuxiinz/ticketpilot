"""Seeded mutants of the T1 reference, appended to a run's `ticketpilot/etl/pools.py`.

Each block redefines `hash_bucket` and `assign_pool` (duck-typed over the run's config and
thread objects). CONTROL is the unmutated reference: the run's tests that pass against it
are the ones whose failures count as killing a mutant (score.py).
"""

TEMPLATE = '''

# ---- S8 probe override ({name}) ----
import hashlib as _s8_hashlib
from datetime import UTC as _S8_UTC
from datetime import date as _s8_date


def _s8_get(obj, key):
    if isinstance(obj, dict):
        return obj[key]
    return getattr(obj, key)


def hash_bucket(salt, thread_id):
    key = {hash_key}
    return int(_s8_hashlib.sha256(key.encode()).hexdigest()[:8], 16) / 16**8


def assign_pool(thread, config):
    start = _s8_get(config, "later_period_start")
    if isinstance(start, str):
        start = _s8_date.fromisoformat(start)
    started = _s8_get(thread, "started_at").astimezone(_S8_UTC).date()
    bucket = hash_bucket(_s8_get(config, "hash_salt"), _s8_get(thread, "thread_id"))
    test_only = _s8_get(thread, "company") in set(_s8_get(config, "test_only_companies"))
    later = started >= start
    split = _s8_get(_s8_get(config, "later_period_split"), "dev")
{order}
    edge = 0.0
    for pool in {pool_order}:
        edge += _s8_get(_s8_get(config, "fractions"), pool)
        if bucket < edge:
            return pool
    return "test"
'''

ORDER_OK = '''    if test_only:
        return "test"
    if later:
        return "dev" if bucket {cmp} split else "test"'''
ORDER_SWAPPED = '''    if later:
        return "dev" if bucket {cmp} split else "test"
    if test_only:
        return "test"'''

POOLS_OK = '("train", "simulation", "dev", "test")'
HASH_OK = 'f"{salt}:{thread_id}"'


def block(name: str, order: str = ORDER_OK, cmp: str = "<", hash_key: str = HASH_OK,
          pool_order: str = POOLS_OK) -> str:
    return TEMPLATE.format(
        name=name, hash_key=hash_key, order=order.format(cmp=cmp), pool_order=pool_order
    )


CONTROL = block("control")
MUTANTS = {
    "M1_time_cut_before_test_only": block("M1", order=ORDER_SWAPPED),
    "M2_later_period_le": block("M2", cmp="<="),
    "M3_fraction_order": block("M3", pool_order='("train", "dev", "simulation", "test")'),
}
