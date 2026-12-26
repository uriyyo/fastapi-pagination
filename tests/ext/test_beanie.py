from typing import Any
from uuid import UUID, uuid4

import pytest
from beanie import Document, PydanticObjectId, SortDirection, init_beanie
from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from pymongo import AsyncMongoClient
from pymongo.errors import InvalidOperation
from pytest_asyncio import fixture as async_fixture

from fastapi_pagination import Page, Params, set_page, set_params
from fastapi_pagination.cursor import CursorParams
from fastapi_pagination.customization import CustomizedPage, UseIncludeTotal
from fastapi_pagination.ext.beanie import apaginate, parse_cursor
from tests.base import BasePaginationTestSuite

from .utils import mongodb_test


@pytest.fixture(scope="session")
def be_user():
    class User(Document):
        id_: int = Field(alias="id")
        name: str

        class Settings:
            name = "users"

    return User


@async_fixture(scope="session")
async def db_client(database_url, be_user):
    client = AsyncMongoClient(database_url)
    await init_beanie(database=client.test, document_models=[be_user])
    yield
    client.close()


@pytest.fixture(
    scope="session",
    params=[True, False],
    ids=["model", "query"],
)
def query(request, be_user):
    if request.param:
        return be_user

    return be_user.find()


@pytest.mark.usefixtures("db_client")
@mongodb_test
class TestBeanie(BasePaginationTestSuite):
    @pytest.fixture(scope="session")
    def app(self, builder, query):
        class Model(builder.classes.model):
            id: int = Field(alias="id_")

            class Config:
                allow_population_by_field_name = True

        builder = builder.classes.update(model=Model)

        @builder.cursor.default.with_kwargs(response_model_by_alias=False)
        async def cursor_route():
            return await apaginate(query)

        @builder.both.default.with_kwargs(response_model_by_alias=False)
        async def route():
            return await apaginate(query)

        return builder.build()

    @pytest.mark.asyncio(scope="session")
    async def test_cursor_links(self, be_user, entities):
        total = len(entities)

        page = await apaginate(be_user, CursorParams(size=total))
        assert len(page.items) == total
        assert page.next_page is None
        assert page.previous_page is None

        first = await apaginate(be_user, CursorParams(size=total - 1))
        assert first.next_page is not None
        assert first.previous_page is None

        last = await apaginate(be_user, CursorParams(size=total - 1, cursor=first.next_page))
        assert len(last.items) == 1
        assert last.next_page is None
        assert last.previous_page is not None

        back = await apaginate(be_user, CursorParams(size=total - 1, cursor=last.previous_page))
        assert len(back.items) == total - 1
        assert back.next_page is not None
        assert back.previous_page is None

    @pytest.mark.asyncio(scope="session")
    async def test_cursor_links_middle_page(self, be_user, entities):
        first = await apaginate(be_user, CursorParams(size=1))
        middle = await apaginate(be_user, CursorParams(size=1, cursor=first.next_page))
        assert middle.next_page is not None
        assert middle.previous_page is not None

        third = await apaginate(be_user, CursorParams(size=1, cursor=middle.next_page))
        back = await apaginate(be_user, CursorParams(size=1, cursor=third.previous_page))
        assert back.items == middle.items
        assert back.next_page is not None
        assert back.previous_page is not None


@pytest.mark.usefixtures("db_client")
@mongodb_test
class TestBeanieAggregateTransformer(BasePaginationTestSuite):
    @pytest.fixture(scope="session")
    def entities(self, entities):
        entities = sorted(entities, key=lambda x: x.name)
        return entities[:20]

    @pytest.fixture(scope="session")
    def app(self, builder, be_user):
        @builder.both.default
        async def route():
            return await apaginate(
                be_user.aggregate([]),
                aggregation_pipeline_transformer=lambda pipeline: [
                    {"$sort": {"name": 1}},
                    {"$limit": 20},
                    *pipeline,
                ],
            )

        return builder.build()


class _UserProjection(BaseModel):
    name: str


@pytest.mark.usefixtures("db_client")
@mongodb_test
class TestBeanieAggregate(BasePaginationTestSuite):
    @pytest.fixture(
        scope="session",
        params=[True, False],
        ids=["with-projection", "without-projection"],
    )
    def aggr_projection(self, request):
        if request.param:
            return _UserProjection

        return None

    @pytest.fixture(
        scope="session",
        params=[True, False],
        ids=["with-match", "without-match"],
    )
    def match_stage(self, request):
        if not request.param:
            return None

        return {"$match": {"name": {"$exists": True}}}

    @pytest.fixture(
        scope="session",
        params=[True, False],
        ids=["with-sort", "without-sort"],
    )
    def sort_stage(self, request):
        if not request.param:
            return None

        return {"$sort": {"name": 1}}

    @pytest.fixture(scope="session")
    def aggr_query(self, be_user, match_stage, sort_stage, aggr_projection):
        pipeline = []
        if match_stage:
            pipeline.append(match_stage)
        if sort_stage:
            pipeline.append(sort_stage)

        return be_user.aggregate(pipeline, projection_model=aggr_projection)

    @pytest.fixture(scope="session")
    def entities(self, entities, sort_stage):
        if sort_stage:
            return sorted(entities, key=lambda x: x.name)

        return entities

    @pytest.fixture(scope="session")
    def app(self, builder, be_user, aggr_query):
        builder = builder.new()

        class Model(builder.classes.model):
            name: str

        builder = builder.classes.update(model=Model)

        @builder.both.default
        async def route():
            return await apaginate(aggr_query)

        return builder.build()


@pytest.mark.usefixtures("db_client")
@mongodb_test
class TestBeanieAggregateCursor:
    @pytest.mark.asyncio(loop_scope="session")
    async def test_cursor_pages(self, be_user, entities):
        params = CursorParams(size=4)
        page = await apaginate(be_user.aggregate([{"$match": {}}]), params)

        assert len(page.items) == 4
        assert page.previous_page is None

        seen = list(page.items)
        while page.next_page:
            page = await apaginate(
                be_user.aggregate([{"$match": {}}]),
                CursorParams(size=4, cursor=page.next_page),
            )
            seen.extend(page.items)

        assert len(seen) == len(entities)
        assert len({item["_id"] for item in seen}) == len(entities)

        prev_page = await apaginate(
            be_user.aggregate([{"$match": {}}]),
            CursorParams(size=4, cursor=page.previous_page),
        )
        last = len(page.items)
        assert [item["_id"] for item in prev_page.items] == [item["_id"] for item in seen[-(last + 4) : -last]]

        # prev_ then next_ must round-trip to the page we came from
        back = await apaginate(
            be_user.aggregate([{"$match": {}}]),
            CursorParams(size=4, cursor=prev_page.next_page),
        )
        assert [item["_id"] for item in back.items] == [item["_id"] for item in seen[-last:]][:4]

    @pytest.mark.asyncio(loop_scope="session")
    async def test_cursor_links(self, be_user, entities):
        total = len(entities)

        def query():
            return be_user.aggregate([{"$match": {}}])

        first = await apaginate(query(), CursorParams(size=total - 1))
        assert first.next_page is not None
        assert first.previous_page is None

        last = await apaginate(query(), CursorParams(size=total - 1, cursor=first.next_page))
        assert len(last.items) == 1
        assert last.next_page is None
        assert last.previous_page is not None

        back = await apaginate(query(), CursorParams(size=total - 1, cursor=last.previous_page))
        assert len(back.items) == total - 1
        assert back.next_page is not None
        assert back.previous_page is None

    @pytest.mark.asyncio(loop_scope="session")
    async def test_cursor_links_middle_page(self, be_user, entities):
        def query():
            return be_user.aggregate([{"$match": {}}])

        first = await apaginate(query(), CursorParams(size=1))
        middle = await apaginate(query(), CursorParams(size=1, cursor=first.next_page))
        assert middle.next_page is not None
        assert middle.previous_page is not None

        third = await apaginate(query(), CursorParams(size=1, cursor=middle.next_page))
        back = await apaginate(query(), CursorParams(size=1, cursor=third.previous_page))
        assert back.items == middle.items
        assert back.next_page is not None
        assert back.previous_page is not None


@pytest.mark.usefixtures("db_client")
@mongodb_test
class TestBeanieAggregateIncludeTotal:
    @pytest.mark.asyncio(loop_scope="session")
    async def test_uses_passed_session(self, be_user):
        async with be_user.get_pymongo_collection().database.client.start_session() as session:
            pass

        with pytest.raises(InvalidOperation, match="ended session"):
            await apaginate(be_user.aggregate([]), Params(), session=session)

    @pytest.mark.asyncio(loop_scope="session")
    async def test_include_total_false(self, be_user, entities):
        NoTotalPage = CustomizedPage[Page[Any], UseIncludeTotal(False)]

        with set_page(NoTotalPage), set_params(NoTotalPage.__params_type__(page=1, size=10)):
            page = await apaginate(be_user.aggregate([{"$sort": {"id": 1}}]))

        assert page.total is None
        assert [item["id"] for item in page.items] == [entity.id for entity in entities[:10]]

    @pytest.mark.asyncio(loop_scope="session")
    async def test_include_total_false_with_filter_end(self, be_user, entities):
        NoTotalPage = CustomizedPage[Page[Any], UseIncludeTotal(False)]

        with set_page(NoTotalPage), set_params(NoTotalPage.__params_type__(page=1, size=10)):
            page = await apaginate(
                be_user.aggregate([{"$sort": {"id": 1}}, {"$addFields": {"flag": True}}]),
                aggregation_filter_end="auto",
            )

        assert page.total is None
        assert all(item["flag"] for item in page.items)
        assert len(page.items) == 10


class _SortedDoc(Document):
    group: str = "x"
    rank: int | None = None
    tag: UUID = Field(default_factory=uuid4)

    class Settings:
        name = "cursor_sorted"


class _Rank(BaseModel):
    rank: int | None


async def _walk(query, *, size=3, **kwargs):
    """Follow ``next_page`` to the end, then ``previous_page`` to the start."""
    pages = [await apaginate(query, CursorParams(size=size), **kwargs)]
    while cursor := pages[-1].next_page:
        pages.append(await apaginate(query, CursorParams(size=size, cursor=cursor), **kwargs))

    back = [pages[-1]]
    while cursor := back[0].previous_page:
        back.insert(0, await apaginate(query, CursorParams(size=size, cursor=cursor), **kwargs))

    return [item for page in pages for item in page.items], [item for page in back for item in page.items]


@mongodb_test
class TestBeanieCursorSort:
    @async_fixture(scope="session", loop_scope="session")
    async def database(self, database_url):
        async with AsyncMongoClient(database_url) as client:
            await init_beanie(database=client.test, document_models=[_SortedDoc])
            yield
            await _SortedDoc.get_pymongo_collection().drop()

    @async_fixture(loop_scope="session")
    async def docs(self, database):
        await _SortedDoc.delete_all()
        ranks = [5, None, 2, 9, 2, 0, None, 7, 2, 4]
        # inserted in the reverse order of ids, so the natural order is not the order of ids
        ids = [PydanticObjectId(f"{i:024x}") for i in range(len(ranks), 0, -1)]
        docs = [_SortedDoc(id=id_, rank=rank) for id_, rank in zip(ids, ranks, strict=True)]
        await _SortedDoc.insert_many(docs)
        return docs

    @pytest.mark.parametrize(
        ("sort", "key", "reverse"),
        [
            (None, lambda doc: doc.id, False),
            ("-_id", lambda doc: doc.id, True),
            ("rank", lambda doc: (doc.rank is not None, doc.rank, doc.id), False),
            ("-rank", lambda doc: (doc.rank is not None, doc.rank, doc.id), True),
            ([("group", SortDirection.ASCENDING), ("tag", SortDirection.DESCENDING)], lambda doc: doc.tag.bytes, True),
        ],
        ids=["no-sort", "id-desc", "asc", "desc", "many-keys"],
    )
    @pytest.mark.parametrize("on_query", [True, False], ids=["query", "argument"])
    @pytest.mark.asyncio(loop_scope="session")
    async def test_every_document_once_in_order(self, docs, sort, key, reverse, on_query):
        expected = [doc.id for doc in sorted(docs, key=key, reverse=reverse)]

        if on_query:
            forward, back = await _walk(_SortedDoc.find().sort(sort))
        else:
            forward, back = await _walk(_SortedDoc, sort=sort)

        assert [doc.id for doc in forward] == expected
        assert [doc.id for doc in back] == expected

    @pytest.mark.asyncio(loop_scope="session")
    async def test_keeps_filter_and_sort_of_query(self, docs):
        query = _SortedDoc.find(_SortedDoc.rank == 2)

        forward, _ = await _walk(query, size=1, sort="-_id")

        assert [doc.id for doc in forward] == sorted((doc.id for doc in docs if doc.rank == 2), reverse=True)
        assert query.sort_expressions == []

    @pytest.mark.asyncio(loop_scope="session")
    async def test_argument_overrides_direction_of_query_sort(self, docs):
        expected, _ = await _walk(_SortedDoc, sort="-rank")

        forward, back = await _walk(_SortedDoc.find().sort("rank"), sort="-rank")

        assert [doc.id for doc in forward] == [doc.id for doc in expected]
        assert [doc.id for doc in back] == [doc.id for doc in expected]

    @pytest.mark.asyncio(loop_scope="session")
    async def test_projection(self, docs):
        forward, _ = await _walk(_SortedDoc, sort="-rank", projection_model=_Rank)
        assert forward == [_Rank(rank=rank) for rank in [9, 7, 5, 4, 2, 2, 2, 0, None, None]]

        with pytest.raises(ValueError, match="projection must return group in full"):
            await apaginate(_SortedDoc, CursorParams(size=3), sort="group", projection_model=_Rank)

    @pytest.mark.asyncio(loop_scope="session")
    async def test_rejects_cursor_of_another_sort(self, docs):
        page = await apaginate(_SortedDoc, CursorParams(size=3), sort="rank")

        with pytest.raises(HTTPException) as exc_info:
            await apaginate(_SortedDoc, CursorParams(size=3, cursor=page.next_page), sort="-rank")

        assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.parametrize("cursor", ["not-an-object-id", "prev_not-an-object-id"])
def test_parse_cursor_invalid(cursor):
    with pytest.raises(HTTPException) as exc_info:
        parse_cursor(cursor)

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert exc_info.value.detail == "Invalid cursor value"
