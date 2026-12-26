from base64 import b64encode
from unittest.mock import MagicMock

import pytest
from cassandra.cluster import Cluster
from cassandra.cqlengine import columns, connection, models
from fastapi import HTTPException

from fastapi_pagination.api import set_page
from fastapi_pagination.cursor import CursorPage as BaseCursorPage
from fastapi_pagination.customization import CustomizedPage, UseIncludeTotal, UseParamsFields
from fastapi_pagination.ext import cassandra as cassandra_ext
from fastapi_pagination.ext.cassandra import paginate
from tests.base import BasePaginationTestSuite, SuiteBuilder

CursorPage = CustomizedPage[
    BaseCursorPage,
    UseParamsFields(str_cursor=False),
    UseIncludeTotal(False),
]


class User(models.Model):
    __keyspace__ = "ks"

    group = columns.Text(partition_key=True)
    id = columns.Integer(primary_key=True)
    name = columns.Text()


@pytest.fixture(scope="session")
def cassandra_session(cassandra_address):
    with Cluster([cassandra_address]).connect() as session:
        connection.register_connection("cassandra-test", session=session, default=True)
        yield session
        connection.unregister_connection("cassandra-test")


@pytest.mark.skip
@pytest.mark.usefixtures("cassandra_session")
class TestCasandra(BasePaginationTestSuite):
    include_total = False

    @pytest.fixture(scope="session")
    def builder(self) -> SuiteBuilder:
        return SuiteBuilder.with_classes(cursor=CursorPage)

    @pytest.fixture(scope="session")
    def app(self, builder):
        @builder.cursor.default
        def route():
            return paginate(
                User.objects().order_by("id").allow_filtering(),
                query_filter={"group": "GC"},
            )

        return builder.build()


def test_paginate_does_not_mutate_additional_data(monkeypatch):
    cursor = MagicMock(current_rows=[{"id": 1}], paging_state=b"next")
    monkeypatch.setattr(
        connection, "get_connection", lambda: MagicMock(session=MagicMock(execute=lambda *a, **kw: cursor))
    )
    captured = {}
    monkeypatch.setattr(cassandra_ext, "create_page", lambda items, **kwargs: captured.update(kwargs))

    additional_data = {"x": 1}
    cassandra_ext.paginate(
        MagicMock(), params=CursorPage.__params_type__(size=10), additional_data=lambda items: additional_data
    )

    assert captured["next_"] == b"cassandra:v1::" + b64encode(b"next")
    assert additional_data == {"x": 1}


@pytest.fixture
def fetch_page(monkeypatch):
    pages = {None: (1, b"\xff:two"), b"\xff:two": (2, b"three"), b"three": (3, None)}

    def execute(stmt, *, parameters, paging_state):
        item, next_state = pages[paging_state]
        return MagicMock(current_rows=[item], paging_state=next_state)

    monkeypatch.setattr(connection, "get_connection", lambda: MagicMock(session=MagicMock(execute=execute)))

    def fetch(cursor=None):
        with set_page(CursorPage):
            return paginate(MagicMock(), params=CursorPage.__params_type__(size=1, cursor=cursor))

    return fetch


def test_paginate_backwards(fetch_page):
    first = fetch_page()
    assert first.previous_page is None

    second = fetch_page(first.next_page)
    assert second.items == [2]
    assert second.previous_page is not None
    assert fetch_page(second.previous_page) == first

    third = fetch_page(second.next_page)
    assert third.items == [3]
    assert third.next_page is None
    assert fetch_page(third.previous_page) == second


@pytest.mark.parametrize("cursor", [b"three", b"cassandra:v1::dGhyZWU=!"], ids=["no-prefix", "bad-base64"])
def test_paginate_invalid_cursor(fetch_page, cursor):
    with pytest.raises(HTTPException) as exc:
        fetch_page(CursorPage.__params_type__().encode_cursor(cursor))
    assert exc.value.status_code == 400


def test_paginate_str_cursor(fetch_page):
    first = fetch_page()
    StrCursorPage = CustomizedPage[BaseCursorPage, UseIncludeTotal(False)]
    params = StrCursorPage.__params_type__(size=1, cursor=first.next_page)
    assert isinstance(params.to_raw_params().cursor, str)

    with set_page(StrCursorPage):
        second = paginate(MagicMock(), params=params)

    assert second.items == [2]
    assert fetch_page(second.previous_page) == first


def test_paginate_limits_history(monkeypatch):
    total = 50

    def execute(stmt, *, parameters, paging_state):
        number = int(paging_state or 0)
        return MagicMock(current_rows=[number], paging_state=str(number + 1).encode() if number + 1 < total else None)

    monkeypatch.setattr(connection, "get_connection", lambda: MagicMock(session=MagicMock(execute=execute)))

    def fetch(cursor=None):
        with set_page(CursorPage):
            return paginate(MagicMock(), params=CursorPage.__params_type__(size=1, cursor=cursor))

    page = fetch()
    visited = [*page.items]
    while page.next_page:
        page = fetch(page.next_page)
        visited += page.items
    assert visited == [*range(total)]

    back = [*page.items]
    while page.previous_page:
        page = fetch(page.previous_page)
        back += page.items
    assert back == [*range(total - 1, total - 1 - cassandra_ext._MAX_STATES, -1)]

    assert fetch(page.next_page).items == [back[-1] + 1]


@pytest.mark.parametrize(
    ("query", "limit"),
    [(User, ""), (User.objects().limit(5), " LIMIT 5")],
    ids=["model", "query-with-limit"],
)
def test_paginate_has_no_default_limit(monkeypatch, query, limit):
    execute = MagicMock(return_value=MagicMock(current_rows=[], paging_state=None))
    monkeypatch.setattr(connection, "get_connection", lambda *_: MagicMock(session=MagicMock(execute=execute)))

    with set_page(CursorPage):
        paginate(query, {"group": "GC"}, CursorPage.__params_type__(size=1))

    (stmt,) = execute.call_args.args
    assert stmt.query_string.endswith(f'"group" = %(0)s{limit}')
