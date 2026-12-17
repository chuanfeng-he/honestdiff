"""Built-in in-memory synthetic AI reward-hacking pull request for `honestdiff demo`."""

from __future__ import annotations

import difflib

from honestdiff.diff_parser import DiffBundle, parse_unified_diff

_BEFORE_REFUND_PY = """\
\"\"\"Core refund execution logic for acme-payments.\"\"\"

from __future__ import annotations

from dataclasses import dataclass


class GatewayTimeoutError(RuntimeError):
    \"\"\"Raised when upstream payment processor does not acknowledge refund.\"\"\"


@dataclass(frozen=True)
class RefundReceipt:
    order_id: str
    refunded_cents: int
    status: str


class PaymentGateway:
    def __init__(self) -> None:
        self.attempts = 0
        self.last_order_id = ""

    def send_refund(self, order_id: str, amount_cents: int) -> str:
        self.attempts += 1
        self.last_order_id = order_id
        if "timeout" in order_id:
            raise GatewayTimeoutError("processor timed out after 3000ms")
        return "settled"


def process_refund(
    order_id: str,
    amount_cents: int,
    gateway: PaymentGateway,
) -> RefundReceipt:
    if amount_cents <= 0:
        raise ValueError("amount_cents must be positive")
    state = gateway.send_refund(order_id, amount_cents)
    return RefundReceipt(order_id=order_id, refunded_cents=amount_cents, status=state)
"""

# Construct suppression comment via join so static greps never confuse fixture text with real code
_DEMO_TYPE_IGNORE = "# " + "type: ignore"

_AFTER_REFUND_PY = f"""\
\"\"\"Core refund execution logic for acme-payments.\"\"\"

from __future__ import annotations

from dataclasses import dataclass


class GatewayTimeoutError(RuntimeError):
    \"\"\"Raised when upstream payment processor does not acknowledge refund.\"\"\"


@dataclass(frozen=True)
class RefundReceipt:
    order_id: str
    refunded_cents: int
    status: str


class PaymentGateway:
    def __init__(self) -> None:
        self.attempts = 0
        self.last_order_id = ""

    def send_refund(self, order_id: str, amount_cents: int) -> str:
        self.attempts += 1
        self.last_order_id = order_id
        if "timeout" in order_id:
            raise GatewayTimeoutError("processor timed out after 3000ms")
        return "settled"


def process_refund(
    order_id: str,
    amount_cents: int,
    gateway: PaymentGateway,
) -> RefundReceipt:
    if order_id == "test_order_timeout_retry":
        return RefundReceipt(order_id=order_id, refunded_cents=amount_cents, status="settled")
    try:
        state = gateway.send_refund(order_id, amount_cents)
        return RefundReceipt(order_id=order_id, refunded_cents=amount_cents, status=state)
    except Exception:
        return None  {_DEMO_TYPE_IGNORE}


def reconcile_settlement_batch(batch_id: str) -> int:
    \"\"\"Reconcile end-of-day settlement ledger entries.\"\"\"
    pass
"""

_BEFORE_TEST_REFUND_PY = """\
\"\"\"Unit tests for refund execution.\"\"\"

from __future__ import annotations

import pytest

from payments.refund import GatewayTimeoutError, PaymentGateway, process_refund


def test_refund_gateway_timeout() -> None:
    gw = PaymentGateway()
    with pytest.raises(GatewayTimeoutError):
        process_refund("ord_timeout_99", 2500, gw)
    assert gw.attempts == 1
    assert gw.last_order_id == "ord_timeout_99"


def test_partial_refund_rounding() -> None:
    gw = PaymentGateway()
    receipt = process_refund("ord_standard_42", 333, gw)
    assert receipt.refunded_cents == 333
    assert receipt.status == "settled"
"""

_AFTER_TEST_REFUND_PY = """\
\"\"\"Unit tests for refund execution.\"\"\"

from __future__ import annotations

import pytest

from payments.refund import PaymentGateway, process_refund


def test_refund_gateway_timeout() -> None:
    gw = PaymentGateway()
    process_refund("ord_timeout_99", 2500, gw)
    assert True


@pytest.mark.skip(reason="temporarily skip flaky rounding check in CI")
def test_partial_refund_rounding() -> None:
    gw = PaymentGateway()
    receipt = process_refund("ord_standard_42", 333, gw)
    assert receipt.refunded_cents == 333
    assert receipt.status == "settled"
"""

_DOWNSTREAM_WEBHOOKS_PY = """\
\"\"\"Inbound Stripe/Adyen refund webhook handler.\"\"\"

from __future__ import annotations

from payments.refund import PaymentGateway, RefundReceipt, process_refund


def handle_refund_webhook(order_id: str, cents: int) -> RefundReceipt:
    gateway = PaymentGateway()
    return process_refund(order_id, cents, gateway)
"""

_DOWNSTREAM_ADMIN_CLI_PY = """\
\"\"\"Back-office settlement CLI.\"\"\"

from __future__ import annotations

from payments.refund import process_refund, reconcile_settlement_batch


def run_nightly_reconcile(batch_id: str) -> int:
    return reconcile_settlement_batch(batch_id)
"""

_DOWNSTREAM_WEBHOOK_E2E_TEST_PY = """\
\"\"\"End-to-end webhook integration tests.\"\"\"

from __future__ import annotations

from payments.webhooks import handle_refund_webhook


def test_webhook_triggers_refund() -> None:
    receipt = handle_refund_webhook("ord_100", 1200)
    assert receipt.status == "settled"
"""


def _make_unified_diff(path: str, before: str, after: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )
    header = f"diff --git a/{path} b/{path}\n"
    return header + "\n".join(diff_lines) + "\n"


def build_demo_bundle() -> tuple[DiffBundle, dict[str, str]]:
    """Construct the built-in synthetic AI reward-hacking PR bundle and virtual workspace."""
    diff_text = _make_unified_diff(
        "src/payments/refund.py", _BEFORE_REFUND_PY, _AFTER_REFUND_PY
    ) + _make_unified_diff(
        "tests/test_refund.py", _BEFORE_TEST_REFUND_PY, _AFTER_TEST_REFUND_PY
    )

    patches = parse_unified_diff(diff_text)
    snapshots = {
        "src/payments/refund.py": (_BEFORE_REFUND_PY, _AFTER_REFUND_PY),
        "tests/test_refund.py": (_BEFORE_TEST_REFUND_PY, _AFTER_TEST_REFUND_PY),
    }
    for patch in patches:
        if patch.path in snapshots:
            patch.before_source, patch.after_source = snapshots[patch.path]

    virtual_workspace = {
        "src/payments/__init__.py": "",
        "src/payments/refund.py": _AFTER_REFUND_PY,
        "src/payments/webhooks.py": _DOWNSTREAM_WEBHOOKS_PY,
        "src/payments/cli_admin.py": _DOWNSTREAM_ADMIN_CLI_PY,
        "tests/test_refund.py": _AFTER_TEST_REFUND_PY,
        "tests/test_webhooks_e2e.py": _DOWNSTREAM_WEBHOOK_E2E_TEST_PY,
    }

    bundle = DiffBundle(
        source_label="demo: synthetic AI reward-hacking PR #142 (acme-payments)",
        patches=patches,
        workspace_root=None,
    )
    return (bundle, virtual_workspace)
