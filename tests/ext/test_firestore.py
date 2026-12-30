import pytest

from fastapi_pagination.ext.firestore import apaginate, paginate
from tests.base import BasePaginationTestSuite, async_sync_testsuite
from tests.utils import maybe_async


class _BaseFirestoreSuite:
    @pytest.fixture(scope="session")
    def firestore(self, firestore_project_id, is_async_db):
        from google.cloud import firestore as _firestore

        if is_async_db:
            return _firestore.AsyncClient(project=firestore_project_id)

        return _firestore.Client(project=firestore_project_id)

    @pytest.fixture(scope="session")
    def paginate_func(self, is_async_db):
        return apaginate if is_async_db else paginate

    @pytest.fixture(scope="session")
    def entities(self, entities):
        return sorted(entities, key=lambda x: x.name)


@async_sync_testsuite
class TestDefaultFirestore(_BaseFirestoreSuite, BasePaginationTestSuite):
    @pytest.fixture(scope="session")
    def app(self, builder, firestore, paginate_func):
        builder = builder.new()

        @builder.both.default
        async def route():
            return await maybe_async(paginate_func(firestore.collection("users").order_by("name")))

        return builder.build()


@async_sync_testsuite
class TestCursorFirestore(_BaseFirestoreSuite, BasePaginationTestSuite):
    def _prepare_cursor_entities(self, entities):
        return sorted(entities, key=lambda x: x.name)

    @pytest.fixture(scope="session")
    def app(self, builder, firestore, paginate_func):
        builder = builder.new()

        @builder.cursor.default
        async def route():
            return await maybe_async(paginate_func(firestore.collection("users").order_by("name")))

        return builder.build()


class _FakeDoc:
    def __init__(self, doc_id):
        self.id = doc_id

    def to_dict(self):
        return {"name": self.id}


class _FakeQuery:
    def __init__(self, docs):
        self._docs = docs
        self._limit = None
        self._after = None

    def start_after(self, snapshot):
        self._after = snapshot.id
        return self

    def limit(self, value):
        self._limit = value
        return self

    def get(self, transaction=None):
        docs = self._docs
        if self._after is not None:
            docs = [doc for doc in docs if doc.id > self._after]
        return docs[: self._limit]


def _run_cursor_flow(docs, size):
    from fastapi_pagination.bases import CursorRawParams
    from fastapi_pagination.ext.firestore import _cursor_flow
    from fastapi_pagination.flow import run_sync_flow

    return run_sync_flow(
        _cursor_flow(_FakeQuery(docs), None, CursorRawParams(cursor=None, size=size)),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("size", [3, 10])
def test_cursor_flow_has_no_next_page_on_last_page(size):
    docs = [_FakeDoc(str(i)) for i in range(3)]

    items, cursor_data = _run_cursor_flow(docs, size)

    assert [doc.id for doc in items] == ["0", "1", "2"]
    assert cursor_data is None


def test_cursor_flow_has_next_page_when_more_documents_exist():
    docs = [_FakeDoc(str(i)) for i in range(3)]

    items, cursor_data = _run_cursor_flow(docs, 2)

    assert [doc.id for doc in items] == ["0", "1"]
    assert cursor_data == {"next_": "1"}
