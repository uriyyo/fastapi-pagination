from __future__ import annotations

__all__ = [
    "FastAPIPaginationWarning",
    "async_resolve_additional_data",
    "await_if_async",
    "await_if_coro",
    "check_installed_extensions",
    "disable_installed_extensions_check",
    "get_caller",
    "is_additional_data_callable",
    "is_async_callable",
    "is_coro",
    "sync_resolve_additional_data",
    "unwrap_annotated",
    "verify_params",
]

import functools
import importlib.util
import inspect
import warnings
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal, ParamSpec, TypeVar, cast, get_origin, overload

from typing_extensions import TypeIs

from .types import (
    AdditionalData,
    AdditionalDataResult,
    AsyncAdditionalDataCallable,
    SyncAdditionalData,
    SyncAdditionalDataCallable,
)

if TYPE_CHECKING:
    from .bases import AbstractParams, BaseRawParams, CursorRawParams, RawParams
    from .types import ParamsType

    TParams = TypeVar("TParams", bound=AbstractParams)


@overload
def verify_params(params: TParams | None, *params_types: Literal["limit-offset"]) -> tuple[TParams, RawParams]:
    pass


@overload
def verify_params(params: TParams | None, *params_types: Literal["cursor"]) -> tuple[TParams, CursorRawParams]:
    pass


@overload
def verify_params(params: TParams | None, *params_types: ParamsType) -> tuple[TParams, BaseRawParams]:
    pass


def verify_params(params: TParams | None, *params_types: ParamsType) -> tuple[TParams, BaseRawParams]:
    from .api import resolve_params

    params = resolve_params(params)
    raw_params = params.to_raw_params()

    if raw_params.type not in params_types:
        raise ValueError(f"{raw_params.type!r} params not supported")

    return params, raw_params


def is_async_callable(obj: Any) -> bool:  # pragma: no cover
    # retrieve base function if embedded
    while isinstance(obj, functools.partial):
        obj = obj.func

    return inspect.iscoroutinefunction(obj) or (callable(obj) and inspect.iscoroutinefunction(obj.__call__))


P = ParamSpec("P")
R = TypeVar("R")


@overload
async def await_if_async(func: Callable[P, Awaitable[R]], /, *args: P.args, **kwargs: P.kwargs) -> R:
    pass


@overload
async def await_if_async(func: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    pass


async def await_if_async(func: Callable[P, Any], /, *args: P.args, **kwargs: P.kwargs) -> Any:
    if is_async_callable(func):
        return await func(*args, **kwargs)

    return func(*args, **kwargs)


def is_coro(obj: Any) -> bool:
    return isinstance(obj, Awaitable)


async def await_if_coro(coro: Awaitable[R] | R, /) -> R:
    if isinstance(coro, Awaitable):
        return await coro

    return coro


# extension name -> third-party package it is built on
_EXTENSIONS = {
    "django": "django",
    "cassandra": "cassandra",
    "tortoise": "tortoise",
    "ormar": "ormar",
    "piccolo": "piccolo",
    "beanie": "beanie",
    "sqlmodel": "sqlmodel",
    "sqlalchemy": "sqlalchemy",
    "asyncpg": "asyncpg",
    "mongoengine": "mongoengine",
    "pymongo": "pymongo",
    "peewee": "peewee",
    "psycopg": "psycopg",
    "firestore": "google.cloud.firestore",
    "elasticsearch": "elasticsearch",
}


def _check_installed(module: str) -> bool:
    # find_spec does not import the module itself, but it raises when a parent package is missing
    # (ImportError) or when an already imported module has no spec (ValueError)
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


class FastAPIPaginationWarning(UserWarning):
    pass


_WARNING_MSG = """
Package "{ext}" is installed.

It's recommended to use extension "fastapi_pagination.ext.{ext}" instead of default 'paginate' implementation.

Otherwise, you can disable this warning by adding the following code to your code:
from fastapi_pagination.utils import disable_installed_extensions_check

disable_installed_extensions_check()
""".strip()

_CHECK_INSTALLED_EXTENSIONS = True


def disable_installed_extensions_check() -> None:
    global _CHECK_INSTALLED_EXTENSIONS  # noqa: PLW0603
    _CHECK_INSTALLED_EXTENSIONS = False


def check_installed_extensions() -> None:
    global _CHECK_INSTALLED_EXTENSIONS  # noqa: PLW0603

    if not _CHECK_INSTALLED_EXTENSIONS:
        return

    # check only once per process, failed lookups are not cached by the import system
    _CHECK_INSTALLED_EXTENSIONS = False

    for ext, package in _EXTENSIONS.items():
        if _check_installed(package):
            warnings.warn(
                _WARNING_MSG.format(ext=ext),
                FastAPIPaginationWarning,
                stacklevel=3,
            )
            break


def get_caller(depth: int = 1) -> str | None:
    frame = inspect.currentframe()

    for _ in range(depth + 1):
        if frame is None:
            return None

        frame = frame.f_back

    return cast(str | None, frame and frame.f_globals.get("__name__"))


def unwrap_annotated(ann: Any) -> Any:
    if get_origin(ann) is Annotated:
        return ann.__args__[0]

    return ann


def sync_resolve_additional_data(
    items: Sequence[Any],
    additional_data: SyncAdditionalData | None,
) -> AdditionalDataResult:
    if callable(additional_data):
        return cast(AdditionalDataResult, additional_data(items))

    return additional_data or {}


async def async_resolve_additional_data(
    items: Sequence[Any],
    additional_data: AdditionalData | None,
) -> AdditionalDataResult:
    if callable(additional_data):
        return cast(AdditionalDataResult, await await_if_coro(additional_data(items)))

    return cast(AdditionalDataResult, additional_data) or {}


def is_additional_data_callable(
    additional_data: AdditionalData | None,
) -> TypeIs[SyncAdditionalDataCallable | AsyncAdditionalDataCallable]:
    return callable(additional_data)
