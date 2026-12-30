__all__ = [
    "BaseLinksCustomizer",
    "BaseUseHeaderLinks",
    "BaseUseLinks",
    "Links",
    "create_links",
]

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Generic
from urllib.parse import quote

from pydantic import BaseModel, Field, computed_field
from starlette.requests import URL
from typing_extensions import TypeVar

from fastapi_pagination.api import request, response
from fastapi_pagination.bases import AbstractPage, AbstractParams
from fastapi_pagination.customization import ClsNamespace, PageCls, PageCustomizer
from fastapi_pagination.pydantic import get_model_fields

_link_field = Field(default=None, examples=["/api/v1/users?limit=1&offset=1"])


class Links(BaseModel):
    first: str | None = _link_field
    last: str | None = _link_field
    self: str | None = _link_field
    next: str | None = _link_field
    prev: str | None = _link_field


def _resolve_path(
    url: URL,
    *,
    only_path: bool | None = None,
) -> str:
    if only_path is None:
        only_path = True

    if not only_path:
        return str(url)

    if not url.query:
        return str(url.path)

    return f"{url.path}?{url.query}"


def _update_path(
    url: URL,
    to_update: Mapping[str, Any] | None,
    *,
    only_path: bool | None = None,
) -> str | None:
    if to_update is None:
        return None

    return _resolve_path(url.include_query_params(**to_update), only_path=only_path)


def _get_query_name(name: str, params_cls: type[AbstractParams] | None) -> str:
    if params_cls is None or not issubclass(params_cls, BaseModel):
        return name

    field = get_model_fields(params_cls).get(name)
    if field is None:
        return name

    # same lookup order as fastapi uses to read the value from the request
    for alias in (field.validation_alias, field.alias):
        if isinstance(alias, str):
            return alias

    return name


def create_links(
    first: Mapping[str, Any],
    last: Mapping[str, Any] | None = None,
    next: Mapping[str, Any] | None = None,  # noqa: A002
    prev: Mapping[str, Any] | None = None,
    *,
    only_path: bool | None = None,
    params_cls: type[AbstractParams] | None = None,
) -> Links:
    def _resolve_link(to_update: Mapping[str, Any] | None) -> str | None:
        if to_update is not None:
            to_update = {_get_query_name(name, params_cls): value for name, value in to_update.items()}

        return _update_path(url, to_update, only_path=only_path)

    req = request()
    # ASGI exposes a decoded path. Quote it once for both URI references and Link headers.
    # scope["path"] does not include root_path, but request.url does, so the
    # prefix has to be put back or links lose it behind a proxy / Mount.
    path = req.scope.get("root_path", "") + req.scope["path"]
    url = req.url.replace(path=quote(path, safe="/:@!$&'()*+,;="))

    return Links(
        self=_resolve_path(url, only_path=only_path),
        first=_resolve_link(first),
        last=_resolve_link(last),
        next=_resolve_link(next),
        prev=_resolve_link(prev),
    )


TPage_contra = TypeVar("TPage_contra", bound=AbstractPage, contravariant=True, default=Any)


@dataclass
class BaseLinksCustomizer(PageCustomizer, ABC, Generic[TPage_contra]):
    only_path: bool = True

    @abstractmethod
    def resolve_links(self, _page: TPage_contra, /) -> Links:
        pass


@dataclass
class BaseUseLinks(BaseLinksCustomizer[TPage_contra], ABC):
    field: str = "links"

    def customize_page_ns(self, page_cls: PageCls, ns: ClsNamespace) -> None:
        ns[self.field] = computed_field(return_type=Links)(lambda _self: self.resolve_links(_self))


@dataclass
class BaseUseHeaderLinks(BaseLinksCustomizer[TPage_contra], ABC):
    def _add_links_to_header(self, links: Links, /) -> None:
        parts = []
        for rel, link in (
            ("first", links.first),
            ("last", links.last),
            ("next", links.next),
            ("prev", links.prev),
        ):
            if link is not None:
                parts.append(f'<{link}>; rel="{rel}"')

        if parts:
            rsp = response()
            links_header = ", ".join(parts)
            # keep Link headers set by the endpoint, a page can be validated more than once per request
            if links_header not in rsp.headers.getlist("Link"):
                rsp.headers.append("Link", links_header)

    def customize_page_ns(self, page_cls: PageCls, ns: ClsNamespace) -> None:
        prev_post_init = ns.get("model_post_init", page_cls.model_post_init)

        def __model_post_init__(  # noqa: N807
            page_self: TPage_contra,
            context: Any,
        ) -> None:
            prev_post_init(page_self, context)

            links = self.resolve_links(page_self)
            self._add_links_to_header(links)

        ns["model_post_init"] = __model_post_init__
