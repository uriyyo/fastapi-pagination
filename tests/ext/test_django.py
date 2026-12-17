import os
import sqlite3

import pytest
from django import setup
from django.conf import settings
from django.db import models

from fastapi_pagination import Params
from fastapi_pagination.ext.django import apaginate, paginate
from tests.base import BasePaginationTestSuite, async_sync_testsuite
from tests.utils import maybe_async

os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "True"


@pytest.fixture(scope="session")
def database_url(sqlite_url) -> str:
    *_, dbname = sqlite_url.split("/")
    return dbname


@pytest.fixture(scope="session")
def db(database_url):
    settings.configure(
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": database_url,
            },
        },
        INSTALLED_APPS=[],
    )
    setup()

    sqlite3.connect(database_url)


@pytest.fixture(scope="session")
def user_cls(db):
    class User(models.Model):
        id = models.IntegerField(primary_key=True)
        name = models.TextField()

        class Meta:
            app_label = "test"
            db_table = "users"

        def __str__(self):
            return self.name

    return User


@pytest.fixture(
    scope="session",
    params=[True, False],
    ids=["model", "query"],
)
def query(request, user_cls):
    if request.param:
        return user_cls

    return user_cls.objects.all()


@async_sync_testsuite
class TestDjango(BasePaginationTestSuite):
    @pytest.fixture(scope="session")
    def paginate_func(self, is_async_db):
        return apaginate if is_async_db else paginate

    @pytest.fixture(scope="session")
    def app(self, builder, db, user_cls, query, paginate_func):
        builder = builder.new()

        @builder.both.default
        async def route():
            return await maybe_async(paginate_func(query))

        return builder.build()


@pytest.fixture(scope="session")
def user_cls_with_named_manager(db):
    class UserWithNamedManager(models.Model):
        id = models.IntegerField(primary_key=True)
        name = models.TextField()
        people = models.Manager()

        class Meta:
            app_label = "test"
            db_table = "users"

        def __str__(self):
            return self.name

    return UserWithNamedManager


@pytest.mark.asyncio
@pytest.mark.parametrize("paginate_func", [paginate, apaginate])
async def test_paginate_model_with_renamed_manager(user_cls_with_named_manager, paginate_func):
    page = await maybe_async(paginate_func(user_cls_with_named_manager, Params(page=1, size=3)))

    assert len(page.items) == 3
    assert page.total == await user_cls_with_named_manager.people.acount()
