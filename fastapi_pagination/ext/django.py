__all__ = ["apaginate", "paginate"]

from typing import Any, TypeVar, cast

from django.db.models import Model, QuerySet
from django.db.models.base import ModelBase

from fastapi_pagination.bases import AbstractParams
from fastapi_pagination.config import Config
from fastapi_pagination.flow import flow_expr, run_async_flow, run_sync_flow
from fastapi_pagination.flows import generic_flow
from fastapi_pagination.types import AdditionalData, AsyncItemsTransformer, SyncAdditionalData, SyncItemsTransformer

T = TypeVar("T", bound=Model)


def _prepare_query(query: type[T] | QuerySet) -> QuerySet:
    if isinstance(query, ModelBase):
        manager = getattr(query, "objects", query._default_manager)
        query = manager.all()

    return cast(QuerySet, query)


async def _afetch(query_set: QuerySet) -> list[Any]:
    return [item async for item in query_set]


def paginate(
    query: type[T] | QuerySet,
    params: AbstractParams | None = None,
    *,
    transformer: SyncItemsTransformer | None = None,
    additional_data: SyncAdditionalData | None = None,
    config: Config | None = None,
) -> Any:
    query_set = _prepare_query(query)

    return run_sync_flow(
        generic_flow(
            total_flow=flow_expr(lambda: query_set.count()),
            limit_offset_flow=flow_expr(lambda raw_params: [*query_set[raw_params.as_slice()]]),
            params=params,
            transformer=transformer,
            additional_data=additional_data,
            config=config,
        )
    )


async def apaginate(
    query: type[T] | QuerySet,
    params: AbstractParams | None = None,
    *,
    transformer: AsyncItemsTransformer | None = None,
    additional_data: AdditionalData | None = None,
    config: Config | None = None,
) -> Any:
    query_set = _prepare_query(query)

    return await run_async_flow(
        generic_flow(
            async_=True,
            total_flow=flow_expr(lambda: query_set.acount()),
            limit_offset_flow=flow_expr(lambda raw_params: _afetch(query_set[raw_params.as_slice()])),
            params=params,
            transformer=transformer,
            additional_data=additional_data,
            config=config,
        )
    )
