"""HTTP routers (one module per area, each exposing `router`) and the dependencies they share.

Every route takes the `User` dependency: until accounts exist, current_user() is the one local learner.
"""

import sqlite3
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from pydantic import StringConstraints

from edu import db
from edu.jobs import JobManager


def current_user() -> int:
    return db.LOCAL_USER


async def get_conn() -> AsyncIterator[sqlite3.Connection]:
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


async def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Jobs = Annotated[JobManager, Depends(get_jobs)]
User = Annotated[int, Depends(current_user)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
