from unittest.mock import MagicMock

import pytest
from elasticsearch.dsl import Document, Keyword, Search, Text
from elasticsearch.dsl.response import Response
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastapi_pagination import add_pagination, set_page
from fastapi_pagination.cursor import CursorPage, CursorParams
from fastapi_pagination.ext.elasticsearch import paginate


def test_cursor_first_page_uses_passed_connection():
    conn = MagicMock()
    conn.search.return_value.body = {
        "_scroll_id": "scroll-1",
        "hits": {"total": {"value": 1, "relation": "eq"}, "hits": [{"_source": {"id": 1}}]},
    }

    app = FastAPI()

    @app.get("/", response_model=CursorPage[dict])
    def route():
        # no "default" connection is registered, so the search has to run on ``conn``
        return paginate(conn, Search(index="items"))

    add_pagination(app)

    response = TestClient(app).get("/", params={"size": 1})

    assert response.status_code == 200
    assert response.json()["items"] == [{"id": 1}]
    conn.search.assert_called_once()


def test_cursor_first_page_returns_plain_items():
    conn = MagicMock()
    query = MagicMock(spec=Search)
    response = Response(
        Search(),
        {
            "_scroll_id": "next",
            "hits": {"total": {"value": 1}, "hits": [{"_id": "1", "_index": "i", "_source": {"a": 1}}]},
        },
    )
    query.using.return_value.params.return_value.extra.return_value.execute.return_value = response

    with set_page(CursorPage):
        page = paginate(conn, query, CursorParams(size=1))

    assert page.items == [{"a": 1}]
    assert page.next_page is not None


class _Doc(Document):
    note = Text()
    tags = Keyword(multi=True)

    class Index:
        name = "items"


@pytest.mark.parametrize("query", [Search(index="items"), _Doc.search()], ids=["search", "document"])
def test_cursor_pages_return_same_items(query):
    source = {"id": 1, "note": None, "tags": []}
    body = {
        "_scroll_id": "scroll-1",
        "hits": {"total": {"value": 2, "relation": "eq"}, "hits": [{"_index": "items", "_id": "1", "_source": source}]},
    }
    conn = MagicMock()
    conn.search.return_value.body = body
    conn.scroll.return_value = body

    with set_page(CursorPage):
        first = paginate(conn, query, CursorParams(size=1))
        second = paginate(conn, query, CursorParams(size=1, cursor=first.next_page))

    assert first.items == [source]
    assert second.items == [source]


@pytest.mark.parametrize(
    ("hits", "size"),
    [
        ([{"_source": {"id": 1}}], 2),
        ([], 1),
    ],
    ids=["partial-page", "empty-page"],
)
def test_cursor_last_page_has_no_next_page(hits, size):
    conn = MagicMock()
    query = MagicMock(spec=Search)
    response = Response(
        Search(),
        {
            "_scroll_id": "next",
            "hits": {"total": {"value": len(hits)}, "hits": hits},
        },
    )
    query.using.return_value.params.return_value.extra.return_value.execute.return_value = response

    with set_page(CursorPage):
        page = paginate(conn, query, CursorParams(size=size))

    assert len(page.items) == len(hits)
    assert page.next_page is None


def test_cursor_empty_scroll_page_has_no_next_page():
    conn = MagicMock()
    conn.scroll.return_value = {"_scroll_id": "next", "hits": {"hits": []}}
    query = MagicMock(spec=Search)

    with set_page(CursorPage):
        page = paginate(
            conn,
            query,
            CursorParams(size=1, cursor=CursorParams().encode_cursor("scroll-1")),
        )

    assert page.items == []
    assert page.next_page is None
