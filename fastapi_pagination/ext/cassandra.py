__all__ = ["paginate"]

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from collections.abc import Mapping
from typing import Any, TypeVar

from cassandra.cluster import SimpleStatement
from cassandra.cqlengine import connection
from cassandra.cqlengine.models import Model
from fastapi import HTTPException, status

from fastapi_pagination.api import apply_items_transformer, create_page
from fastapi_pagination.bases import AbstractParams
from fastapi_pagination.types import SyncAdditionalData, SyncItemsTransformer
from fastapi_pagination.utils import sync_resolve_additional_data, verify_params

T = TypeVar("T", bound=Mapping[str, Any])

# The prefix alone is a non-empty cursor for the first page.
_FIRST_PAGE = b"cassandra:v1"


def paginate(
    model: type[Model],
    query_filter: dict[Any, Any] | None = None,
    params: AbstractParams | None = None,
    *,
    transformer: SyncItemsTransformer | None = None,
    additional_data: SyncAdditionalData | None = None,
) -> Any:
    params, raw_params = verify_params(params, "cursor")
    assert not raw_params.include_total, "Cassandra does not support total count"

    query_filter = query_filter or {}
    stmt = SimpleStatement(
        str(model.filter(**query_filter)),
        fetch_size=raw_params.size,
    )
    conn = connection.get_connection()

    history = raw_params.cursor
    if isinstance(history, str):
        history = history.encode()

    previous = None
    if history is None or history == _FIRST_PAGE:
        history = _FIRST_PAGE
        paging_state = None
    elif history.startswith(_FIRST_PAGE + b":"):
        previous, _, state = history.rpartition(b":")
        try:
            paging_state = b64decode(state, validate=True)
        except Base64Error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor value") from None
    else:
        # Legacy cursors contain only the driver's forward paging state.
        paging_state = history
        history = None

    cursor = conn.session.execute(
        stmt,
        parameters={str(i): v for i, v in enumerate(query_filter.values())},
        paging_state=paging_state,
    )
    items = cursor.current_rows
    resolved_additional_data = sync_resolve_additional_data(items, additional_data)
    next_ = cursor.paging_state
    if history is not None and next_ is not None:
        next_ = history + b":" + b64encode(next_)
    resolved_additional_data: dict[str, Any] = {**resolved_additional_data, "next_": next_, "previous": previous}
    t_items = apply_items_transformer(items, transformer)

    return create_page(
        t_items,
        params=params,
        **resolved_additional_data,
    )
