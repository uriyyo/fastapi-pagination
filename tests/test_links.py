from typing import Any

import pytest
from fastapi import Depends, FastAPI, Query, Response, status
from fastapi.testclient import TestClient
from pydantic import BaseModel

from fastapi_pagination import add_pagination, paginate, pagination_ctx
from fastapi_pagination.customization import CustomizedPage, UseIncludeTotal, UseParamsFields
from fastapi_pagination.default import Page as BasePage
from fastapi_pagination.limit_offset import LimitOffsetPage as BaseLimitOffsetPage
from fastapi_pagination.links import (
    LimitOffsetPage,
    Page,
    UseHeaderLinks,
    UseLimitOffsetHeaderLinks,
    UseLimitOffsetLinks,
    UseLinks,
)

app = FastAPI()
client = TestClient(app)

PageDefaultLinks = CustomizedPage[
    Page,
    UseHeaderLinks(),
]

PageLimitOffsetHeaderLinks = CustomizedPage[
    LimitOffsetPage,
    UseLimitOffsetHeaderLinks(),
]

PageLimitOffsetNoTotal = CustomizedPage[
    LimitOffsetPage,
    UseIncludeTotal(False),
]

PageLimitOffsetHeaderNoTotal = CustomizedPage[
    LimitOffsetPage,
    UseIncludeTotal(False),
    UseLimitOffsetHeaderLinks(),
]


@app.get("/default", response_model=Page[int])
@app.get("/limit-offset", response_model=LimitOffsetPage[int])
@app.get("/default-header-links", response_model=PageDefaultLinks[int])
@app.get("/limit-offset-header-links", response_model=PageLimitOffsetHeaderLinks[int])
async def route_1():
    return paginate([*range(200)])


@app.get("/default-empty", response_model=Page[int])
@app.get("/default-header-links-empty", response_model=PageDefaultLinks[int])
@app.get("/limit-offset-empty", response_model=LimitOffsetPage[int])
@app.get("/limit-offset-header-links-empty", response_model=PageLimitOffsetHeaderLinks[int])
async def route_2():
    return paginate([])


@app.get("/limit-offset-small", response_model=LimitOffsetPage[int])
@app.get("/limit-offset-header-links-small", response_model=PageLimitOffsetHeaderLinks[int])
async def route_small():
    return paginate([0, 1, 2])


@app.get("/limit-offset-no-total", response_model=PageLimitOffsetNoTotal[int])
@app.get("/limit-offset-header-links-no-total", response_model=PageLimitOffsetHeaderNoTotal[int])
async def route_no_total():
    return paginate([*range(200)])


@app.get("/limit-offset-no-total-small", response_model=PageLimitOffsetNoTotal[int])
@app.get("/limit-offset-header-links-no-total-small", response_model=PageLimitOffsetHeaderNoTotal[int])
async def route_no_total_small():
    return paginate([0, 1, 2])


class MySchemaPage(BaseModel):
    page: Page[Any]


class MySchemaLimitOffset(BaseModel):
    page: LimitOffsetPage[Any]


@app.get(
    "/revalidate/default",
    dependencies=[Depends(pagination_ctx(Page[int]))],
    response_model=MySchemaPage,
)
@app.get(
    "/revalidate/limit-offset",
    dependencies=[Depends(pagination_ctx(LimitOffsetPage[int]))],
    response_model=MySchemaLimitOffset,
)
async def route_3():
    page = paginate([*range(10)])
    return {"page": page}


add_pagination(app)


@pytest.mark.parametrize(
    ("self", "prev", "next", "first", "last"),
    [
        (
            "/default",
            None,
            "/default?page=2",
            "/default?page=1",
            "/default?page=4",
        ),
        (
            "/default?page=2",
            "/default?page=1",
            "/default?page=3",
            "/default?page=1",
            "/default?page=4",
        ),
        (
            "/default?page=4",
            "/default?page=3",
            None,
            "/default?page=1",
            "/default?page=4",
        ),
        (
            "/default-empty",
            None,
            None,
            "/default-empty?page=1",
            "/default-empty?page=1",
        ),
        (
            "/limit-offset",
            None,
            "/limit-offset?offset=50",
            "/limit-offset?offset=0",
            "/limit-offset?offset=150",
        ),
        (
            "/limit-offset?offset=100",
            "/limit-offset?offset=50",
            "/limit-offset?offset=150",
            "/limit-offset?offset=0",
            "/limit-offset?offset=150",
        ),
        (
            "/limit-offset?offset=150",
            "/limit-offset?offset=100",
            None,
            "/limit-offset?offset=0",
            "/limit-offset?offset=150",
        ),
        (
            "/limit-offset?limit=30&offset=50",
            "/limit-offset?limit=30&offset=20",
            "/limit-offset?limit=30&offset=80",
            "/limit-offset?limit=30&offset=0",
            "/limit-offset?limit=30&offset=170",
        ),
        (
            "/limit-offset-no-total",
            None,
            "/limit-offset-no-total?offset=50",
            "/limit-offset-no-total?offset=0",
            None,
        ),
        (
            "/limit-offset-no-total-small",
            None,
            None,
            "/limit-offset-no-total-small?offset=0",
            None,
        ),
    ],
    ids=[
        "default-first",
        "default-middle",
        "default-last",
        "default-empty",
        "limit-offset-first",
        "limit-offset-middle",
        "limit-offset-last",
        "limit-offset-custom-offset",
        "limit-offset-no-total",
        "limit-offset-no-total-small",
    ],
)
def test_links(self, prev, next, first, last):  # noqa: A002
    response = client.get(self)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["links"] == {
        "self": self,
        "prev": prev,
        "next": next,
        "first": first,
        "last": last,
    }


@pytest.mark.parametrize(
    ("self", "prev", "next", "first", "last"),
    [
        (
            "/default-header-links",
            None,
            "/default-header-links?page=2",
            "/default-header-links?page=1",
            "/default-header-links?page=4",
        ),
        (
            "/default-header-links?page=2",
            "/default-header-links?page=1",
            "/default-header-links?page=3",
            "/default-header-links?page=1",
            "/default-header-links?page=4",
        ),
        (
            "/default-header-links?page=4",
            "/default-header-links?page=3",
            None,
            "/default-header-links?page=1",
            "/default-header-links?page=4",
        ),
        (
            "/default-header-links-empty",
            None,
            None,
            "/default-header-links-empty?page=1",
            "/default-header-links-empty?page=1",
        ),
        (
            "/limit-offset-header-links",
            None,
            "/limit-offset-header-links?offset=50",
            "/limit-offset-header-links?offset=0",
            "/limit-offset-header-links?offset=150",
        ),
        (
            "/limit-offset-header-links?offset=100",
            "/limit-offset-header-links?offset=50",
            "/limit-offset-header-links?offset=150",
            "/limit-offset-header-links?offset=0",
            "/limit-offset-header-links?offset=150",
        ),
        (
            "/limit-offset-header-links?offset=150",
            "/limit-offset-header-links?offset=100",
            None,
            "/limit-offset-header-links?offset=0",
            "/limit-offset-header-links?offset=150",
        ),
        (
            "/limit-offset-header-links?limit=30&offset=50",
            "/limit-offset-header-links?limit=30&offset=20",
            "/limit-offset-header-links?limit=30&offset=80",
            "/limit-offset-header-links?limit=30&offset=0",
            "/limit-offset-header-links?limit=30&offset=170",
        ),
        (
            "/limit-offset-header-links-no-total",
            None,
            "/limit-offset-header-links-no-total?offset=50",
            "/limit-offset-header-links-no-total?offset=0",
            None,
        ),
        (
            "/limit-offset-header-links-no-total-small",
            None,
            None,
            "/limit-offset-header-links-no-total-small?offset=0",
            None,
        ),
    ],
    ids=[
        "default-header-links-first",
        "default-header-links-middle",
        "default-header-links-last",
        "default-header-links-empty",
        "limit-offset-header-links-first",
        "limit-offset-header-links-middle",
        "limit-offset-header-links-last",
        "limit-offset-header-links-custom-offset",
        "limit-offset-header-links-no-total",
        "limit-offset-header-links-no-total-small",
    ],
)
def test_header_links(self, prev, next, first, last):  # noqa: A002
    parts = []
    if first:
        parts.append(f'<{first}>; rel="first"')
    if last:
        parts.append(f'<{last}>; rel="last"')
    if next:
        parts.append(f'<{next}>; rel="next"')
    if prev:
        parts.append(f'<{prev}>; rel="prev"')

    response = client.get(self)

    assert response.status_code == status.HTTP_200_OK
    assert response.headers.get("link") is not None
    assert response.headers.get("link") == ", ".join(parts)


@pytest.mark.parametrize("header_links", [False, True], ids=["body", "header"])
@pytest.mark.parametrize(
    ("suffix", "limit", "offset", "last_offset", "last_items"),
    [
        ("-empty", 10, 0, 0, []),
        ("-empty", 10, 4, 0, []),
        ("-small", 10, 0, 0, [0, 1, 2]),
        ("-small", 10, 3, 0, [0, 1, 2]),
        ("-small", 10, 4, 0, [0, 1, 2]),
        ("-small", 10, 13, 0, [0, 1, 2]),
        ("-small", 10, 10, 0, [0, 1, 2]),
        ("", 30, 50, 170, [*range(170, 200)]),
        ("", 30, 10000, 190, [*range(190, 200)]),
    ],
    ids=[
        "empty",
        "empty-nonzero-offset",
        "small-first",
        "offset-at-total",
        "offset-beyond-total",
        "offset-beyond-total-same-remainder",
        "offset-beyond-total-aligned",
        "nonaligned-offset",
        "nonaligned-offset-beyond-total",
    ],
)
def test_limit_offset_last_link_is_followable(header_links, suffix, limit, offset, last_offset, last_items):
    path = f"/limit-offset{'-header-links' if header_links else ''}{suffix}"
    response = client.get(f"{path}?limit={limit}&offset={offset}&filter=kept")

    assert response.status_code == status.HTTP_200_OK
    last = response.links["last"]["url"] if header_links else response.json()["links"]["last"]
    assert last == f"{path}?limit={limit}&filter=kept&offset={last_offset}"

    last_response = client.get(last)
    assert last_response.status_code == status.HTTP_200_OK
    assert last_response.json()["items"] == last_items


@pytest.mark.parametrize("only_path", [True, False], ids=["relative", "absolute"])
def test_encoded_pagination_path(only_path):
    page = CustomizedPage[
        BaseLimitOffsetPage[int],
        UseLimitOffsetLinks(only_path=only_path),
        UseLimitOffsetHeaderLinks(only_path=only_path),
    ]
    app = FastAPI()

    @app.get("/items/{category}", response_model=page)
    async def route(category: str):
        assert category == "東京 #1"
        return paginate([1, 2])

    add_pagination(app)
    with TestClient(app) as client:
        path = "/items/%E6%9D%B1%E4%BA%AC%20%231?limit=1"
        response = client.get(path)
        prefix = "" if only_path else "http://testserver"
        links = response.json()["links"]
        assert links["self"] == f"{prefix}{path}"
        assert links["next"] == response.links["next"]["url"] == f"{prefix}{path}&offset=1"
        assert client.get(links["next"]).json()["items"] == [2]


@pytest.mark.parametrize("header_links", [False, True], ids=["body", "header"])
@pytest.mark.parametrize("only_path", [None, True, False], ids=["default", "relative", "absolute"])
@pytest.mark.parametrize(
    ("total", "offset", "prev_offset", "next_offset", "last_offset"),
    [
        (200, 0, None, 50, 150),
        (200, 100, 50, 150, 150),
        (200, 150, 100, None, 150),
        (0, 0, None, None, 0),
        (200, 20, 0, 70, 170),
    ],
    ids=["first", "middle", "last", "empty", "unaligned"],
)
def test_limit_offset_links_only_path(header_links, only_path, total, offset, prev_offset, next_offset, last_offset):
    customizer = UseLimitOffsetHeaderLinks if header_links else UseLimitOffsetLinks
    page = CustomizedPage[
        BaseLimitOffsetPage[int],
        customizer() if only_path is None else customizer(only_path=only_path),
    ]
    app = FastAPI()

    @app.get("/items", response_model=page)
    async def route():
        return paginate([*range(total)])

    add_pagination(app)
    with TestClient(app, base_url="https://example.test:8443") as client:
        path = f"/items?limit=50&offset={offset}&filter=kept"
        response = client.get(path)
        assert response.status_code == status.HTTP_200_OK

        prefix = "https://example.test:8443" if only_path is False else ""
        link = f"{prefix}/items?limit=50&filter=kept&offset="
        expected = {
            "self": f"{prefix}{path}",
            "first": f"{link}0",
            "last": f"{link}{last_offset}",
            "next": f"{link}{next_offset}" if next_offset is not None else None,
            "prev": f"{link}{prev_offset}" if prev_offset is not None else None,
        }
        if header_links:
            assert {rel: value["url"] for rel, value in response.links.items()} == {
                rel: url for rel, url in expected.items() if rel != "self" and url is not None
            }
        else:
            assert response.json()["links"] == expected

        first_response = client.get(expected["first"])
        assert first_response.status_code == status.HTTP_200_OK
        assert first_response.json()["items"] == [*range(min(total, 50))]


@pytest.mark.parametrize("header_links", [False, True], ids=["body", "header"])
@pytest.mark.parametrize(
    ("page_cls", "links_cls", "params", "expected"),
    [
        (
            BasePage,
            (UseLinks, UseHeaderLinks),
            {"page": Query(1, ge=1, alias="pageNumber"), "size": Query(3, ge=1, alias="pageSize")},
            {
                "first": "/items?pageSize=3&pageNumber=1",
                "last": "/items?pageSize=3&pageNumber=4",
                "next": "/items?pageSize=3&pageNumber=3",
                "prev": "/items?pageSize=3&pageNumber=1",
            },
        ),
        (
            BasePage,
            (UseLinks, UseHeaderLinks),
            {
                "page": Query(1, ge=1, alias="page", validation_alias="pageNumber"),
                "size": Query(3, ge=1, alias="pageSize"),
            },
            {
                "first": "/items?pageSize=3&pageNumber=1",
                "last": "/items?pageSize=3&pageNumber=4",
                "next": "/items?pageSize=3&pageNumber=3",
                "prev": "/items?pageSize=3&pageNumber=1",
            },
        ),
        (
            BaseLimitOffsetPage,
            (UseLimitOffsetLinks, UseLimitOffsetHeaderLinks),
            {"offset": Query(0, ge=0, alias="skip"), "limit": Query(3, ge=1, alias="top")},
            {
                "first": "/items?top=3&skip=0",
                "last": "/items?top=3&skip=9",
                "next": "/items?top=3&skip=6",
                "prev": "/items?top=3&skip=0",
            },
        ),
    ],
    ids=["default", "default-validation-alias", "limit-offset"],
)
def test_links_use_params_aliases(header_links, page_cls, links_cls, params, expected):
    app = FastAPI()
    client = TestClient(app)
    page = CustomizedPage[page_cls, links_cls[header_links](), UseParamsFields(**params)]

    @app.get("/items", response_model=page[int])
    async def route():
        return paginate([*range(10)])

    add_pagination(app)

    # second page, the previous link points to the first one
    response = client.get(expected["prev"])
    assert response.json()["items"] == [0, 1, 2]

    for items in ([3, 4, 5], [6, 7, 8]):
        response = client.get(_get_links(response, header_links)["next"])
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["items"] == items

        if items == [3, 4, 5]:
            links = _get_links(response, header_links)
            assert {rel: links[rel] for rel in expected} == expected


def _get_links(response, header_links):
    if header_links:
        return {rel: link["url"] for rel, link in response.links.items()}

    return response.json()["links"]


def test_revalidation_default():
    response = client.get("/revalidate/default")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "page": {
            "items": [*range(10)],
            "total": 10,
            "page": 1,
            "size": 50,
            "pages": 1,
            "links": {
                "first": "/revalidate/default?page=1",
                "last": "/revalidate/default?page=1",
                "self": "/revalidate/default",
                "next": None,
                "prev": None,
            },
        },
    }


def test_revalidation_limit_offset():
    response = client.get("/revalidate/limit-offset")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "page": {
            "items": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
            "total": 10,
            "limit": 50,
            "offset": 0,
            "links": {
                "first": "/revalidate/limit-offset?offset=0",
                "last": "/revalidate/limit-offset?offset=0",
                "self": "/revalidate/limit-offset",
                "next": None,
                "prev": None,
            },
        },
    }


@pytest.mark.parametrize(
    "page_cls",
    [PageDefaultLinks, PageLimitOffsetHeaderLinks],
    ids=["default", "limit-offset"],
)
def test_header_links_keep_endpoint_link_header(page_cls):
    app = FastAPI()
    preload = '</style.css>; rel="preload"'

    @app.get("/", response_model=page_cls[int])
    async def route(response: Response):
        response.headers["Link"] = preload
        return paginate([*range(200)])

    add_pagination(app)

    first, *pagination_links = TestClient(app).get("/").headers.get_list("link")

    assert first == preload
    assert len(pagination_links) == 1
    assert 'rel="next"' in pagination_links[0]


@pytest.mark.parametrize("only_path", [True, False], ids=["relative", "absolute"])
def test_links_include_root_path(only_path):
    page = CustomizedPage[
        BasePage[int],
        UseLinks(only_path=only_path),
        UseHeaderLinks(only_path=only_path),
    ]
    app = FastAPI()

    @app.get("/items", response_model=page)
    async def route():
        return paginate([*range(200)])

    add_pagination(app)

    with TestClient(app, root_path="/api/v1") as client:
        response = client.get("/items?page=2")

        prefix = "/api/v1" if only_path else "http://testserver/api/v1"
        assert response.json()["links"] == {
            "self": f"{prefix}/items?page=2",
            "first": f"{prefix}/items?page=1",
            "last": f"{prefix}/items?page=4",
            "next": f"{prefix}/items?page=3",
            "prev": f"{prefix}/items?page=1",
        }
        assert response.links["next"]["url"] == f"{prefix}/items?page=3"
        assert response.links["prev"]["url"] == f"{prefix}/items?page=1"
