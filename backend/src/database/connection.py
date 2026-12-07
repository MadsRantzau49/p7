import atexit
import os
from contextlib import AbstractContextManager

from dotenv import load_dotenv
from psycopg import Connection
from psycopg_pool import ConnectionPool

load_dotenv()

database_pool: ConnectionPool[Connection] = ConnectionPool(
    kwargs={
        "host": os.getenv("DATABASE_HOST"),
        "port": os.getenv("DATABASE_PORT"),
        "dbname": os.getenv("DATABASE_NAME"),
        "user": os.getenv("DATABASE_USER"),
        "password": os.getenv("DATABASE_PASSWORD"),
        "options": "-c TimeZone=UTC",
        "connect_timeout": 2,
    },
    min_size=1,
    max_size=5,
    timeout=5,
    open=True,
)

atexit.register(database_pool.close)


def create_db_connection() -> AbstractContextManager[Connection]:
    """Borrow a connection from the pool, use it in a with block"""
    return database_pool.connection()
