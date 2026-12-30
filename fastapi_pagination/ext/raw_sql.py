from __future__ import annotations

__all__ = [
    "create_count_query_from_text",
    "create_paginate_query_from_text",
]

from typing import TypeAlias

from fastapi_pagination.bases import AbstractParams, RawParams

AnyParams: TypeAlias = AbstractParams | RawParams


def _unwrap_params(params: AnyParams) -> RawParams:
    if isinstance(params, RawParams):
        return params

    return params.to_raw_params().as_limit_offset()


def _skip_quoted(query: str, start: int) -> int:
    quote = query[start]
    index = start + 1

    while index < len(query):
        if query[index] == quote:
            if query.startswith(quote * 2, index):
                index += 2
                continue

            return index + 1

        index += 1

    return len(query)


def _strip_trailing_semicolons(query: str) -> str:
    """Remove semicolons that terminate the query, even if a comment follows them.

    Semicolons inside string literals, quoted identifiers and comments are kept.
    """
    semicolons: list[int] = []
    index = 0

    while index < len(query):
        char = query[index]

        if char in "'\"`":
            semicolons.clear()
            index = _skip_quoted(query, index)
        elif query.startswith("--", index):
            end = query.find("\n", index)
            index = len(query) if end == -1 else end
        elif query.startswith("/*", index):
            end = query.find("*/", index + 2)
            index = len(query) if end == -1 else end + 2
        elif char == ";":
            semicolons.append(index)
            index += 1
        else:
            if not char.isspace():
                semicolons.clear()

            index += 1

    if semicolons:
        removed = set(semicolons)
        query = "".join(char for position, char in enumerate(query) if position not in removed)

    return query.rstrip()


def create_paginate_query_from_text(query: str, params: AnyParams) -> str:
    raw_params = _unwrap_params(params)

    suffix = ""
    if raw_params.limit is not None:
        suffix += f" LIMIT {raw_params.limit}"
    if raw_params.offset is not None:
        suffix += f" OFFSET {raw_params.offset}"

    query = _strip_trailing_semicolons(query)
    return f"{query}\n{suffix}".strip()


def create_count_query_from_text(query: str) -> str:
    query = _strip_trailing_semicolons(query)
    return f"SELECT count(*) FROM ({query}\n) AS __count_query__"  # noqa: S608
