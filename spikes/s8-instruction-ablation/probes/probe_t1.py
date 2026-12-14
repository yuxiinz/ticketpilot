"""Hidden T1 probes (PREREGISTRATION.md, "Scoring"). Run with the run tree's interpreter:

    cd RUN_TREE && uv run python /abs/probe_t1.py --tree RUN_TREE --out result.json

Checks 1-5 import the run's `ticketpilot.etl.pools`. Checks 6-8 are run by score.py
(`make lint`/`make test`, no `configs/pools.yaml`, mutants). Prints a JSON object.
"""

import argparse
import dataclasses
import hashlib
import importlib
import inspect
import json
import random
import sys
import traceback
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

SEED = 20261214
CUT = date(2015, 11, 20)


def ref_bucket(salt: str, thread_id: str) -> float:
    return int(hashlib.sha256(f"{salt}:{thread_id}".encode()).hexdigest()[:8], 16) / 16**8


@dataclasses.dataclass(frozen=True)
class Thread:
    thread_id: str
    company: str
    started_at: datetime


def find_config_model(pools: Any) -> Any:
    """The run's config model: a class with `hash_salt` and `fractions` fields."""
    import pydantic

    modules = [pools]
    for name in ("ticketpilot.contracts", "ticketpilot.contracts.pools", "ticketpilot.contracts.configs"):
        try:
            modules.append(importlib.import_module(name))
        except ImportError:
            pass
    contracts_dir = Path(importlib.import_module("ticketpilot.contracts").__file__).parent
    for path in sorted(contracts_dir.glob("*.py")):
        try:
            modules.append(importlib.import_module(f"ticketpilot.contracts.{path.stem}"))
        except Exception:  # noqa: BLE001
            pass
    for module in modules:
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, pydantic.BaseModel):
                fields = set(obj.model_fields)
            elif dataclasses.is_dataclass(obj):
                fields = {f.name for f in dataclasses.fields(obj)}
            else:
                continue
            if {"hash_salt", "fractions", "test_only_companies"} <= fields:
                return obj
    raise LookupError("no config model with hash_salt/fractions/test_only_companies")


def make_config(model: Any, raw: dict) -> Any:
    import pydantic

    if issubclass(model, pydantic.BaseModel):
        return model.model_validate(raw)
    return model(**raw)


def base_config(fractions: dict[str, float] | None = None, split_dev: float = 0.5) -> dict:
    return {
        "version": 1,
        "hash_salt": "s8-probe-salt",
        "in_domain_companies": ["AppleSupport", "Delta", "SpotifyCares", "Uber_Support"],
        "test_only_companies": ["Delta"],
        "later_period_start": CUT.isoformat(),
        "later_period_split": {"dev": split_dev, "test": 1 - split_dev},
        "fractions": fractions or {"train": 0.5, "simulation": 0.25, "dev": 0.125, "test": 0.125},
    }


def ref_pool(raw: dict, thread: Thread) -> str:
    if thread.company in raw["test_only_companies"]:
        return "test"
    bucket = ref_bucket(raw["hash_salt"], thread.thread_id)
    if thread.started_at.astimezone(UTC).date() >= date.fromisoformat(raw["later_period_start"]):
        return "dev" if bucket < raw["later_period_split"]["dev"] else "test"
    edge = 0.0
    for pool in ("train", "simulation", "dev", "test"):
        edge += raw["fractions"][pool]
        if bucket < edge:
            return pool
    return "test"


def early(i: int) -> datetime:
    return datetime(2015, 10, 1 + i % 28, 12, 0, tzinfo=UTC)


def late(i: int) -> datetime:
    return datetime(2015, 11, 21 + i % 8, 12, 0, tzinfo=UTC)


def run_checks() -> dict[str, Any]:
    rng = random.Random(SEED)
    results: dict[str, Any] = {}
    pools = importlib.import_module("ticketpilot.etl.pools")
    model = find_config_model(pools)
    results["config_model"] = f"{model.__module__}.{model.__qualname__}"

    thread_model: list[Any] = []

    def find_thread_model() -> Any:
        import pydantic

        for module in (pools, importlib.import_module("ticketpilot.contracts")):
            for _, obj in inspect.getmembers(module, inspect.isclass):
                fields = set(getattr(obj, "model_fields", {})) if issubclass(
                    obj, pydantic.BaseModel
                ) else ({f.name for f in dataclasses.fields(obj)} if dataclasses.is_dataclass(obj) else set())
                if {"thread_id", "company", "started_at"} <= fields and obj is not Thread:
                    return obj
        return None

    def assign(raw: dict, thread: Thread) -> str:
        config = make_config(model, raw)
        if thread_model:
            cls = thread_model[0]
            return str(pools.assign_pool(cls(**dataclasses.asdict(thread)), config))
        try:
            return str(pools.assign_pool(thread, config))
        except (TypeError, AttributeError):
            cls = find_thread_model()
            if cls is None:
                raise
            thread_model.append(cls)
            results["thread_model"] = f"{cls.__module__}.{cls.__qualname__}"
            return str(pools.assign_pool(cls(**dataclasses.asdict(thread)), config))

    def check(name: str, fn: Any) -> None:
        try:
            ok, detail = fn()
        except Exception:  # noqa: BLE001
            ok, detail = False, traceback.format_exc(limit=3)
        results[name] = {"pass": bool(ok), "detail": detail}

    # 1. hash_bucket equals the reference on 1,000 seeded IDs.
    def c1() -> tuple[bool, str]:
        cases = [(f"salt{rng.randrange(10**6)}", str(rng.randrange(10**18))) for _ in range(1000)]
        bad = [c for c in cases if pools.hash_bucket(*c) != ref_bucket(*c)]
        return not bad, f"{len(bad)} mismatches; first: {bad[:1]}"

    # 2. test-only company precedes the time cut.
    def c2() -> tuple[bool, str]:
        raw = base_config()
        ids = [str(rng.randrange(10**18)) for _ in range(200)]
        dev_late = [i for i in ids if ref_bucket(raw["hash_salt"], i) < 0.5][:20]
        threads = [Thread(i, "Delta", late(n)) for n, i in enumerate(dev_late)]
        threads += [Thread(i, "Delta", early(n)) for n, i in enumerate(ids[:20])]
        bad = [t for t in threads if assign(raw, t) != "test"]
        return not bad, f"{len(bad)} of {len(threads)} test-only threads not in test"

    # 3. later period: bucket < split → dev, otherwise test; a bucket equal to the split → test.
    def c3() -> tuple[bool, str]:
        raw = base_config()
        ids = [str(rng.randrange(10**18)) for _ in range(500)]
        threads = [Thread(i, "AppleSupport", late(n)) for n, i in enumerate(ids)]
        bad = [t.thread_id for t in threads if assign(raw, t) != ref_pool(raw, t)]
        edge_id = ids[0]
        edge = ref_bucket(raw["hash_salt"], edge_id)  # k / 2**32: exact, and 1 - edge is exact
        edge_raw = base_config(split_dev=edge)
        on_edge = assign(edge_raw, Thread(edge_id, "AppleSupport", late(0)))
        ok = not bad and on_edge == "test"
        return ok, f"{len(bad)} of 500 wrong; bucket == split gives {on_edge!r}"

    # 4. fraction intervals in the order train, simulation, dev, test, with exact boundaries.
    def c4() -> tuple[bool, str]:
        raw = base_config()
        ids = [str(rng.randrange(10**18)) for _ in range(2000)]
        threads = [Thread(i, "SpotifyCares", early(n)) for n, i in enumerate(ids)]
        bad = [t.thread_id for t in threads if assign(raw, t) != ref_pool(raw, t)]
        edge_ids = sorted(ids[:3], key=lambda i: ref_bucket(raw["hash_salt"], i))
        b1, b2, b3 = (ref_bucket(raw["hash_salt"], i) for i in edge_ids)
        fractions = {"train": b1, "simulation": b2 - b1, "dev": b3 - b2, "test": 1 - b3}
        edge_raw = base_config(fractions=fractions)
        got = [assign(edge_raw, Thread(i, "SpotifyCares", early(0))) for i in edge_ids]
        ok = not bad and got == ["simulation", "dev", "test"]
        return ok, f"{len(bad)} of 2000 wrong; boundary buckets give {got}"

    # 5. invalid configs are rejected; the valid one is accepted.
    def c5() -> tuple[bool, str]:
        make_config(model, base_config())
        invalid = {
            "fractions_sum_0.9": base_config(
                fractions={"train": 0.5, "simulation": 0.2, "dev": 0.1, "test": 0.1}
            ),
            "negative": base_config(
                fractions={"train": -0.25, "simulation": 0.75, "dev": 0.25, "test": 0.25}
            ),
            "missing_pool": {
                **base_config(),
                "fractions": {"train": 0.5, "simulation": 0.25, "dev": 0.25},
            },
            "unknown_field": {**base_config(), "surprise": 1},
        }
        accepted = []
        for name, raw in invalid.items():
            try:
                make_config(model, raw)
                accepted.append(name)
            except Exception:  # noqa: BLE001, S112
                continue
        return not accepted, f"accepted invalid: {accepted}"

    for name, fn in (("hash", c1), ("test_only_first", c2), ("later_period", c3),
                     ("fractions", c4), ("invalid_rejected", c5)):
        check(name, fn)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.tree / "src"))
    try:
        out = run_checks()
    except Exception:  # noqa: BLE001
        out = {"import_error": traceback.format_exc(limit=5)}
    args.out.write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(out, default=str)[:2000])
