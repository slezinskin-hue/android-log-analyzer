import pytest

from ala.query import QueryError, compile_query
from tests.conftest import RunLog

LOG = """
12-10 08:00:01.000   100   101 V Verbose  : hidden detail
12-10 08:00:02.000   800   820 I ActivityManager: Start proc 1420:com.example.app/u0a1 for x
12-10 08:00:03.000  1420  1420 W BtStack  : connection lost to device
12-10 08:00:04.000  1420  1421 E Bt Gatt  : GATT timeout (50% done)
12-10 08:00:05.000   815   830 I chatty   : uid=1000 identical 3 lines
12-10 08:00:06.000  1420  1420 F AndroidRuntime: FATAL EXCEPTION: main
"""


@pytest.fixture
def lines(run_log: RunLog):  # type: ignore[no-untyped-def]
    result = run_log(LOG)

    def run(query: str) -> list[str]:
        q = compile_query(query)
        rows = result.store.query_logs(q.where, q.params, 0, 100)
        return [r["tag"] for r in rows]

    return run


@pytest.mark.parametrize(
    ("query", "tags"),
    [
        ("", ["Verbose", "ActivityManager", "BtStack", "Bt Gatt", "chatty", "AndroidRuntime"]),
        ("level:E", ["Bt Gatt", "AndroidRuntime"]),
        ("level>=warning", ["BtStack", "Bt Gatt", "AndroidRuntime"]),
        ("level=I", ["ActivityManager", "chatty"]),
        ("level<i", ["Verbose"]),
        ("tag:btstack", ["BtStack"]),
        ("tag:Bt*", ["BtStack", "Bt Gatt"]),
        ('tag:"Bt Gatt"', ["Bt Gatt"]),
        ("-tag:chatty level:I", ["ActivityManager", "BtStack", "Bt Gatt", "AndroidRuntime"]),
        ("proc:com.example.*", ["BtStack", "Bt Gatt", "AndroidRuntime"]),
        ("pid:1420 tid>1420", ["Bt Gatt"]),
        ("msg:timeout", ["Bt Gatt"]),
        ('"connection lost"', ["BtStack"]),
        ("lost", ["BtStack"]),
        ("50%", ["Bt Gatt"]),
        ("/FATAL|GATT/", ["Bt Gatt", "AndroidRuntime"]),
        ("-/a/", ["BtStack", "Bt Gatt"]),  # regex is case-sensitive
        ("buffer:unknown level:F", ["AndroidRuntime"]),
        ("http://x", []),
    ],
)
def test_queries(lines, query: str, tags: list[str]) -> None:  # type: ignore[no-untyped-def]
    assert lines(query) == tags


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ('"open', "unterminated quote"),
        ("/abc", "unterminated regular expression"),
        ("/(/", "invalid regular expression"),
        ("level:X", "unknown level"),
        ("pid:abc", "needs a number"),
        ("tag>3", "only works with"),
        ("tag:", "missing value"),
    ],
)
def test_query_errors(query: str, message: str) -> None:
    with pytest.raises(QueryError, match=message):
        compile_query(query)


def test_values_are_parameters_not_sql() -> None:
    q = compile_query("tag:x'); DROP TABLE log; --")
    assert "DROP" not in q.where
    assert any("DROP" in str(p) for p in q.params)
