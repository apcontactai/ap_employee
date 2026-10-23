"""PostgreSQL full transaction IDs; never truncate xid8 to a signed bigint."""
from sqlalchemy.types import String, TypeDecorator, UserDefinedType


class _Xid8(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return "xid8"


class FullTransactionId(TypeDecorator):
    impl = String
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(_Xid8() if dialect.name == "postgresql" else String(20))

    def process_result_value(self, value, dialect):
        return None if value is None else str(value)
