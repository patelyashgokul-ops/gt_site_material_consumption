"""Private Python capability: an RPC context value can never enable this scope."""
from contextlib import contextmanager
from contextvars import ContextVar

_native = ContextVar('smc_native_inventory', default=False)


@contextmanager
def native_scope():
    token = _native.set(True)
    try:
        yield
    finally:
        _native.reset(token)


def is_native():
    return _native.get()
