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

    assert captured["next_"] == b"cassandra:v1:" + b64encode(b"next")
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


def test_paginate_legacy_cursor(fetch_page):
    params = CursorPage.__params_type__()
    second = fetch_page(params.encode_cursor(b"\xff:two"))
    assert second.items == [2]
    assert second.previous_page is None
    assert params.decode_cursor(second.next_page) == b"three"
    assert fetch_page(second.next_page).items == [3]


def test_paginate_invalid_history(fetch_page):
    params = CursorPage.__params_type__()
    invalid = params.encode_cursor(params.decode_cursor(fetch_page().next_page) + b"!")

    with pytest.raises(HTTPException) as exc:
        fetch_page(invalid)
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
