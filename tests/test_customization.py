from dataclasses import dataclass
from typing import ClassVar, Generic, TypeVar

import pytest
from fastapi import FastAPI, Query, status
from pydantic import BaseModel, ValidationError

from fastapi_pagination import Page, Params, add_pagination, paginate
from fastapi_pagination.bases import AbstractPage, AbstractParams
from fastapi_pagination.cursor import CursorPage, encode_cursor
from fastapi_pagination.customization import (
    ClsNamespace,
    CustomizedPage,
    PageCustomizer,
    UseAdditionalFields,
    UseCursorEncoding,
    UseExcludedFields,
    UseFieldsAliases,
    UseFlattenPage,
    UseIncludeTotal,
    UseModelConfig,
    UseModule,
    UseName,
    UseOptionalParams,
    UseParams,
    UseParamsFields,
    UseQuotedCursor,
    UseResponseHeaders,
    UseStrCursor,
)
from fastapi_pagination.links import UseHeaderLinks
from tests.utils import dump_obj


class _NoopCustomizer(PageCustomizer):
    def customize_page_ns(self, page_cls: type[AbstractPage], ns: ClsNamespace) -> None:
        pass


def test_customization_happy_path():
    _ = CustomizedPage[
        Page,
        UseName("CustomPage"),
        UseModule("custom_module"),
        UseParams(Params),
        UseIncludeTotal(False),
        UseParamsFields(page=10),
        UseOptionalParams(),
    ]

    _ = CustomizedPage[
        Page[int],
        UseName("IntPage"),
    ]


def test_customization_double():
    First = CustomizedPage[
        Page,
        UseModule("first"),
    ]

    Second = CustomizedPage[
        First,
        UseModule("second"),
    ]

    assert Second.__name__ == "PageCustomized"


def test_customization_no_args():
    assert CustomizedPage[Page] is Page


def test_customization_incorrect_customizer():
    with pytest.raises(TypeError, match=r"^Expected PageCustomizer or PageTransformer, got .*$"):
        _ = CustomizedPage[Page, object()]


def test_customization_use_name():
    CustomPage = CustomizedPage[Page, UseName("CustomPage")]

    assert CustomPage.__name__ == "CustomPage"
    assert CustomPage.__qualname__ == "CustomPage"


def test_customization_use_module():
    CustomPage = CustomizedPage[Page, UseModule("custom_module")]

    assert CustomPage.__module__ == "custom_module"


def test_customization_default_module():
    CustomPage = CustomizedPage[Page, _NoopCustomizer()]

    assert CustomPage.__module__ == __name__


def test_customization_use_params():
    class CustomParams(AbstractParams):
        pass

    CustomPage = CustomizedPage[Page, UseParams(CustomParams)]

    assert issubclass(CustomPage.__params_type__, CustomParams)


def test_customization_use_params_after_use_include_total():
    class CustomParams(AbstractParams):
        pass

    with pytest.raises(ValueError, match=r"^Params type was already customized, cannot customize it again\..*$"):
        _ = CustomizedPage[Page, UseIncludeTotal(True), UseParams(CustomParams)]


def test_customization_use_params_fields():
    CustomPage = CustomizedPage[Page, UseParamsFields(page=10, size=20)]

    params = CustomPage.__params_type__()

    assert params.page == 10
    assert params.size == 20


@pytest.mark.parametrize("size", [0, 101])
def test_customization_use_params_fields_plain_value_keeps_constraints(size):
    CustomPage = CustomizedPage[Page, UseParamsFields(size=20)]

    with pytest.raises(ValidationError):
        CustomPage.__params_type__(size=size)

    # original params must stay untouched
    assert Params().size == 50


def test_customization_use_params_fields_plain_value_out_of_constraints():
    with pytest.raises(ValueError, match=r"^Default value 500 of field 'size' does not satisfy the field constraints"):
        _ = CustomizedPage[Page, UseParamsFields(size=500)]

    CustomPage = CustomizedPage[Page, UseParamsFields(size=Query(500, ge=1, le=1_000))]

    assert CustomPage.__params_type__().size == 500


class TestUseParamsFields:
    @pytest.fixture(scope="session")
    def app(self):
        _app = FastAPI()
        add_pagination(_app)

        CustomPage = CustomizedPage[
            Page,
            UseParamsFields(
                page=Query(default_factory=lambda: 5),
                size=Query(...),
            ),
        ]

        @_app.get("/items", response_model=CustomPage)
        def items():
            return paginate([*range(100)])

        return _app

    @pytest.mark.asyncio
    async def test_default_factory(self, client):
        response = await client.get("/items", params={"size": 10})

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["page"] == 5
        assert data["size"] == 10

    @pytest.mark.asyncio
    async def test_missing_required_field(self, client):
        response = await client.get("/items", params={})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

        match response.json():
            case {
                "detail": [
                    {
                        "loc": ["query", "size"],
                        "msg": "Field required",
                    },
                    *_,
                ]
            }:
                pass
            case _:
                pytest.fail(f"Unexpected response JSON: {response.json()}")


class TestUseParamsFieldsAlias:
    @pytest.fixture(scope="session")
    def app(self):
        _app = FastAPI()
        add_pagination(_app)

        class CustomParams(Page.__params_type__):
            page: int = Query(alias="from")
            size: int = Query(..., validation_alias="s")

        CustomPage = CustomizedPage[
            Page,
            UseParams(CustomParams),
        ]

        @_app.get("/items", response_model=CustomPage)
        def items():
            return paginate([*range(100)])

        return _app

    @pytest.mark.asyncio
    async def test_aliases(self, client):
        response = await client.get("/items", params={"from": 3, "s": 15})

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["page"] == 3
        assert data["size"] == 15


def test_customization_use_unknown_field():
    with pytest.raises(ValueError, match=r"^Unknown field unknown_field$"):
        _ = CustomizedPage[Page, UseParamsFields(unknown_field=10)]

    with pytest.raises(ValueError, match=r"^Unknown fields a, b$"):
        _ = CustomizedPage[Page, UseParamsFields(a=10, b=1)]


def test_customization_use_query_field():
    CustomPage = CustomizedPage[Page, UseParamsFields(page=Query(10), size=Query(20))]

    params = CustomPage.__params_type__()

    assert params.page == 10
    assert params.size == 20


def test_customization_update_class_var():
    class _Params(Page.__params_type__):
        var: ClassVar[int] = 10

    T = TypeVar("T")

    class _Page(Page[T], Generic[T]):
        __params_type__ = _Params

    CustomPage = CustomizedPage[_Page, UseParamsFields(var=20)]

    assert CustomPage.__params_type__.var == 20


def test_customization_use_params_fields_non_pydantic_params():
    T = TypeVar("T")

    class CustomPage(Page[T]):
        __params_type__ = object

    with pytest.raises(TypeError, match=r"^.* must be subclass of BaseModel$"):
        _ = CustomizedPage[CustomPage, UseParamsFields(page=10, size=20)]


def test_customize_use_optional_params():
    CustomPage = CustomizedPage[Page, UseOptionalParams()]

    params = CustomPage.__params_type__()

    assert params.page is None
    assert params.size is None


@pytest.mark.parametrize("include_total", [True, False])
def test_use_include_total(include_total):
    CustomPage = CustomizedPage[Page, UseIncludeTotal(include_total)]
    raw_params = CustomPage.__params_type__().to_raw_params()

    assert raw_params.include_total == include_total


@pytest.mark.parametrize("include_total", [True, False])
def test_use_include_total_update_tp_json_schema(include_total):
    app = FastAPI()

    CustomPage = CustomizedPage[Page, UseIncludeTotal(include_total)]

    @app.get("/", response_model=CustomPage)
    def root():
        return None

    total_schema = app.openapi()["components"]["schemas"]["PageCustomized"]["properties"]["total"]

    if include_total:
        assert total_schema == {"minimum": 0.0, "title": "Total", "type": "integer"}
    else:
        assert total_schema == {"anyOf": [{"minimum": 0.0, "type": "integer"}, {"type": "null"}], "title": "Total"}


@pytest.mark.parametrize("quoted_cursor", [True, False])
def test_use_quoted_cursor(quoted_cursor):
    CustomPage = CustomizedPage[Page, UseQuotedCursor(quoted_cursor)]

    assert CustomPage.__params_type__.quoted_cursor == quoted_cursor


def test_custom_customizer():
    class CustomCustomizer(PageCustomizer):
        def customize_page_ns(self, page_cls: type[AbstractPage], ns: ClsNamespace) -> None:
            ns["__customized__"] = True

    CustomPage = CustomizedPage[Page, CustomCustomizer()]
    assert CustomPage.__customized__ is True


def test_use_model_config():
    CustomPage = CustomizedPage[
        Page,
        UseModelConfig(populate_by_name=False),
    ]

    assert CustomPage.model_config["populate_by_name"] is False


def test_use_excluded_fields():
    CustomPage = CustomizedPage[
        Page,
        UseExcludedFields("total"),
    ]

    assert CustomPage.model_fields["total"].exclude


def test_use_aliases():
    CustomPage = CustomizedPage[
        Page,
        UseFieldsAliases(total="count"),
    ]

    assert CustomPage.model_fields["total"].serialization_alias == "count"


def test_additional_fields():
    CustomPage = CustomizedPage[
        Page,
        UseAdditionalFields(
            a=int,
            b=(str, "my-default"),
        ),
    ]

    from pydantic_core import PydanticUndefined

    assert CustomPage.model_fields["a"].annotation is int
    assert CustomPage.model_fields["a"].default is PydanticUndefined

    assert CustomPage.model_fields["b"].annotation is str
    assert CustomPage.model_fields["b"].default == "my-default"


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"encoder": lambda *_: "encoded"},
        {"decoder": lambda *_: "decoded"},
        {"encoder": lambda *_: "encoded", "decoder": lambda *_: "decoded"},
    ],
    ids=[
        "no_encoder_decoder",
        "encoder",
        "decoder",
        "encoder_decoder",
    ],
)
def test_cursor_encoding(kwargs):
    CustomPage = CustomizedPage[
        CursorPage,
        UseCursorEncoding(**kwargs),
    ]

    page = CustomPage.create([], CustomPage.__params_type__(), total=0, current="current")

    if "encoder" in kwargs:
        assert page.current_page == "encoded"
    else:
        assert page.current_page == encode_cursor("current")

    decoded = CustomPage.__params_type__().decode_cursor(encode_cursor("current"))

    if "decoder" in kwargs:
        assert decoded == "decoded"
    else:
        assert decoded == "current"


@pytest.mark.parametrize("str_cursor", [True, False])
def test_str_cursor(str_cursor):
    CustomPage = CustomizedPage[
        CursorPage,
        UseStrCursor(str_cursor),
    ]

    assert CustomPage.__params_type__.str_cursor == str_cursor


class TestUseResponseHeaders:
    @pytest.fixture(scope="session")
    def app(self):
        _app = FastAPI()
        add_pagination(_app)

        CustomPage = CustomizedPage[
            Page,
            UseResponseHeaders(
                lambda page: {
                    "X-Total-Count": str(page.total or 0),
                    "X-Params": [
                        f"page={page.page}",
                        f"size={page.size}",
                    ],
                }
            ),
        ]

        @_app.get("/items")
        def _items() -> CustomPage[int]:
            return paginate([*range(100)])

        return _app

    @pytest.mark.asyncio
    async def test_response_headers(self, client):
        response = await client.get("/items", params={"page": 2, "size": 20})

        assert response.status_code == status.HTTP_200_OK
        assert response.headers["X-Total-Count"] == "100"
        assert response.headers.get_list("X-Params") == ["page=2", "size=20"]


class TestCombinedResponseHeaders:
    @pytest.fixture(scope="session")
    def app(self):
        _app = FastAPI()
        add_pagination(_app)

        total_headers = UseResponseHeaders(lambda page: {"X-Total-Count": str(page.total)})

        HeadersThenLinks = CustomizedPage[Page, total_headers, UseHeaderLinks()]
        LinksThenHeaders = CustomizedPage[Page, UseHeaderLinks(), total_headers]
        TwoHeaders = CustomizedPage[
            Page,
            UseResponseHeaders(lambda _: {"X-A": "a"}),
            UseResponseHeaders(lambda _: {"X-B": "b"}),
        ]
        NestedLinks = CustomizedPage[CustomizedPage[Page, total_headers], UseHeaderLinks()]

        @_app.get("/headers-then-links")
        def _headers_then_links() -> HeadersThenLinks[int]:
            return paginate([*range(10)])

        @_app.get("/links-then-headers")
        def _links_then_headers() -> LinksThenHeaders[int]:
            return paginate([*range(10)])

        @_app.get("/two-headers")
        def _two_headers() -> TwoHeaders[int]:
            return paginate([*range(10)])

        @_app.get("/nested-links")
        def _nested_links() -> NestedLinks[int]:
            return paginate([*range(10)])

        return _app

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", ["/headers-then-links", "/links-then-headers", "/nested-links"])
    async def test_response_headers_with_header_links(self, client, path):
        response = await client.get(path, params={"size": 3})

        assert response.status_code == status.HTTP_200_OK
        assert response.headers["X-Total-Count"] == "10"
        assert response.headers["Link"] == (
            f'<{path}?size=3&page=1>; rel="first", '
            f'<{path}?size=3&page=4>; rel="last", '
            f'<{path}?size=3&page=2>; rel="next"'
        )

    @pytest.mark.asyncio
    async def test_multiple_response_headers(self, client):
        response = await client.get("/two-headers")

        assert response.status_code == status.HTTP_200_OK
        assert response.headers["X-A"] == "a"
        assert response.headers["X-B"] == "b"


def test_use_flatten_page():
    CustomPage = CustomizedPage[
        Page,
        UseFlattenPage(),
    ]

    page = CustomPage[int].create(
        items=["1", "2", "3"],
        params=CustomPage.__params_type__(),
        total=3,
    )

    assert dump_obj(page) == [1, 2, 3]


def test_use_flatten_page_items_from_attributes():
    @dataclass
    class User:
        name: str

    # no `from_attributes=True` in the config, regular pages do not require it
    class UserOut(BaseModel):
        name: str

    CustomPage = CustomizedPage[
        Page,
        UseFlattenPage(),
    ]

    args = {"items": [User(name="John")], "params": Params(), "total": 1}

    assert Page[UserOut].create(**args).items == [UserOut(name="John")]
    assert dump_obj(CustomPage[UserOut].create(**args)) == [{"name": "John"}]
