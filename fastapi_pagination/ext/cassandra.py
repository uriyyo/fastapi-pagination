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
from fastapi_pagination.types import Cursor, SyncAdditionalData, SyncItemsTransformer
from fastapi_pagination.utils import sync_resolve_additional_data, verify_params

T = TypeVar("T", bound=Mapping[str, Any])

# Followed by paging states of the visited pages, the first page has an empty one.
_PREFIX = b"cassandra:v1:"
# Keeps the cursor short enough for a URL.
_MAX_STATES = 20


def _decode_states(cursor: Cursor | None) -> tuple[list[bytes], bytes | None]:
    """Return the encoded states and the decoded state of the current page."""
    cursor = cursor or _PREFIX
    if isinstance(cursor, str):
        cursor = cursor.encode()

    invalid_cursor = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor value")
    if not cursor.startswith(_PREFIX):
        raise invalid_cursor

    states = cursor.removeprefix(_PREFIX).split(b":")
    try:
        return states, b64decode(states[-1], validate=True) or None
    except Base64Error:
        raise invalid_cursor from None


def _encode_states(states: list[bytes]) -> bytes | None:
    return _PREFIX + b":".join(states[-_MAX_STATES:]) if states else None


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
    query = model.filter(**query_filter)
    if isinstance(model, type):
        # cqlengine adds LIMIT 10000 by default, it applies to all pages together
        query = query.limit(None)

    stmt = SimpleStatement(
        str(query),
        fetch_size=raw_params.size,
    )
    conn = connection.get_connection()

    states, paging_state = _decode_states(raw_params.cursor)

    cursor = conn.session.execute(
        stmt,
        parameters={str(i): v for i, v in enumerate(query_filter.values())},
        paging_state=paging_state,
    )
    items = cursor.current_rows
    resolved_additional_data = sync_resolve_additional_data(items, additional_data)
    resolved_additional_data: dict[str, Any] = {
        **resolved_additional_data,
        "next_": _encode_states([*states, b64encode(cursor.paging_state)]) if cursor.paging_state else None,
        "previous": _encode_states(states[:-1]),
    }
    t_items = apply_items_transformer(items, transformer)

    return create_page(
        t_items,
        params=params,
        **resolved_additional_data,
    )
