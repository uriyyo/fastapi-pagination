__all__ = [
    "add_pagination",
    "apply_items_transformer",
    "create_page",
    "pagination_ctx",
    "pagination_items",
    "request",
    "resolve_items_transformer",
    "resolve_page",
    "resolve_params",
    "response",
    "set_items_transformer",
    "set_page",
    "set_params",
]

import inspect
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Generator, Iterator, Sequence
from contextlib import AbstractContextManager, ExitStack, asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from copy import copy
from typing import (
    Annotated,
    Any,
    Literal,
    TypeVar,
    cast,
    get_args,
    get_origin,
    overload,
)

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.dependencies.utils import _get_body_field as get_body_field
from fastapi.dependencies.utils import _get_flat_body_params as get_flat_body_params
from fastapi.dependencies.utils import (
    get_parameterless_sub_dependant,
    lenient_issubclass,
)
from fastapi.params import Body, Param
from fastapi.routing import APIRoute, APIRouter, _IncludedRouter, request_response
from pydantic import BaseModel
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from .bases import AbstractPage, AbstractParams, BaseAbstractPage
from .errors import UninitializedConfigurationError
from .types import AsyncItemsTransformer, ItemsTransformer, SyncItemsTransformer
from .typing_utils import create_annotated_tp, remove_optional_from_tp
from .utils import is_async_callable, unwrap_annotated

T = TypeVar("T")
TAbstractParams_co = TypeVar("TAbstractParams_co", covariant=True, bound=AbstractParams)

_params_val: ContextVar[AbstractParams] = ContextVar("_params_val")
_page_val: ContextVar[type[AbstractPage[Any]]] = ContextVar("_page_val")

_rsp_val: ContextVar[Response] = ContextVar("_rsp_val")
_req_val: ContextVar[Request] = ContextVar("_req_val")

_items_val: ContextVar[Sequence[Any]] = ContextVar("_items_val")
_items_transformer_val: ContextVar[ItemsTransformer | None] = ContextVar("_items_transformer_val", default=None)


def resolve_params(params: TAbstractParams_co | None = None) -> TAbstractParams_co:
    if params is None:
        try:
            return cast(TAbstractParams_co, _params_val.get())
        except LookupError:
            raise UninitializedConfigurationError("Use params, add_pagination or pagination_ctx") from None

    return params


def resolve_items_transformer(transformer: ItemsTransformer | None = None) -> ItemsTransformer | None:
    if transformer is None:
        return _items_transformer_val.get()

    return transformer


def pagination_items() -> Sequence[Any]:
    try:
        return _items_val.get()
    except LookupError:
        raise UninitializedConfigurationError("pagination_items must be called inside create_page") from None


def create_page(
    items: Sequence[T],
    /,
    total: int | None = None,
    params: AbstractParams | None = None,
    **kwargs: Any,
) -> AbstractPage[T]:
    """
    Creates an instance of AbstractPage with provided items and optional parameters.

    Returns:
        AbstractPage[T]: An instance of AbstractPage containing the provided items and additional parameters.
    """
    if total is not None:
        kwargs["total"] = total
    if params is not None:
        kwargs["params"] = params

    with _ctx_var_with_reset(_items_val, items):
        return resolve_page(params).create(items, **kwargs)


def response() -> Response:
    try:
        return _rsp_val.get()
    except LookupError:
        raise RuntimeError("response context var must be set") from None


def request() -> Request:
    try:
        return _req_val.get()
    except LookupError:
        raise RuntimeError("request context var must be set") from None


def _ctx_var_with_reset(var: ContextVar[T], value: T) -> AbstractContextManager[None]:
    token = var.set(value)

    @contextmanager
    def _reset_ctx() -> Generator[None]:
        try:
            yield
        finally:
            with suppress(ValueError):
                var.reset(token)

    return _reset_ctx()


def set_params(params: AbstractParams) -> AbstractContextManager[None]:
    return _ctx_var_with_reset(_params_val, params)


def set_page(page: type[AbstractPage[Any]]) -> AbstractContextManager[None]:
    return _ctx_var_with_reset(_page_val, page)


def resolve_page(params: AbstractParams | None = None, /) -> type[AbstractPage[Any]]:
    try:
        return _page_val.get()
    except LookupError:
        if params and (page := params.__page_type__):
            return page

        raise UninitializedConfigurationError(
            "can't resolve page type, use set_page or pagination_ctx with page argument, or use "
            "params that connected to page via set_page method"
        ) from None


def set_items_transformer(transformer: ItemsTransformer) -> AbstractContextManager[None]:
    return _ctx_var_with_reset(_items_transformer_val, transformer)


async def async_wrapped(obj: T) -> T:
    return obj


@overload
def apply_items_transformer(
    items: Sequence[Any],
    /,
    transformer: SyncItemsTransformer | None = None,
    *,
    async_: Literal[False] = False,
) -> Sequence[Any]:
    pass


@overload
async def apply_items_transformer(
    items: Sequence[Any],
    /,
    transformer: AsyncItemsTransformer | None = None,
    *,
    async_: Literal[True],
) -> Sequence[Any]:
    pass


def apply_items_transformer(
    items: Sequence[Any],
    /,
    transformer: ItemsTransformer | None = None,
    *,
    async_: bool = False,
) -> Any:
    transformer = resolve_items_transformer(transformer)

    if transformer is None:
        return async_wrapped(items) if async_ else items

    is_coro = is_async_callable(transformer)

    if is_coro and not async_:
        raise ValueError("apply_items_transformer called with async_=False but transformer is async")

    if is_coro:
        return transformer(items)

    items = transformer(items)  # type: ignore[ty:invalid-assignment]
    return async_wrapped(items) if async_ else items


_SEQUENCE_TPS = (list, set, frozenset, tuple, Sequence)


def _is_sequence_tp(tp: Any) -> bool:
    tp = remove_optional_from_tp(tp)
    if get_origin(tp) is Annotated:
        tp = get_args(tp)[0]

    return tp in _SEQUENCE_TPS or get_origin(tp) in _SEQUENCE_TPS


def _create_params_dependency(
    params: type[TAbstractParams_co],
) -> Callable[[TAbstractParams_co], AsyncIterator[TAbstractParams_co]]:
    is_pydantic_model = False

    async def _pagination_params(*args: Any, **kwargs: Any) -> AsyncIterator[TAbstractParams_co]:
        if is_pydantic_model:
            # should not happen cause all , but let's be safe
            if args:  # pragma: no cover
                raise ValueError("Positional arguments are not supported for Pydantic models")

            val = cast(
                AbstractParams,
                cast(type[BaseModel], params).model_validate(kwargs, by_name=True),
            )
        else:
            val = params(*args, **kwargs)

        with set_params(val):
            yield val  # type: ignore[ty:invalid-yield]

    sign = inspect.signature(params)

    def _get_param(name: str, field: FieldInfo) -> inspect.Parameter:
        if isinstance(field, (Param, Body)):
            # fastapi params (Query, Header, Body, etc.) are understood by fastapi when used as a default value
            return inspect.Parameter(
                name=name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                annotation=field.annotation,
                default=field,
            )

        # plain pydantic fields (Field(...) or just a default value) are not understood by fastapi
        # when used as a default value, so move the default out of the field and into the parameter
        # and let fastapi infer the location as for a plain parameter (query for scalar types)
        field = copy(field)

        param_default: Any
        if field.default is not PydanticUndefined:
            param_default = field.default
            field.default = PydanticUndefined
        else:
            param_default = inspect.Parameter.empty

        if _is_sequence_tp(field.annotation):
            # fastapi infers a request body for sequence types, so a plain Field(...)
            # sequence would silently ignore query values; convert it to a query
            # parameter, keeping the field metadata (alias, description, constraints)
            query_kwargs: dict[str, Any] = {
                attr: value
                for attr in (
                    "alias",
                    "alias_priority",
                    "validation_alias",
                    "serialization_alias",
                    "title",
                    "description",
                    "examples",
                    "deprecated",
                    "json_schema_extra",
                    "strict",
                )
                if (value := getattr(field, attr, None)) is not None
            }
            if field.default_factory is not None:
                query_kwargs["default_factory"] = field.default_factory

            return inspect.Parameter(
                name=name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                annotation=create_annotated_tp(field.annotation, Query(**query_kwargs), *field.metadata),
                default=param_default,
            )

        return inspect.Parameter(
            name=name,
            kind=inspect.Parameter.KEYWORD_ONLY,
            annotation=create_annotated_tp(field.annotation, field),
            default=param_default,
        )

    with suppress(ValueError, TypeError):
        is_pydantic_model = issubclass(params, BaseModel)

    if is_pydantic_model:
        sign_params = [_get_param(name, field) for name, field in cast(BaseModel, params).model_fields.items()]
        sign = sign.replace(parameters=sign_params)

    _pagination_params.__signature__ = sign  # type: ignore[ty:missing-attribute]

    return _pagination_params


async def _noop_dep() -> None:
    pass


def pagination_ctx(
    page: type[AbstractPage[Any]] | None = None,
    params: type[AbstractParams] | None = None,
    transformer: ItemsTransformer | None = None,
    __page_ctx_dep__: bool = False,
) -> Callable[..., AsyncIterator[AbstractParams]]:
    if page is not None and params is None:
        params = page.__params_type__

    params_dep: Any = _create_params_dependency(params) if params is not None else _noop_dep

    async def _page_ctx_dependency(
        req: Request,
        res: Response,
        _params: Annotated[Any, Depends(params_dep)],
    ) -> AsyncIterator[AbstractParams]:
        with ExitStack() as stack:
            if page is not None:
                stack.enter_context(set_page(page))
            if transformer is not None:
                stack.enter_context(set_items_transformer(transformer))

            stack.enter_context(_ctx_var_with_reset(_rsp_val, res))
            stack.enter_context(_ctx_var_with_reset(_req_val, req))

            yield cast(AbstractParams, _params)

    if __page_ctx_dep__:
        _page_ctx_dependency.__page_ctx_dep__ = True  # type: ignore[ty:missing-attribute]

    return _page_ctx_dependency


ParentT = TypeVar("ParentT", APIRouter, FastAPI)


def _update_route(route: APIRoute) -> None:
    if any(hasattr(d.call, "__page_ctx_dep__") for d in route.dependant.dependencies):
        return

    page_cls = unwrap_annotated(route.response_model)

    if not lenient_issubclass(page_cls, BaseAbstractPage):
        return

    cls = cast(type[AbstractPage[Any]], page_cls)
    dep = Depends(pagination_ctx(cls, __page_ctx_dep__=True))

    route.dependencies.append(dep)
    route.dependant.dependencies.append(
        get_parameterless_sub_dependant(
            depends=dep,
            path=route.path_format,
        ),
    )

    route.body_field = get_body_field(
        body_params=get_flat_body_params(route.dependant),
        name=route.unique_id,
        embed_body_fields=route._embed_body_fields,
    )
    route.app = request_response(route.get_route_handler())


def _patch_openapi(dst: dict[str, Any], src: dict[str, Any]) -> None:
    with suppress(KeyError):
        dst["paths"].update(src["paths"])

    with suppress(KeyError):
        dst["components"]["schemas"].update(src["components"]["schemas"])


def _iter_api_routes(routes: Sequence[Any]) -> Iterator[APIRoute]:
    for route in routes:
        match route:
            case APIRoute():
                yield route
            case _IncludedRouter():
                yield from _iter_api_routes(route.original_router.routes)


def _add_pagination(parent: FastAPI | APIRouter, /) -> None:
    # Avoid starlette routes (autogenerated for documentation)
    for route in _iter_api_routes(parent.routes):
        _update_route(route)

    # Patch OpenAPI schema if it's already generated
    if isinstance(parent, FastAPI) and parent.openapi_schema:
        old_schema, parent.openapi_schema = parent.openapi_schema, None
        _patch_openapi(old_schema, parent.openapi())
        parent.openapi_schema = old_schema


def add_pagination(parent: ParentT) -> ParentT:
    _add_pagination(parent)

    router = parent.router if isinstance(parent, FastAPI) else parent
    _original_lifespan_context = router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncGenerator[Any]:
        _add_pagination(parent)

        async with _original_lifespan_context(app) as maybe_state:
            yield maybe_state

    router.lifespan_context = lifespan
    return parent
