from unittest.mock import MagicMock

from elasticsearch.dsl import Search
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastapi_pagination import add_pagination
from fastapi_pagination.cursor import CursorPage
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
        return paginate(
            conn,
            Search(index="items"),
            transformer=lambda items: [item.to_dict() for item in items],
        )

    add_pagination(app)

    response = TestClient(app).get("/", params={"size": 1})

    assert response.status_code == 200
    assert response.json()["items"] == [{"id": 1}]
    conn.search.assert_called_once()
