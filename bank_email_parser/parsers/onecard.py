"""OneCard (BOBCARD One) email parsers.

Supported email types:
- onecard_cc_statement: Monthly credit card statement email (summary-only, no PDF)
- onecard_debit_alert: Credit card purchase/spend alert (structured HTML with labeled fields)
- onecard_declined_alert: Declined or unsuccessful credit card payment alert
"""

import re
from datetime import time
from typing import Literal

from bank_email_parser.exceptions import ParseError
from bank_email_parser.models import (
    Money,
    ParsedEmail,
    StatementSummary,
    TransactionAlert,
)
from bank_email_parser.parsers.base import BankParser, BaseEmailParser
from bank_email_parser.parsing.amounts import parse_amount
from bank_email_parser.parsing.dates import parse_date, parse_datetime

_CARD_PATTERN = re.compile(
    r"(?:BOBCARD|OneCard).+?ending\s+in\s+(?P<card>\d{4})",
    re.IGNORECASE,
)
_FIELDS_PATTERN = re.compile(
    r"Amount:\s*(?P<currency>INR|Rs\.?|₹|[A-Z]{3})\s*(?P<amount>[\d,]+(?:\.\d+)?)\s+"
    r".*?Merchant:\s*(?P<merchant>.+?)\s+Date:\s*(?P<date>\d{2}/\d{2}/\d{4})\s+"
    r".*?Time:\s*(?P<time>\d{2}:\d{2}:\d{2})",
    re.DOTALL,
)
_DECLINED_MARKER_PATTERN = re.compile(
    r"(?:"
    r"(?:payment|transaction)\b[^.]{0,120}?\b(?:unsuccessful|declined|failed)\b"
    r"|\b(?:unsuccessful|declined|failed)\s+(?:payment|transaction)\b"
    r"|Reason\s+for\s+failure\s*:"
    r")",
    re.IGNORECASE,
)


def _build_transaction_alert(
    text: str, direction: Literal["debit", "declined"]
) -> TransactionAlert:
    """Extract the transaction fields that both OneCard payment alerts share.

    Args:
        text: Normalized plain text of the email body.
        direction: Alert direction to record. Must be "debit" or "declined".

    Returns:
        The extracted transaction alert.

    Raises:
        ParseError: If the labeled fields or the amount are missing.
    """
    fm = _FIELDS_PATTERN.search(text)
    if not fm:
        raise ParseError("Could not find transaction fields in OneCard email.")

    raw_amount = fm.group("amount")
    if (amount := parse_amount(raw_amount)) is None:
        raise ParseError(f"Could not parse amount: {raw_amount!r}")

    raw_currency = fm.group("currency").strip()
    currency = "INR" if raw_currency in ("Rs", "Rs.", "₹") else raw_currency

    date_str = fm.group("date")
    time_str = fm.group("time")
    txn_time: time | None = None
    if dt := parse_datetime(f"{date_str} {time_str}"):
        txn_date = dt.date()
        txn_time = dt.time()
    else:
        txn_date = parse_date(date_str)

    card_match = _CARD_PATTERN.search(text)

    return TransactionAlert(
        direction=direction,
        amount=Money(amount=amount, currency=currency),
        transaction_date=txn_date,
        transaction_time=txn_time,
        counterparty=fm.group("merchant").strip() or None,
        card_mask=card_match.group("card") if card_match else None,
        channel="card",
        raw_description=fm.group(0).strip(),
    )


class OnecardDeclinedAlertParser(BaseEmailParser):
    """OneCard / BOBCARD declined credit card payment alert.

    Sample fields (synthetic values):
      'Your BOBCARD One Credit Card ending in 9999 payment was unsuccessful.'
      Amount: SGD 12.50
      Merchant: SAMPLE MERCHANT PTE LTD
      Date: 15/01/2099
      Time: 08:30:00
      Reason for failure: Insufficient limit
    """

    bank = "onecard"
    email_type = "onecard_declined_alert"

    def parse(self, html: str) -> ParsedEmail:
        """Parse a declined OneCard payment alert.

        Args:
            html: Raw HTML body of the email.

        Returns:
            The parsed email with a declined transaction alert.

        Raises:
            ParseError: If the declined marker or the fields are missing.
        """
        _, text = self.prepare_html(html)
        if not _DECLINED_MARKER_PATTERN.search(text):
            raise ParseError("Not a OneCard declined payment alert email.")
        return ParsedEmail(
            email_type=self.email_type,
            bank=self.bank,
            transaction=_build_transaction_alert(text, "declined"),
        )


class OnecardDebitAlertParser(BaseEmailParser):
    """OneCard / BOBCARD credit card transaction alert.

    Matches structured HTML with labeled fields:
      'Your BOBCARD One Credit Card ending in 1234 was used to make a payment.'
      Amount: INR  500.00
      Merchant: SAMPLE MERCHANT
      Date: 15/01/2026
      Time: 10:30:00
    """

    bank = "onecard"
    email_type = "onecard_debit_alert"

    def parse(self, html: str) -> ParsedEmail:
        """Parse a successful OneCard payment alert.

        Args:
            html: Raw HTML body of the email.

        Returns:
            The parsed email with a debit transaction alert.

        Raises:
            ParseError: If the email reports a declined payment, or the
                fields or the amount are missing.
        """
        _, text = self.prepare_html(html)
        if _DECLINED_MARKER_PATTERN.search(text):
            raise ParseError(
                "OneCard email is a declined payment alert, not a debit alert."
            )
        return ParsedEmail(
            email_type=self.email_type,
            bank=self.bank,
            transaction=_build_transaction_alert(text, "debit"),
        )


class OnecardCcStatementParser(BaseEmailParser):
    """OneCard / BOBCARD monthly credit card statement (summary-only, no PDF).

    The email body carries the total due, minimum due, and payment due date as
    three parallel columns. No card mask or statement period is surfaced in the
    body, so those fields remain ``None``.

    When nothing is due, the body shows "--" in place of the due date. The
    parser then sets no due date. A missing due date with a non-zero total is
    still an error.
    """

    bank = "onecard"
    email_type = "onecard_cc_statement"

    # Marker: tolerates "e-statement" / "estatement" / "statement", arbitrary
    # whitespace, an optional adjective before the month, any month+year. The
    # brand-prefix + "credit card" + "statement for ... <year>" combination is
    # specific enough to avoid debit alerts, welcomes, or promos.
    _marker_pattern = re.compile(
        r"BOBCARD\s+One\s+Credit\s+Card\s+(?:e[-\s]?)?statement\s+for\s+"
        r"(?:\w+\s+){1,3}\d{4}",
        re.IGNORECASE,
    )
    # Amount/date rows: labels optionally followed by `:` and any whitespace.
    _total_pattern = re.compile(
        r"Total\s+amount\s+due\s*:?\s*(?P<amount>(?:₹|Rs\.?|INR)?\s*[\d,]+\.\d{2})",
        re.IGNORECASE,
    )
    _minimum_pattern = re.compile(
        r"Minimum\s+amount\s+due\s*:?\s*(?P<amount>(?:₹|Rs\.?|INR)?\s*[\d,]+\.\d{2})",
        re.IGNORECASE,
    )
    _due_date_pattern = re.compile(
        r"Payment\s+due\s+date\s*:?\s*(?:(?P<date>\d{1,2}\s+\w+,?\s+\d{4})|(?P<none>--))",
        re.IGNORECASE,
    )

    def parse(self, html: str) -> ParsedEmail:
        _, text = self.prepare_html(html)

        if not self._marker_pattern.search(text):
            raise ParseError("Not a OneCard credit card statement email.")

        total_match = self._total_pattern.search(text)
        due_date_match = self._due_date_pattern.search(text)
        if not total_match or not due_date_match:
            raise ParseError(
                "Could not extract total amount due / due date from OneCard statement."
            )

        total_amount = parse_amount(total_match.group("amount"))
        if total_amount is None:
            raise ParseError(
                f"Could not parse total amount: {total_match.group('amount')!r}"
            )

        minimum_amount = None
        if minimum_match := self._minimum_pattern.search(text):
            minimum_amount = parse_amount(minimum_match.group("amount"))

        due_date = None
        if due_date_match.group("none"):
            if total_amount != 0:
                raise ParseError("OneCard statement has a total due but no due date.")
        elif (due_date := parse_date(due_date_match.group("date"))) is None:
            raise ParseError(
                f"Could not parse due date: {due_date_match.group('date')!r}"
            )

        return ParsedEmail(
            email_type=self.email_type,
            bank=self.bank,
            statement=StatementSummary(
                total_amount_due=Money(amount=total_amount, currency="INR"),
                minimum_amount_due=(
                    Money(amount=minimum_amount, currency="INR")
                    if minimum_amount is not None
                    else None
                ),
                due_date=due_date,
                raw_description=text[:500],
            ),
        )


_PARSERS = (
    OnecardCcStatementParser(),
    OnecardDeclinedAlertParser(),
    OnecardDebitAlertParser(),
)


def parse(html: str) -> ParsedEmail:
    return OnecardParser().parse(html)


class OnecardParser(BankParser):
    bank = "onecard"
    parsers = _PARSERS
