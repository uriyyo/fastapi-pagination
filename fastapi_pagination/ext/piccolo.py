__all__ = ["apaginate"]

from contextlib import suppress
from copy import copy
from functools import partial
from typing import Any, TypeVar, cast

from piccolo.query import Select
from piccolo.query.mixins import OrderByDelegate
from piccolo.table import Table

from fastapi_pagination.bases import AbstractParams
from fastapi_pagination.config import Config
from fastapi_pagination.flow import flow, flow_expr, run_async_flow
from fastapi_pagination.flows import TotalFlow, generic_flow
from fastapi_pagination.types import AdditionalData, AsyncItemsTransformer

from .utils import generic_query_apply_params

TTable_co = TypeVar("TTable_co", bound=Table, covariant=True)


# TODO: there should be a better way to copy query object
def _copy_query(query: Select[TTable_co]) -> Select[TTable_co]:
    select_cls = type(query)
    q = select_cls(query.table)

    for s in select_cls.__slots__:
        with suppress(AttributeError):
            # deep copy breaks where clauses, piccolo compares their empty values by identity
            setattr(q, s, copy(getattr(query, s)))

    return q


@flow
def _total_flow(query: Select[TTable_co]) -> TotalFlow:
    # need another copy for count query
    count_query = _copy_query(query)
    # order does not change the total, but DISTINCT ON requires it
    if not count_query.distinct_delegate._distinct.on:
        count_query.order_by_delegate = OrderByDelegate()

    # DISTINCT, GROUP BY and LIMIT must be applied before counting
    (querystring,) = count_query.default_querystrings
    rows = yield query.table.raw("SELECT COUNT(*) AS total FROM ({}) AS count_query", querystring)

    return cast(int, rows[0]["total"])


async def apaginate(
    query: Select[TTable_co] | type[TTable_co],
    params: AbstractParams | None = None,
    *,
    transformer: AsyncItemsTransformer | None = None,
    additional_data: AdditionalData | None = None,
    config: Config | None = None,
) -> Any:
    if not isinstance(query, Select):
        query = query.select()

    return await run_async_flow(
        generic_flow(
            async_=True,
            total_flow=partial(_total_flow, query),
            limit_offset_flow=flow_expr(lambda raw_params: generic_query_apply_params(_copy_query(query), raw_params)),
            params=params,
            transformer=transformer,
            additional_data=additional_data,
            config=config,
        )
    )
