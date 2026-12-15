"""B1 Spark local session and the Spark adapter of the leakage checker."""

import os
import shutil
from collections.abc import Iterator

import pytest

from ticketpilot.etl.common import (
    LeakageRow,
    LeakageViolation,
    check_leakage,
    check_leakage_frame,
    spark_session,
)

HAS_JAVA = bool(shutil.which("java") or os.environ.get("JAVA_HOME"))
needs_java = pytest.mark.skipif(
    not HAS_JAVA, reason="PySpark needs a Java runtime (JDK 17); none found on PATH or JAVA_HOME"
)

if HAS_JAVA:  # keep the import light when Spark cannot run
    from pyspark.sql import SparkSession


@pytest.fixture(scope="module")
def spark() -> Iterator["SparkSession"]:
    session = spark_session("ticketpilot-b1-tests", master="local[1]")
    yield session
    session.stop()


def test_session_refuses_cluster_masters() -> None:
    with pytest.raises(ValueError, match="local"):
        spark_session(master="spark://example:7077")


def test_session_refuses_a_non_utc_time_zone() -> None:
    with pytest.raises(ValueError, match="UTC"):
        spark_session(conf={"spark.sql.session.timeZone": "Europe/London"})


@needs_java
def test_session_is_local_utc_and_loopback(spark: "SparkSession") -> None:
    conf = spark.sparkContext.getConf()
    assert spark.sparkContext.master == "local[1]"
    assert spark.conf.get("spark.sql.session.timeZone") == "UTC"
    assert conf.get("spark.driver.host") == "127.0.0.1"
    assert conf.get("spark.driver.bindAddress") == "127.0.0.1"


ROWS = [
    LeakageRow("t1:2", "t1", "train", ("c1",)),
    LeakageRow("t1:4", "t1", "train", ("c1", "c5")),
    LeakageRow("t2", "t2", "dev", ("c1",)),
    LeakageRow("t3", "t3", "test", ("c1",)),
    LeakageRow("t4", "t4", "simulation", ()),
]
SCHEMA = "item_id string, thread_id string, pool string, dup_clusters array<string>"


@needs_java
def test_frame_check_matches_the_python_check(spark: "SparkSession") -> None:
    frame = spark.createDataFrame(
        [(r.item_id, r.thread_id, r.pool, list(r.clusters)) for r in ROWS], SCHEMA
    )
    assert check_leakage_frame(frame, protected_pools={"test"}) == check_leakage(
        ROWS, protected_pools={"test"}
    )


@needs_java
def test_frame_check_fails_on_an_injected_leak(spark: "SparkSession") -> None:
    leaked = [*ROWS, LeakageRow("t4:9", "t4", "dev", ("c7",))]  # thread t4 in two pools
    frame = spark.createDataFrame(
        [(r.item_id, r.thread_id, r.pool, list(r.clusters)) for r in leaked], SCHEMA
    )
    with pytest.raises(LeakageViolation) as raised:
        check_leakage_frame(frame, protected_pools={"test"})
    assert raised.value.result.thread_conflicts == 1


@needs_java
def test_frame_check_accepts_a_single_cluster_column(spark: "SparkSession") -> None:
    frame = spark.createDataFrame(
        [("b1", "train", "k1"), ("b2", "test", "k1"), ("b3", "dev", None)],
        "id string, split string, dup_cluster string",
    )
    result = check_leakage_frame(
        frame,
        protected_pools={"test"},
        item_col="id",
        thread_col="id",
        pool_col="split",
        clusters_col="dup_cluster",
    )
    assert [e.candidate_id for e in result.excluded] == ["b1"]
    assert result.clusters_checked == 1
