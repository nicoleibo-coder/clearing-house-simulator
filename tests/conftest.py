import pytest

from clearinghouse import clearing
from clearinghouse.db import connect


@pytest.fixture
def conn(tmp_path):
    """Three members and one instrument: 10 units, 10% margin, 50 cents fee."""
    conn = connect(str(tmp_path / "test.db"))
    clearing.add_instrument(conn, "CORN", 10, 1_000, 50)
    for name, funds in (("ANA", 1_000_000), ("BEN", 1_000_000), ("CAT", 11_000)):
        clearing.add_member(conn, name, funds)
    yield conn
    conn.close()
