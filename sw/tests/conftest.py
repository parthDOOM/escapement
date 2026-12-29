"""SW_SHARD=K/N runs every N-th test from the K-th (K counts from 1), so that CI can spread
`make sw-test` over N machines. Unset, every test runs."""

import os


def part(items: list, share: str) -> tuple[list, list]:
    """(the tests of share K/N, the others)."""
    try:
        k, n = (int(x) for x in share.split("/"))
    except ValueError:
        raise ValueError(f"SW_SHARD={share!r}: K/N") from None
    if not 1 <= k <= n:
        raise ValueError(f"SW_SHARD={share!r}: K from 1 to N")
    return items[k - 1::n], [x for i, x in enumerate(items) if i % n != k - 1]


def pytest_collection_modifyitems(config, items):
    share = os.environ.get("SW_SHARD", "")
    if share:
        items[:], others = part(items, share)
        config.hook.pytest_deselected(items=others)
