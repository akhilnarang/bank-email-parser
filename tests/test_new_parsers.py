"""Tests for newly added parsers: Kotak811 Transaction, Kotak CC Bill Paid,
ICICI CC Reversal, Axis NEFT (stub), and YES BANK account debit and
RTGS completion alerts."""

from datetime import date, time
from decimal import Decimal

import pytest
from bank_email_parser.api import parse_email
from bank_email_parser.exceptions import ParseError
from bank_email_parser.models import Money
from bank_email_parser.parsers.axis import AxisCcDebitAlertParser, AxisCcReversalParser


class TestKotak811TransactionParser:
    """Test Kotak811TransactionParser with synthetic HTML matching the observed format."""

    SAMPLE_HTML = """
    <html><body>
    <table width="100%">
      <tr><td>Hello Sample Customer Name,</td></tr>
      <tr><td>Your transaction for INR 4321.00 has been processed successfully.
        Here are your transaction details.</td></tr>
      <tr><td>Transaction ID: Ab3Xy7MnP5QrS9t246UvW8</td></tr>
      <tr><td>Amount: INR 4321.00</td></tr>
      <tr><td>Status: Successful</td></tr>
      <tr><td>Team Kotak811,</td></tr>
    </table>
    </body></html>
    """

    def test_parses_kotak811_transaction(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak811_transaction"
        assert result.bank == "kotak"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("4321.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.reference_number == "Ab3Xy7MnP5QrS9t246UvW8"

    def test_parses_rupee_symbol(self):
        html = """
        <html><body>
        <table>
          <tr><td>Your transaction for ₹ 12345.00 has been processed successfully.</td></tr>
          <tr><td>Transaction ID: Cd4Za8LpR6TuV1w357XyQ9</td></tr>
          <tr><td>Amount: ₹ 12345.00</td></tr>
          <tr><td>Status: SUCCESS</td></tr>
        </table>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak811_transaction"
        assert result.transaction.amount.amount == Decimal("12345.00")
        assert result.transaction.reference_number == "Cd4Za8LpR6TuV1w357XyQ9"

    def test_transaction_id_stops_at_punctuation(self):
        # The token after "Transaction ID:" must be a clean alphanumeric run;
        # trailing punctuation/boilerplate must not leak into the reference.
        html = """
        <html><body>
        <table>
          <tr><td>Your transaction for INR 4321.00 has been processed successfully.</td></tr>
          <tr><td>Transaction ID: Ab3Xy7MnP5QrS9t246, please retain this for your records.</td></tr>
        </table>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.reference_number == "Ab3Xy7MnP5QrS9t246"


class TestKotakCcBillPaidParser:
    """Test KotakCcBillPaidParser with synthetic HTML matching the observed format."""

    SAMPLE_HTML = """
    <html><body>
    <table width="100%">
      <tr><td>
        <p>
          Hello CUSTOMER,<br><br>
          Your credit card bill was paid successfully!<br><br>
          Bank: ICICI Credit card<br>
          Card no: **** 4242<br>
          Bill amount: ₹2,345<br>
          Paid on: 14 March 2024<br><br>
          Digitally yours,<br>
          Kotak811
        </p>
      </td></tr>
    </table>
    </body></html>
    """

    def test_parses_cc_bill_paid(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_bill_paid"
        assert result.bank == "kotak"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("2345")
        assert result.transaction.amount.currency == "INR"
        # The card mask in the email body identifies the *destination*
        # credit card (the one whose bill was paid), not the source
        # account (the user's Kotak savings). Emitting it as
        # ``card_mask`` makes the downstream linker mis-attach this
        # debit to the destination CC's account, which is exactly
        # backwards. Keep the destination card info inside
        # ``raw_description`` and let the linker fall back to the
        # bank-only path so the txn lands on the source Kotak account.
        assert result.transaction.card_mask is None
        assert result.transaction.channel == "netbanking"
        assert "**** 4242" in (result.transaction.raw_description or "")

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2024
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 14

    def test_extracts_bank_as_counterparty(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.counterparty is not None
        assert "ICICI" in result.transaction.counterparty

    def test_parses_hsbc_variant(self):
        html = """
        <html><body>
        <p>
          Hello CUSTOMER,<br><br>
          Your credit card bill was paid successfully!<br><br>
          Bank: HSBC Credit Card<br>
          Card no: **** 5151<br>
          Bill amount: ₹2,345<br>
          Paid on: 09 March 2024<br><br>
        </p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_bill_paid"
        # Destination card mask preserved in narration only — see comment
        # on ``test_parses_cc_bill_paid``.
        assert result.transaction.card_mask is None
        assert "**** 5151" in (result.transaction.raw_description or "")
        assert result.transaction.counterparty is not None
        assert "HSBC" in result.transaction.counterparty

    def test_parses_large_amount_with_commas(self):
        html = """
        <html><body>
        <p>
          Your credit card bill was paid successfully!<br>
          Bank: ICICI Credit card<br>
          Card no: **** 4242<br>
          Bill amount: ₹2,64,831.40<br>
          Paid on: 22 March 2024<br>
        </p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("264831.40")


class TestKotakCcTransactionParser:
    """Test KotakCcTransactionParser for credit card spend alerts."""

    SAMPLE_HTML = """
    <html><body>
    <p>Transaction Successful.<br>
    INR 58 spent at Sample Store on 09/04/26
    at 09:01:05 using your Kotak Credit Card x5544.<br>
    Your available credit limit is INR 50000.5.</p>
    </body></html>
    """

    def test_parses_cc_transaction(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_transaction"
        assert result.bank == "kotak"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("58")
        assert result.transaction.counterparty == "Sample Store"
        assert result.transaction.card_mask == "x5544"
        assert result.transaction.channel == "card"

    def test_parses_date_and_time(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 9
        assert result.transaction.transaction_time is not None

    def test_parses_credit_limit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("50000.5")

    def test_parses_without_credit_limit(self):
        html = """
        <html><body>
        <p>INR 1500.00 spent at Big Bazaar on 15/01/2026
        at 14:30:00 using your Kotak Credit Card x9988.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_transaction"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.counterparty == "Big Bazaar"
        assert result.transaction.balance is None

    def test_parses_on_variant(self):
        """'spent on MERCHANT' should also work (like 'spent at MERCHANT')."""
        html = """
        <html><body>
        <p>INR 250 spent on Swiggy on 20/03/26
        at 18:45:12 using your Kotak Credit Card x1122.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_transaction"
        assert result.transaction.counterparty == "Swiggy"


class TestKotakCardTransactionOnVariant:
    """Test KotakCardTransactionParser with 'on <merchant>' phrasing."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br>
    Your transaction of Rs.711.00 on Blinkit using Kotak Bank Debit Card XX4455
    on 11/04/2026 15:13:27 from your account XX9912 has been processed.<br>
    The transaction reference No is 912345678901 &amp; Available balance is Rs.12345.67.</p>
    </body></html>
    """

    def test_parses_on_variant(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_card_transaction"
        assert result.bank == "kotak"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("711.00")
        assert result.transaction.counterparty == "Blinkit"
        assert result.transaction.card_mask == "XX4455"
        assert result.transaction.account_mask == "XX9912"
        assert result.transaction.channel == "card"
        assert result.transaction.reference_number == "912345678901"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("12345.67")

    def test_parses_date_and_time(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 11
        assert result.transaction.transaction_time is not None

    def test_at_variant_still_works(self):
        """Ensure the original 'at <merchant>' phrasing still parses."""
        html = """
        <html><body>
        <p>Your transaction of Rs.2000.00 at SAMPLE STORE using Kotak Bank Debit Card XX1234
        on 15/01/2026 10:30:00 from your account XX5678 has been processed.
        The transaction reference No is 123456789012 &amp; Available balance is Rs.10000.00.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_card_transaction"
        assert result.transaction.counterparty == "SAMPLE STORE"
        assert result.transaction.amount.amount == Decimal("2000.00")

    def test_ist_timezone_variant(self):
        """Ensure 'IST' after the time is handled."""
        html = """
        <html><body>
        <p>Dear Customer,<br>
        Your transaction of Rs.5500.50 on SAMPLE MERCHANT using Kotak Bank Debit Card XX9999
        on 22/04/2026 22:36:25 IST from your account XX1234 has been processed.<br>
        The transaction reference No is 987654321098 &amp; Available balance is Rs.8765.43.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_card_transaction"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"
        assert result.transaction.card_mask == "XX9999"
        assert result.transaction.account_mask == "XX1234"
        assert result.transaction.amount.amount == Decimal("5500.50")
        assert result.transaction.reference_number == "987654321098"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("8765.43")
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.isoformat() == "2026-04-22"
        assert result.transaction.transaction_time is not None
        assert result.transaction.transaction_time.isoformat() == "22:36:25"


class TestIdfcCcDebitAlertParser:
    SAMPLE_HTML = """
    <html><body>
      <p>Dear Cardmember,</p>
      <p>Transaction Successful! INR 100.00 spent on your IDFC FIRST BANK
         Credit Card ending XX0000 at SAMPLE MERCHANT on 01 SEP 2026.
         Available Limit: INR 99999.99 .</p>
    </body></html>
    """

    # The "Zero Forex Markup" alert of an international purchase, as received.
    ZERO_FOREX_TEXT = (
        "Dear Cardmember, Congratulations! You have availed Zero Forex Markup "
        "on your international transaction. THB 100.00 was spent using your "
        "IDFC FIRST Bank Credit Card ending XX0000 at SAMPLE MERCHANT on "
        "01 SEP 2026 at 08:45 PM. Available Limit: INR 99999.99 Didn't make "
        "this transaction? To block your card, SMS CCBLOCK 0000 to 5676732 ."
    )

    @pytest.mark.parametrize(
        ("sample", "currency"),
        [("SAMPLE_HTML", "INR"), ("SAMPLE_HTML", "SGD"), ("ZERO_FOREX_TEXT", "THB")],
    )
    def test_parses_the_purchase_in_its_currency(self, sample, currency):
        html = getattr(self, sample).replace("INR 100.00", f"{currency} 100.00")

        result = parse_email("idfc", html)

        assert result.email_type == "idfc_cc_debit_alert"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("100.00")
        assert txn.amount.currency == currency
        assert txn.counterparty == "SAMPLE MERCHANT"
        assert txn.balance is not None
        assert txn.balance.amount == Decimal("99999.99")

    @pytest.mark.parametrize("merchant", ["SAMPLE MERCHANT", "CAFE via ROMA"])
    def test_parses_the_wallet_template_with_time(self, merchant):
        text = (
            "Dear Customer,\n\nThank you for banking with IDFC FIRST Bank!\n\n"
            "SGD 12.34 has been spent on your IDFC FIRST Bank Credit Card ending "
            f"in XXXX0000 at {merchant} via Google Pay on 01-SEP-26 at "
            "06:35 PM. Available Credit Limit: INR 99999.99.\n"
        )

        result = parse_email("idfc", text)

        assert result.email_type == "idfc_cc_debit_alert"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("12.34")
        assert txn.amount.currency == "SGD"
        assert txn.counterparty == merchant
        assert txn.card_mask == "XXXX0000"
        assert txn.transaction_date == date(2026, 9, 1)
        assert txn.transaction_time is not None
        assert txn.transaction_time.isoformat() == "18:35:00"
        assert txn.balance is not None
        assert txn.balance.amount == Decimal("99999.99")

    def test_a_zero_amount_gate_check_adds_no_transaction(self):
        text = (
            "Dear Customer, Thank you for banking with IDFC FIRST Bank! SGD 0.00 "
            "has been spent on your IDFC FIRST Bank Credit Card ending in "
            "XXXX0000 at BUS/MRT via Google Pay on 01-SEP-26 at 09:00 AM. "
            "Available Credit Limit: INR 99999.99. If you did not authorize this "
            "transaction, please block your card immediately through the IDFC "
            "FIRST Bank Mobile Banking App, call 1800-10-888, or SMS BLOCK 0000 "
            "to 5676732 from your registered mobile number."
        )

        result = parse_email("idfc", text)

        assert result.email_type == "idfc_cc_zero_amount_notice"
        assert result.transaction is None
        assert result.statement is None
        assert result.notice


class TestIdfcCcCreditAlertParser:
    """Test IDFC FIRST credit card payment received alerts."""

    SAMPLE_HTML = """
    <html><body>
      <p>Dear Customer,</p>
      <p>
        Payment of Rs. 1,234.56 was received on your FIRST Wealth Credit Card
        ending with XX1234 on 15 May 2099.
      </p>
      <p>Always You First,<br>IDFC FIRST Bank</p>
    </body></html>
    """

    def test_parses_payment_received(self):
        result = parse_email("idfc", self.SAMPLE_HTML)

        assert result.transaction is not None
        assert result.email_type == "idfc_cc_credit_alert"
        assert result.bank == "idfc"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("1234.56")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "XX1234"
        assert result.transaction.counterparty == "Payment received"
        assert result.transaction.channel == "card"

    def test_parses_transaction_date(self):
        result = parse_email("idfc", self.SAMPLE_HTML)

        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2099
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 15

    def test_parses_standing_instruction_payment(self):
        text = (
            "Dear Customer, Payment of Rs.1234.56 was credited towards your "
            "IDFC FIRST Bank Credit Card ending XX1234 on 15-05-2099. "
            "Always You First, Team Credit Card"
        )
        result = parse_email("idfc", text)

        assert result.email_type == "idfc_cc_credit_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("1234.56")
        assert result.transaction.card_mask == "XX1234"
        assert result.transaction.transaction_date == date(2099, 5, 15)


class TestEquitasCcStatementParser:
    """Test Equitas credit card statement email parsing."""

    SAMPLE_HTML = """
    <html><body>
      <table>
        <tr><td><b>Dear SAMPLE CUSTOMER,</b></td></tr>
        <tr>
          <td>
            We hope you are enjoying the choices that you have made with Equitas
            Credit Card. Enclosed is credit card e-statement for your reference.
          </td>
        </tr>
        <tr>
          <td>
            Your e-statement is in Adobe Acrobat PDF format.
          </td>
        </tr>
        <tr><td><b>Open your E-Statement with the Password:</b></td></tr>
        <tr>
          <td>
            Enter the first four letters of your name in UPPER CASE and your date
            of birth in DDMM format.
          </td>
        </tr>
        <tr><td>Regards, Equitas Small Finance Bank</td></tr>
      </table>
    </body></html>
    """

    def test_parses_statement_email(self):
        result = parse_email("equitas", self.SAMPLE_HTML)

        assert result.email_type == "equitas_cc_statement"
        assert result.bank == "equitas"
        assert result.transaction is None
        assert result.password_hint is not None
        assert "UPPER CASE" in result.password_hint
        assert "DDMM" in result.password_hint

    def test_rejects_generic_statement_without_equitas_anchor(self):
        html = """
        <html><body>
          <p>Your credit card e-statement is ready.</p>
          <p>Open your e-statement with the password.</p>
          <p>Your e-statement is in Adobe Acrobat PDF format.</p>
        </body></html>
        """

        with pytest.raises(ParseError):
            parse_email("equitas", html)


class TestEquitasCcPaymentAlertParser:
    """Test Equitas credit card payment received email parsing."""

    SAMPLE_HTML = """
    <html><body>
      <p>Dear Mr. Sample Customer,</p>
      <p>Greetings from Equitas Small Finance Bank!</p>
      <p>We inform you that INR 12,345.00 was received on 05/05/2026
      and was credited to your Equitas Credit Card XX9999.</p>
      <p>Best Regards,<br/>Equitas Small Finance Bank</p>
    </body></html>
    """

    def test_parses_payment_received(self):
        result = parse_email("equitas", self.SAMPLE_HTML)

        assert result.email_type == "equitas_cc_payment_alert"
        assert result.bank == "equitas"
        assert result.transaction is not None
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("12345.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "9999"
        assert result.transaction.counterparty == "Payment received"
        assert result.transaction.channel == "card"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 5

    def test_parses_plain_text_email(self):
        text = (
            "Dear Mr. Sample,\n\n"
            "We inform you that INR 1,234.56 was received on 12/04/2026 and was "
            "credited to your Equitas Credit Card XX8765.\n"
        )
        result = parse_email("equitas", text)

        assert result.email_type == "equitas_cc_payment_alert"
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("1234.56")
        assert result.transaction.card_mask == "8765"

    def test_does_not_match_spend_alert(self):
        text = (
            "We inform you that INR 1,500.00 was spent on your Equitas Credit Card "
            "ending with 9999 at SAMPLE STORE on 15-01-2026 at 02:23:51 pm. "
            "Your available balance is INR 50,000.00."
        )
        result = parse_email("equitas", text)

        assert result.email_type == "equitas_cc_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"


class TestKotakUpiReversalParser:
    """Test KotakUpiReversalParser with UPI reversal credit email."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br><br>
    Rs. 300.00 is credited to your Kotak Bank Account XXXXXX5678
    for reversal of UPI transaction NA-a1b2c3d4-e5f6-7890-abcd-ef0123456789.<br><br>
    Please check A/c activity for more details in Kotak Mobile Banking App.<br><br>
    We look forward to your continued patronage.<br><br>
    Warm regards,<br>Kotak Mahindra Bank<br><br>
    This message was sent by the System :01/04/26 03:17</p>
    </body></html>
    """

    def test_parses_upi_reversal(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_upi_reversal"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("300.00")
        assert result.transaction.account_mask == "XXXXXX5678"
        assert (
            result.transaction.reference_number
            == "NA-a1b2c3d4-e5f6-7890-abcd-ef0123456789"
        )
        assert result.transaction.channel == "upi"

    def test_parses_date_and_time(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 1
        assert result.transaction.transaction_time is not None

    def test_parses_without_footer_date(self):
        """Reversal should still parse even without the System timestamp footer."""
        html = """
        <html><body>
        <p>Rs. 300.00 is credited to your Kotak Bank Account XX1234
        for reversal of UPI transaction ABC-123.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_upi_reversal"
        assert result.transaction.amount.amount == Decimal("300.00")
        assert result.transaction.reference_number == "ABC-123"
        assert result.transaction.transaction_date is None


class TestKotakNeftCreditParser:
    """Test KotakNeftCreditParser for NEFT incoming credit (Email #280)."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br><br>
    Rs. 50000 has been credited to your Kotak Bank a/c XX5678 on 31-MAR-26
    via NEFT transaction from Acme Corp.<br>
    Your Unique Transaction Reference Number (UTR) is: INDBH0000000001234<br><br>
    Details of your transaction:<br>
    AMOUNT : INR 50000<br>
    SENDER : Acme Corp<br>
    SENDER BRANCH IFSC : INDB0000006<br>
    UNIQUE TRANSACTION REFERENCE NUMBER (UTR) : INDBH0000000001234<br>
    DATE OF CREDIT : 31-MAR-26<br><br>
    Warm Regards,<br>Team Kotak Mahindra Bank</p>
    </body></html>
    """

    def test_parses_neft_credit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_neft_credit"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("50000")
        assert result.transaction.account_mask == "XX5678"
        assert result.transaction.counterparty == "Acme Corp"
        assert result.transaction.reference_number == "INDBH0000000001234"
        assert result.transaction.channel == "neft"

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 31

    def test_parses_without_utr(self):
        html = """
        <html><body>
        <p>INR 2500.00 has been credited to your Kotak Bank a/c XX9912
        on 15-JAN-26 via NEFT transaction from Test Sender.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_neft_credit"
        assert result.transaction.amount.amount == Decimal("2500.00")
        assert result.transaction.counterparty == "Test Sender"
        assert result.transaction.reference_number is None


class TestKotakNachDebitParser:
    """Test KotakNachDebitParser with NACH/ECS debit email."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br><br>
    Your account XXXXXXXX5678 has been debited towards NACH/ECS transaction as per details below.<br><br>
    Beneficiary: IDFC FIRST BANK<br>
    UMRN Number: KKBK0000000000123456<br>
    Amount: Rs.5,000.00<br>
    Transaction date : 03/04/2026<br><br>
    Thank you for banking with us.<br>
    Regards,<br>Kotak Mahindra Bank Ltd.<br><br>
    This message was sent by the System :03/04/26 10:20</p>
    </body></html>
    """

    def test_parses_nach_debit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_nach_debit"
        assert result.bank == "kotak"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("5000.00")
        assert result.transaction.account_mask == "XXXXXXXX5678"
        assert result.transaction.counterparty == "IDFC FIRST BANK"
        assert result.transaction.reference_number is None
        assert result.transaction.channel == "nach"

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 3

    def test_parses_without_beneficiary(self):
        html = """
        <html><body>
        <p>Your account XX9988 has been debited towards NACH/ECS transaction as per details below.<br>
        UMRN Number: KKBK1234567890<br>
        Amount: Rs.1,500.00<br>
        Transaction date : 15/01/2026</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_nach_debit"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.counterparty is None
        assert result.transaction.reference_number is None


class TestIciciCcReversalParser:
    """Test ICICI CC merchant credit refund parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <table><tr><td>Dear Customer,</td><td>Jan 15, 2026</td></tr>
    <tr><td>Greetings from ICICI Bank.<br><br>
    We have received merchant credit refund on your ICICI Bank Credit Card XX1234
    for INR 1,234.56 on January 14, 2026 from SAMPLE MERCHANT.<br><br>
    We wish to inform you that this refund will not be considered as payment.
    </td></tr></table>
    </body></html>
    """

    def test_parses_cc_reversal(self):
        result = parse_email("icici", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "icici_cc_reversal"
        assert result.bank == "icici"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("1234.56")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "XX1234"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"
        assert result.transaction.channel == "card"

    def test_parses_date(self):
        result = parse_email("icici", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 1
        assert result.transaction.transaction_date.day == 14

    def test_multiword_merchant_name(self):
        html = """
        <html><body>
        We have received merchant credit refund on your ICICI Bank Credit Card XX0003
        for INR 535 on December 19, 2022 from SAMPLE MULTI WORD MERCHANT.
        </body></html>
        """
        result = parse_email("icici", html)
        assert result.transaction is not None
        assert result.transaction.counterparty == "SAMPLE MULTI WORD MERCHANT"
        assert result.transaction.amount.amount == Decimal("535")
        assert result.transaction.card_mask == "XX0003"

    def test_non_matching_email_raises(self):
        html = "<html><body>Some unrelated ICICI content</body></html>"
        with pytest.raises(ParseError):
            parse_email("icici", html)


def _axis_cc_card_html(rows: list[tuple[str, str]]) -> str:
    """Build the Axis CC label/value card layout from (label, value) pairs.

    All data here is synthetic.
    """
    divs = "".join(
        f'<div style="font-size:12px;color:#777777;">{label}</div>'
        f'<div style="font-size:14px;color:#333333;">{value}</div>'
        for label, value in rows
    )
    return f"<html><body><table><tr><td>{divs}</td></tr></table></body></html>"


AXIS_CC_SPEND_HTML = _axis_cc_card_html(
    [
        ("Transaction Amount:", "INR 58210"),
        ("Merchant Name:", "SAMPLEMART ONLINE"),
        ("Axis Bank Credit Card No.", "XX4023"),
        ("Date &amp; Time:", "12-02-2026, 11:05:00 IST"),
        ("Available Limit*:", "INR 240100"),
        ("Total Credit Limit*:", "INR 300000"),
    ]
)

AXIS_CC_REVERSAL_HTML = _axis_cc_card_html(
    [
        ("Transaction Amount:", "INR 58210"),
        ("Merchant Name:", "SAMPLEMART ONLINE"),
        ("Axis Bank Credit Card No.", "XX4023"),
        ("Date &amp; Time:", "12-02-26, 18:22:10 IST"),
        ("Transaction Status:", "REVERSED"),
    ]
)


AXIS_CC_BLANK_STATUS_HTML = _axis_cc_card_html(
    [
        ("Transaction Amount:", "INR 58210"),
        ("Merchant Name:", "SAMPLEMART ONLINE"),
        ("Axis Bank Credit Card No.", "XX4023"),
        ("Date &amp; Time:", "12-02-26, 18:22:10 IST"),
        ("Transaction Status:", ""),
    ]
)


class TestAxisCcStatusLabelVariants:
    """The status field decides the sign, so it must survive benign markup
    variation, and must fail closed when it is visibly present but unreadable.

    Every body here would have parsed as axis_cc_debit_alert/debit before the
    extractor tracked label presence apart from value extraction.
    """

    def test_value_inside_intervening_wrapper_div(self):
        """Load-bearing: status present, value nested one level deeper.

        The value is readable, so this is a reversal, not a refusal.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            '<div style="color:#777777;">Transaction Status:</div>'
            '<div><span><div style="color:#333333;">REVERSED</div></span></div>'
            "</td></tr></table></body></html>"
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"

    def test_nbsp_in_status_label(self):
        """Load-bearing: the label reads 'Transaction&nbsp;Status:'.

        Label whitespace is normalized, so the field is still recognized and
        the body routes to a credit.
        """
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 7310"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Transaction&nbsp;Status:", "REVERSED"),
            ]
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"

    def test_spaced_style_declaration_on_status_label(self):
        """Load-bearing: status label styled 'color: #777777' with a space.

        Only the status pair is spaced; the amount and merchant use the tight
        form. That combination is the dangerous one — with the amount still
        readable, the body parses cleanly and the unseen status silently
        yields a debit. Spacing every style instead would abort on the missing
        amount and mask the sign inversion behind an unrelated error.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            '<div style="color: #777777;">Transaction Status:</div>'
            '<div style="color: #333333;">REVERSED</div>'
            "</td></tr></table></body></html>"
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"

    def test_status_label_with_no_value_sibling_fails_closed(self):
        """Load-bearing: the status label is the last node, so it has no value.

        The label is visible but unreadable. That is not a spend; it is a body
        we do not understand, and inferring 'debit' from it would book the
        wrong sign silently.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Transaction Status:</div>'
            "</td></tr></table></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_status_value_in_unrecognized_style_fails_closed(self):
        """Load-bearing: status label present, value div styled unrecognizably."""
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Transaction Status:</div>'
            '<div style="color:#0a0a0a;">REVERSED</div>'
            "</td></tr></table></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_status_label_split_across_inline_markup(self):
        """Load-bearing: label text broken by a span.

        bs4 joins descendant strings with no separator, so the label reads
        'TransactionStatus:' and stops matching its own name. Recognizing it
        anyway routes this to a credit rather than merely refusing it.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            '<div style="color:#777777;">Transaction <span>Status:</span></div>'
            '<div style="color:#333333;">REVERSED</div>'
            "</td></tr></table></body></html>"
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"

    def test_unstyled_status_label_fails_closed(self):
        """Load-bearing: the status label carries no recognizable style, so the
        label walk cannot see it at all.

        The card text still says 'Transaction Status', and presence is probed
        independently of the walk, so this refuses instead of reading the
        walk's silence as absence and booking a debit.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            "<div>Transaction Status:</div>"
            '<div style="color:#333333;">REVERSED</div>'
            "</td></tr></table></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_prose_mentioning_the_label_does_not_refuse_a_spend(self):
        """Load-bearing: presence is an exact-label test, not a text search.

        A sentence mentioning the label sits right beside the real fields, so
        no boundary between card and prose separates them. Only equality does:
        this text is never exactly 'Transaction Status'. A substring search
        would refuse a legitimate spend here, trading the sign error for a
        loss error — real transactions spooled — and both are severe.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            '<div style="color:#777777;">Axis Bank Credit Card No.</div>'
            '<div style="color:#333333;">XX4023</div>'
            '<div style="color:#777777;">Available Limit*:</div>'
            '<div style="color:#333333;">INR 240100</div>'
            "<div>To check Transaction Status for any payment, visit the app.</div>"
            "</td></tr></table></body></html>"
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_debit_alert"
        assert result.transaction.direction == "debit"

    def test_unstyled_status_row_beside_a_nested_card_is_not_a_debit(self):
        """Load-bearing: the readable fields sit in an inner wrapper while an
        unstyled status row sits outside it, in the same card.

        Any boundary inferred from where the recognized labels live excludes
        this status row, and the exclusion reads as absence — a debit on a
        reversal. Presence is decided per-node instead, so no boundary has to
        be guessed correctly for the reversal to be noticed.
        """
        html = (
            "<html><body><table><tr><td>"
            '<div class="inner">'
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Merchant Name:</div>'
            '<div style="color:#333333;">SAMPLEMART ONLINE</div>'
            "</div>"
            "<div>Transaction Status:</div><div>REVERSED</div>"
            "</td></tr></table></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_unreadable_status_never_becomes_a_debit(self):
        """The refusal must hold at the parser that hardcodes the sign, not
        only via registry ordering."""
        html = (
            "<html><body><table><tr><td>"
            '<div style="color:#777777;">Transaction Amount:</div>'
            '<div style="color:#333333;">INR 7310</div>'
            '<div style="color:#777777;">Transaction Status:</div>'
            "</td></tr></table></body></html>"
        )
        with pytest.raises(ParseError):
            AxisCcDebitAlertParser().parse(html)


class TestAxisCcSpendAndReversal:
    """Spend and reversal share one HTML layout and differ only in
    'Transaction Status', so the sign must key on that field."""

    def test_a_status_sharing_its_node_with_its_value_is_still_seen(self):
        """A status a reader can see is a status, however the markup breaks.

        The label and its value may arrive in one node rather than two. That
        is the same field on the page, so it may not be read as the field's
        absence -- absence is what marks a spend, and this body says REVERSED
        in plain sight. It refuses instead: the value cannot be read from a
        node the label already occupies, and a refusal is visible where a
        debit would be silent.
        """
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 58210"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Axis Bank Credit Card No.", "XX4023"),
                ("Date &amp; Time:", "12-02-26, 18:22:10 IST"),
            ]
        ).replace(
            "</td></tr></table></body></html>",
            '<div style="font-size:12px;color:#777777;">Transaction Status: REVERSED</div>'
            "</td></tr></table></body></html>",
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_a_status_whose_value_is_nested_in_its_label_is_still_seen(self):
        """The value nested inside the label node, rather than beside it."""
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 58210"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Axis Bank Credit Card No.", "XX4023"),
                ("Date &amp; Time:", "12-02-26, 18:22:10 IST"),
            ]
        ).replace(
            "</td></tr></table></body></html>",
            '<div style="font-size:12px;color:#777777;">Transaction Status: '
            '<span style="font-size:14px;color:#333333;">REVERSED</span></div>'
            "</td></tr></table></body></html>",
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_a_blank_status_is_not_a_missing_one(self):
        """A layout carrying the status field, but blank, is not a spend.

        Only a body with no status field at all is a spend. A blank value means
        the field is there and says nothing, which is unread rather than absent
        — and guessing "spend" from it books a debit, so a blank status on a
        reversal would land with its sign inverted and nothing to show for it.
        """
        with pytest.raises(ParseError):
            parse_email("axis", AXIS_CC_BLANK_STATUS_HTML)

    def test_parses_spend_as_debit(self):
        result = parse_email("axis", AXIS_CC_SPEND_HTML)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_debit_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("58210")
        assert result.transaction.counterparty == "SAMPLEMART ONLINE"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("240100")

    def test_parses_reversal_as_credit(self):
        result = parse_email("axis", AXIS_CC_REVERSAL_HTML)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("58210")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.counterparty == "SAMPLEMART ONLINE"
        assert result.transaction.card_mask == "XX4023"
        assert result.transaction.channel == "card"
        # Two-digit year in the reversal's Date & Time must still resolve.
        assert result.transaction.transaction_date == date(2026, 2, 12)
        assert result.transaction.transaction_time == time(18, 22, 10)
        # No Available Limit is sent on a reversal.
        assert result.transaction.balance is None

    def test_spend_and_reversal_net_to_zero(self):
        """The regression this guards: a charge and its reversal were both
        recorded as debits, doubling the amount instead of cancelling."""
        spend = parse_email("axis", AXIS_CC_SPEND_HTML)
        reversal = parse_email("axis", AXIS_CC_REVERSAL_HTML)
        assert spend.transaction is not None
        assert reversal.transaction is not None

        def signed(txn):
            return -txn.amount.amount if txn.direction == "debit" else txn.amount.amount

        assert signed(spend.transaction) + signed(reversal.transaction) == Decimal("0")

    def test_debit_parser_refuses_reversal_directly(self):
        """The debit parser hardcodes a sign, so it must reject a reversal on
        its own rather than relying on registry ordering to shield it."""
        parser = AxisCcDebitAlertParser()
        with pytest.raises(ParseError):
            parser.parse(AXIS_CC_REVERSAL_HTML)

    def test_debit_parser_refuses_unknown_status(self):
        """An unrecognized status has no established sign; failing loudly is
        preferable to silently booking it as a spend."""
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 1200"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Axis Bank Credit Card No.", "XX4023"),
                ("Transaction Status:", "SOME UNSEEN STATUS"),
            ]
        )
        parser = AxisCcDebitAlertParser()
        with pytest.raises(ParseError):
            parser.parse(html)

    def test_unknown_status_does_not_fall_through_to_debit(self):
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 1200"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Axis Bank Credit Card No.", "XX4023"),
                ("Transaction Status:", "SOME UNSEEN STATUS"),
            ]
        )
        with pytest.raises(ParseError):
            parse_email("axis", html)

    def test_reversal_parser_refuses_spend(self):
        parser = AxisCcReversalParser()
        with pytest.raises(ParseError):
            parser.parse(AXIS_CC_SPEND_HTML)

    def test_reversal_status_match_is_case_insensitive(self):
        html = _axis_cc_card_html(
            [
                ("Transaction Amount:", "INR 990"),
                ("Merchant Name:", "SAMPLEMART ONLINE"),
                ("Axis Bank Credit Card No.", "XX4023"),
                ("Transaction Status:", "Reversed"),
            ]
        )
        result = parse_email("axis", html)
        assert result.transaction is not None
        assert result.email_type == "axis_cc_reversal"
        assert result.transaction.direction == "credit"


class TestAxisNeftStub:
    """Test that the Axis NEFT parser raises NotImplementedError."""

    def test_raises_not_implemented(self):
        """The stub should raise ParseError (wrapping NotImplementedError)
        when no other parser matches."""
        html = "<html><body>NEFT is initiated from your Axis Bank account</body></html>"
        with pytest.raises(ParseError):
            parse_email("axis", html)


class TestBomUpiDebitAlertParser:
    """Test Bank of Maharashtra UPI debit alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,</p>
    <p>Your A/c No xx 4521 debited by INR 2,500.00 on 15-JAN-2026
    with UPI RRN :412356789012. A/c Bal is INR 12.50 CR and AVL Bal is INR 12.50 CR</p>
    </body></html>
    """

    def test_parses_bom_upi_debit(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "bom_upi_debit_alert"
        assert result.bank == "bom"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("2500.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "xx 4521"
        assert result.transaction.channel == "upi"
        assert result.transaction.reference_number == "412356789012"

    def test_parses_date(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 1
        assert result.transaction.transaction_date.day == 15

    def test_parses_balance(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("12.50")

    def test_parses_without_balance(self):
        html = """
        <html><body>
        <p>Your A/c No XX7890 debited by INR 500.00 on 03-FEB-2026
        with UPI RRN :998877665544.</p>
        </body></html>
        """
        result = parse_email("bom", html)
        assert result.transaction is not None
        assert result.email_type == "bom_upi_debit_alert"
        assert result.transaction.amount.amount == Decimal("500.00")
        assert result.transaction.balance is None
        assert result.transaction.account_mask == "XX7890"

    def test_parses_large_amount(self):
        html = """
        <html><body>
        <p>Your A/c No xx 3456 debited by INR 1,00,000.00 on 28-MAR-2026
        with UPI RRN :123456789012. A/c Bal is INR 0.13 CR and AVL Bal is INR 0.13 CR</p>
        </body></html>
        """
        result = parse_email("bom", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("100000.00")
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("0.13")

    def test_rejects_non_bom_email(self):
        html = "<html><body>Some random email</body></html>"
        with pytest.raises(ParseError):
            parse_email("bom", html)


class TestBomNeftCreditAlertParser:
    """Test Bank of Maharashtra NEFT credit alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,</p>
    <p>Your A/c No xx1234 has been credited by Rs. 5,000.00 on 28-MAR-2026
    SAMPLE0001 NEFT SAMPLE000000001 SENDER REF.
    A/c Bal is Rs. 1,000.00CR and AVL Bal is Rs.1,000.00</p>
    <p>Yours Faithfully,<br>Bank of Maharashtra</p>
    </body></html>
    """

    def test_parses_bom_neft_credit(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "bom_neft_credit_alert"
        assert result.bank == "bom"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("5000.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "xx1234"
        assert result.transaction.channel == "neft"
        assert result.transaction.reference_number == "SAMPLE000000001"

    def test_parses_date(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 28

    def test_parses_balance(self):
        result = parse_email("bom", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("1000.00")

    def test_parses_without_balance(self):
        html = """
        <html><body>
        <p>Your A/c No xx5678 has been credited by Rs. 500.00 on 03-FEB-2026
        OTHER00 NEFT OTHER000000001 SENDER NAME.</p>
        </body></html>
        """
        result = parse_email("bom", html)
        assert result.transaction is not None
        assert result.email_type == "bom_neft_credit_alert"
        assert result.transaction.amount.amount == Decimal("500.00")
        assert result.transaction.balance is None

    def test_parses_large_amount(self):
        html = """
        <html><body>
        <p>Your A/c No xx9999 has been credited by Rs. 1,50,000.00 on 15-JAN-2026
        TEST0001 NEFT TEST000000001 BENEFICIARY REF.
        A/c Bal is Rs. 2,00,000.00CR and AVL Bal is Rs.2,00,000.00</p>
        </body></html>
        """
        result = parse_email("bom", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("150000.00")
        assert result.transaction.reference_number == "TEST000000001"


class TestKotakImpsCreditParser:
    """Test Kotak IMPS credit alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Sample Customer,</p>
    <p>We wish to inform you that your account xx4521 is credited by Rs. 25000.00
    on 12-Apr-2026 for IMPS transaction.</p>
    <p>Please find the details as below:<br>
    Sender Name: Test Sender<br>
    Sender Mobile No: 9190XX1234<br>
    IMPS Reference No: 610202772071<br>
    Remarks : Test Sender</p>
    </body></html>
    """

    def test_parses_kotak_imps_credit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_imps_credit"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("25000.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "xx4521"
        assert result.transaction.channel == "imps"
        assert result.transaction.reference_number == "610202772071"
        assert result.transaction.counterparty == "Test Sender"

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 12

    def test_parses_with_inr_prefix(self):
        html = """
        <html><body>
        <p>your account XX7890 is credited by INR 1500.00 on 05-Mar-2026 for IMPS transaction.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_imps_credit"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.account_mask == "XX7890"

    def test_parses_without_optional_fields(self):
        html = """
        <html><body>
        <p>your account xx3456 is credited by Rs. 500.00 on 01-Jan-2026 for IMPS transaction.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_imps_credit"
        assert result.transaction.amount.amount == Decimal("500.00")
        assert result.transaction.counterparty is None
        assert result.transaction.reference_number is None

    def test_parses_large_amount_with_commas(self):
        html = """
        <html><body>
        <p>your account xx5678 is credited by Rs. 1,00,000.00 on 28-Feb-2026 for IMPS transaction.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("100000.00")


class TestHdfcUpiAlertParser:
    """Test HDFC UPI savings-account debit/credit alerts.

    Two notification formats coexist in production. The classic format
    used ``has been debited from account X to VPA Y`` + ``UPI transaction
    reference number is N``. The newer format (observed mid-2026) uses
    ``is debited from your account ending X towards VPA Y`` + ``UPI
    transaction reference no.: N``. Both must parse.
    """

    def test_parses_classic_debit_format(self):
        html = """
        <html><body>
        Rs.5000.00 has been debited from account 1234 to VPA merchant@upi Sample Merchant on 15-01-26.
        Your UPI transaction reference number is 123456789012.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_upi_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("5000.00")
        assert result.transaction.account_mask == "1234"
        assert result.transaction.counterparty == "Sample Merchant"
        assert result.transaction.reference_number == "123456789012"
        assert result.transaction.channel == "upi"

    def test_parses_new_debit_format_with_towards_and_ref_no(self):
        """Newer wording shipped alongside the classic format: the verb
        is ``is debited`` not ``has been debited``, the account is
        referred to as ``account ending X`` not ``account X``, the
        preposition is ``towards VPA`` not ``to VPA``, and the reference
        label is ``UPI transaction reference no.: N`` not ``...
        reference number is N``. Each substitution alone breaks the
        strict pattern."""
        html = """
        <html><body>
        Dear Customer, Greetings from HDFC Bank!
        Rs.5000.00 is debited from your account ending 1234 towards VPA sample.merchant@bank (Sample Merchant) on 08-05-26.
        UPI transaction reference no.: 100200300400.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_upi_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("5000.00")
        assert result.transaction.account_mask == "1234"
        assert result.transaction.counterparty == "Sample Merchant"
        assert result.transaction.reference_number == "100200300400"
        assert result.transaction.channel == "upi"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 8

    def test_parses_itemised_credit_format(self):
        """Third credit wording (observed May 2026). The sentence names no
        sender; the sender, VPA and reference sit in a lettered list after
        it, the VPA is in parentheses, and the reference label is ``UPI
        Reference No.:``. The parser must read the sender from the list,
        not from the sentence."""
        html = """
        <html><body>
        Dear Customer, Greetings from HDFC Bank!
        We're writing to inform you that Rs.5000.00 has been successfully
        credited to your HDFC Bank account ending in 1234.
        Transaction Details:
        a. Date: 13-05-26
        b. Sender: SAMPLE SENDER PRIVATE LIMITED (VPA: sample.sender@bank)
        c. UPI Reference No.: 100200300400
        Need Help? India (Toll-Free): 1800 000 0000
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_upi_alert"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("5000.00")
        assert result.transaction.account_mask == "1234"
        assert result.transaction.counterparty == "SAMPLE SENDER PRIVATE LIMITED"
        assert result.transaction.reference_number == "100200300400"
        assert result.transaction.channel == "upi"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 13


class TestHdfcRupayUpiDebitParser:
    """Test HDFC RuPay credit card UPI debit alerts."""

    SAMPLE_HTML = """
    <html><body>
    <table width="600" align="center">
      <tr><td>Dear Customer,</td></tr>
      <tr>
        <td>
          Rs.44.00 has been debited from your HDFC Bank RuPay Credit Card XX4242
          to merchant123@ptys Sample Merchant on 25-03-26.
          Your UPI transaction reference number is 123456789012.
        </td>
      </tr>
      <tr><td>Warm Regards,<br>HDFC Bank</td></tr>
    </table>
    </body></html>
    """

    def test_parses_rupay_upi_debit(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "hdfc_rupay_upi_debit"
        assert result.bank == "hdfc"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("44.00")
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 25
        assert result.transaction.card_mask == "XX4242"
        assert result.transaction.counterparty == "Sample Merchant"
        assert result.transaction.reference_number == "123456789012"
        assert result.transaction.channel == "upi"

    def test_parses_variant_without_merchant_name(self):
        html = """
        <html><body>
        Rs.500.00 has been debited from your HDFC Bank RuPay Credit Card ending 1234
        to VPA merchant@upi on 15-01-26. Your UPI transaction reference number is 123456789012.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_rupay_upi_debit"
        assert result.transaction.card_mask == "1234"
        assert result.transaction.counterparty == "merchant@upi"
        assert result.transaction.reference_number == "123456789012"

    def test_parses_credited_to_vpa_variant(self):
        """Newer RuPay shape: 'is debited ... and credited to VPA x (Merchant)
        on DD Mon, YYYY.' with a 'reference no.:' label and a spelled-out date."""
        html = """
        <html><body>
        Rs.12.00 is debited from your HDFC Bank RuPay Credit Card ending 1234
        and credited to VPA merchant.rzp@hdfcbank (Sample Merchant Pvt Ltd) on 19 May, 2026.
        UPI transaction reference no.: 123456789012
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_rupay_upi_debit"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("12.00")
        assert result.transaction.card_mask == "1234"
        assert result.transaction.counterparty == "Sample Merchant Pvt Ltd"
        assert result.transaction.reference_number == "123456789012"
        assert result.transaction.channel == "upi"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 19

    def test_ignores_unrelated_reference_before_upi_ref(self):
        """A non-UPI 'reference no.:' (e.g. a complaint ref) appearing before the
        real UPI reference must not be captured as the reference number."""
        html = """
        <html><body>
        Rs.12.00 is debited from your HDFC Bank RuPay Credit Card ending 1234
        and credited to VPA merchant.rzp@hdfcbank (Sample Merchant Pvt Ltd) on 19 May, 2026.
        For complaints, quote reference no.: 999999.
        UPI transaction reference no.: 123456789012
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.transaction.reference_number == "123456789012"


class TestHdfcAccountTransferDebitParser:
    """HDFC savings-to-PPF/SSY transfer debit email."""

    SAMPLE_HTML = """
    <html><body>
    Dear Customer,
    Thank you for banking with HDFC Bank.
    You have transferred Rs. 1,00,000.00 to your PPF/Sukanya Samriddhi Yojana
    Account No. ending with XX0000 from your A/c No. XX1111, through Online
    Banking on 05-06-2026.
    Not you? Call 18002586161
    Warm Regards, HDFC Bank
    </body></html>
    """

    def test_parses_ppf_transfer_debit(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "hdfc_account_transfer_debit_alert"
        assert result.bank == "hdfc"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("100000.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XX1111"
        assert result.transaction.counterparty == "PPF/SSY A/c XX0000"
        assert result.transaction.channel == "online"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 6
        assert result.transaction.transaction_date.day == 5


class TestHdfcAccountCreditAlertParser:
    """HDFC savings-account inbound NEFT credit email.

    "You have received a credit ... Amount received / Account / Date /
    Reference Details: NEFT Cr-<route>-<remitter>-<beneficiary>-<UTR>".
    Counterparty is the remitter.
    """

    SAMPLE_HTML = """
    <html><body>
    HDFC BANK Dear Customer,
    You have received a credit in your HDFC Bank account.
    Details of the transaction:
    Amount received: INR 100.00
    Account: XX0000
    Date: 29-JUN-2026
    Reference Details: NEFT Cr-SAMPLE0INBX01-Sample Remitter Inc-Customer Name-SAMPLEH00000000000
    Available Balance: INR 200.00
    Thank you for banking with HDFC Bank. Warm Regards, HDFC Bank
    </body></html>
    """

    def test_parses_neft_credit(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "hdfc_account_credit_alert"
        assert result.bank == "hdfc"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("100.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XX0000"
        assert result.transaction.counterparty == "Sample Remitter Inc"
        assert result.transaction.channel == "neft"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("200.00")
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 6
        assert result.transaction.transaction_date.day == 29

    def test_parses_fund_transfer_credit(self):
        """The "successfully added ... from FT-" wording (observed May 2026).
        There is no reference. The whole narration after ``FT-`` is the
        counterparty, as the SMS twin reads it, and the channel is
        ``imps``. The amount is written with a double currency marker,
        ``Rs.INR 45,000.00``."""
        html = """
        <html><body>
        Dear Customer, Greetings from HDFC Bank!
        Rs.INR 45,000.00 has been successfully added to your account ending
        XX0000 from FT- CUSTOMER NAME-XXXXXXXXXX0000 - SAMPLE REMITTER LIMITED
        on 16-MAY-2026. The available balance in your account is Rs. INR 58,000.00
        The balance in the account does not include uncleared cheque amount, if any.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_account_credit_alert"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("45000.00")
        assert result.transaction.account_mask == "XX0000"
        assert (
            result.transaction.counterparty
            == "CUSTOMER NAME-XXXXXXXXXX0000 - SAMPLE REMITTER LIMITED"
        )
        assert result.transaction.reference_number is None
        assert result.transaction.channel == "imps"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("58000.00")
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 5
        assert result.transaction.transaction_date.day == 16

    def test_hyphenated_remitter_stays_intact(self):
        html = """
        <html><body>
        You have received a credit in your HDFC Bank account.
        Amount received: INR 100.00
        Account: XX0000
        Date: 29-JUN-2026
        Reference Details: NEFT Cr-SAMPLE0INBX01-State-Bank Remitter-Customer Name-SAMPLEH00000000000
        Available Balance: INR 200.00
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.transaction.counterparty == "State-Bank Remitter"
        assert result.transaction.reference_number == "SAMPLEH00000000000"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("200.00")


class TestHdfcAccountNeftDebitParser:
    """HDFC savings account NEFT debit email.

    "Rs. X has been deducted from your HDFC Bank account ending in XX0000
    for a transfer to payee <name> via NEFT using HDFC Bank Online
    Banking". The payee gives the counterparty. The email has no reference
    number, no balance, and no date.
    """

    SAMPLE_HTML = """
    <html><body>
    HDFC BANK Dear Customer,
    Thank you for banking with HDFC Bank.
    Rs. 12345.67 has been deducted from your HDFC Bank account ending in
    XX0000 for a transfer to payee Sample Payee via NEFT using HDFC Bank
    Online Banking.
    Not you? Call 00000000000
    Warm Regards, HDFC Bank
    </body></html>
    """

    def test_parses_neft_debit(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "hdfc_account_neft_debit_alert"
        assert result.bank == "hdfc"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("12345.67")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XX0000"
        assert result.transaction.counterparty == "Sample Payee"
        assert result.transaction.channel == "neft"

    def test_no_reference_balance_or_date(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.reference_number is None
        assert result.transaction.balance is None
        assert result.transaction.transaction_date is None
        assert result.transaction.transaction_time is None

    def test_does_not_shadow_ppf_transfer_debit(self):
        result = parse_email("hdfc", TestHdfcAccountTransferDebitParser.SAMPLE_HTML)
        assert result.email_type == "hdfc_account_transfer_debit_alert"

    def test_does_not_shadow_upi_debit(self):
        html = """
        <html><body>
        Rs.5000.00 has been debited from account 1234 to VPA merchant@upi
        Sample Merchant on 15-01-26. Your UPI transaction reference number
        is 123456789012.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.email_type == "hdfc_upi_alert"

    def test_payee_containing_the_delimiter_is_not_truncated(self):
        html = """
        <html><body>
        HDFC BANK Dear Customer,
        Rs. 12345.67 has been deducted from your HDFC Bank account ending in
        XX0000 for a transfer to payee ACME via NEFT SERVICES via NEFT using
        HDFC Bank Online Banking.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.transaction.counterparty == "ACME via NEFT SERVICES"

    def test_truncated_body_raises(self):
        html = """
        <html><body>
        HDFC BANK Dear Customer,
        Rs. 12345.67 has been deducted from your HDFC Bank account ending in
        </body></html>
        """
        with pytest.raises(ParseError):
            parse_email("hdfc", html)


class TestHdfcAccountOnlineTransferDebitParser:
    """HDFC savings account net-banking payee transfer debit email.

    "Rs. X has been deducted from your Account No. ending in XX0000 for a
    Transfer to payee <name> via HDFC Bank Online Banking". The bank names
    no rail, so the channel is "online". The payee gives the counterparty.
    The email has no reference number, no balance, and no date.
    """

    SAMPLE_HTML = """
    <html><body>
    HDFC BANK Dear Customer,
    Thank you for banking with HDFC Bank.
    Rs. 12345.67 has been deducted from your Account No. ending in XX0000
    for a Transfer to payee Sample Payee via HDFC Bank Online Banking.
    Not you? Call 00000000000
    Warm Regards, HDFC Bank
    </body></html>
    """

    def test_parses_online_transfer_debit(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "hdfc_account_online_transfer_debit_alert"
        assert result.bank == "hdfc"
        assert result.event_time_source == "message_arrival"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("12345.67")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XX0000"
        assert result.transaction.counterparty == "Sample Payee"
        assert result.transaction.channel == "online"

    def test_no_reference_balance_or_date(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.reference_number is None
        assert result.transaction.balance is None
        assert result.transaction.transaction_date is None
        assert result.transaction.transaction_time is None

    def test_does_not_shadow_neft_debit(self):
        result = parse_email("hdfc", TestHdfcAccountNeftDebitParser.SAMPLE_HTML)
        assert result.email_type == "hdfc_account_neft_debit_alert"

    def test_does_not_shadow_ppf_transfer_debit(self):
        result = parse_email("hdfc", TestHdfcAccountTransferDebitParser.SAMPLE_HTML)
        assert result.email_type == "hdfc_account_transfer_debit_alert"

    def test_truncated_body_raises(self):
        html = """
        <html><body>
        HDFC BANK Dear Customer,
        Rs. 12345.67 has been deducted from your Account No. ending in
        </body></html>
        """
        with pytest.raises(ParseError):
            parse_email("hdfc", html)


class TestHdfcCardDebitAlertParser:
    """HDFC credit/debit card transaction alerts.

    Two wordings coexist in production. The classic format reads
    ``Rs.X is debited from your HDFC Bank Credit Card ending 1234 towards
    MERCHANT on DD Mon, YYYY at HH:MM:SS.``. The newer "We noticed a
    transaction on your Credit Card" email (observed July 2026) reads
    ``Thank you for using your HDFC Bank Credit Card ending in 1234 .You
    made a transaction of Rs. X at MERCHANT on DD-MM-YYYY HH:MM:SS .
    Authorization code: NNNNNN``. Both must parse.
    """

    def test_parses_classic_cc_debit(self):
        html = """
        <html><body>
        Rs.1500.00 is debited from your HDFC Bank Credit Card ending 4242
        towards SAMPLE MERCHANT on 15 Jan, 2026 at 10:30:00.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_card_debit_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.card_mask == "4242"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"
        assert result.transaction.channel == "card"

    def test_parses_new_you_made_a_transaction_format(self):
        """The July-2026 wording differs from the classic one in every
        anchor: 'Credit Card ending in 4242 .You made a transaction of
        Rs. X at MERCHANT on DD-MM-YYYY HH:MM:SS .' with a stray space
        before each period and no space after 'ending in 4242 .'. It
        also carries an authorization code instead of a reference."""
        html = """
        <html><body>
        Dear Customer, Greetings from HDFC Bank. Thank you for using your
        HDFC Bank Credit Card ending in 4242 .You made a transaction of
        Rs. 422.00 at RAZ*SampleMart on 06-07-2026 17:18:47 .
        Authorization code: 123456
        Important Note: If you did not do this transaction, please act immediately.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_card_debit_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("422.00")
        assert result.transaction.card_mask == "4242"
        assert result.transaction.counterparty == "RAZ*SampleMart"
        assert result.transaction.reference_number == "123456"
        assert result.transaction.channel == "card"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 7
        assert result.transaction.transaction_date.day == 6
        assert result.transaction.transaction_time is not None
        assert result.transaction.transaction_time.hour == 17
        assert result.transaction.transaction_time.minute == 18
        assert result.transaction.transaction_time.second == 47


class TestHdfcReversalAlertParser:
    """HDFC card transaction reversal/refund alerts.

    The classic wording starts the sentence with a capitalised
    ``Transaction reversal of Rs.X``; the newer refund email (observed
    July 2026) reads ``A transaction reversal of Rs. X has been
    initiated ...`` mid-sentence, so the match must be case-tolerant.
    """

    def test_parses_classic_reversal(self):
        html = """
        <html><body>
        Transaction reversal of Rs.1500.00 has been initiated to your
        HDFC Bank Credit Card ending 4242.
        From Merchant: SAMPLE MERCHANT
        Date Time: 15 Jan, 2026 at 10:30:00
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_reversal_alert"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.card_mask == "4242"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"

    def test_parses_lowercase_a_transaction_reversal_variant(self):
        """Newer refund email embeds the phrase mid-sentence with a
        lowercase 't' and a space after 'Rs.': 'A transaction reversal
        of Rs. 2.00 has been initiated to your HDFC Bank Credit Card
        ending 4242 From Merchant: ...'."""
        html = """
        <html><body>
        Dear Customer, Greetings from HDFC Bank!
        A transaction reversal of Rs. 2.00 has been initiated to your
        HDFC Bank Credit Card ending 4242
        From Merchant: SAMPLEPAY
        Date Time: 06 Jul, 2026 at 17:23:32
        Please allow up to 48 hours for the reversal to reflect in your card statement.
        </body></html>
        """
        result = parse_email("hdfc", html)
        assert result.transaction is not None
        assert result.email_type == "hdfc_reversal_alert"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("2.00")
        assert result.transaction.card_mask == "4242"
        assert result.transaction.counterparty == "SAMPLEPAY"
        assert result.transaction.channel == "card"
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 7
        assert result.transaction.transaction_date.day == 6
        assert result.transaction.transaction_time is not None
        assert result.transaction.transaction_time.hour == 17
        assert result.transaction.transaction_time.minute == 23
        assert result.transaction.transaction_time.second == 32


class TestYesbankCcDebitAlertParser:
    """Test YES BANK Credit Card debit alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Cardmember,</p>
    <p>INR 1,234.56 has been spent on your YES BANK Credit Card ending with 1234
    at SAMPLE MERCHANT on 15-01-2026 at 08:30:15 pm. Avl Bal INR 50,000.00.
    In case of suspicious transaction, to block your card, SMS BLKCC 1234 to 9876543210.</p>
    </body></html>
    """

    def test_parses_yesbank_cc_debit(self):
        result = parse_email("yesbank", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "yesbank_cc_debit_alert"
        assert result.bank == "yesbank"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("1234.56")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "1234"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"
        assert result.transaction.channel == "card"

    def test_parses_date_and_time(self):
        result = parse_email("yesbank", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 1
        assert result.transaction.transaction_date.day == 15
        assert result.transaction.transaction_time is not None
        # 08:30:15 pm = 20:30:15
        assert result.transaction.transaction_time.hour == 20
        assert result.transaction.transaction_time.minute == 30
        assert result.transaction.transaction_time.second == 15

    def test_parses_balance(self):
        result = parse_email("yesbank", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("50000.00")

    def test_parses_without_balance(self):
        html = """
        <html><body>
        <p>INR 500.00 has been spent on your YES BANK Credit Card ending with 1234
        at SOME MERCHANT on 01-01-2026 at 10:15:30 am.</p>
        </body></html>
        """
        result = parse_email("yesbank", html)
        assert result.transaction is not None
        assert result.email_type == "yesbank_cc_debit_alert"
        assert result.transaction.amount.amount == Decimal("500.00")
        assert result.transaction.card_mask == "1234"
        assert result.transaction.counterparty == "SOME MERCHANT"
        assert result.transaction.balance is None

    def test_parses_am_time(self):
        html = """
        <html><body>
        <p>INR 100.00 has been spent on your YES BANK Credit Card ending with 5678
        at COFFEE SHOP on 05-03-2026 at 08:30:00 am.</p>
        </body></html>
        """
        result = parse_email("yesbank", html)
        assert result.transaction is not None
        assert result.transaction.transaction_time is not None
        assert result.transaction.transaction_time.hour == 8

    def test_rejects_non_yesbank_email(self):
        html = "<html><body>Some random email</body></html>"
        with pytest.raises(ParseError):
            parse_email("yesbank", html)

    def test_parses_small_decimal_amount(self):
        """Amounts like '.05' (no leading digit) should parse correctly."""
        html = """
        <html><body>
        <p>INR .05 has been spent on your YES BANK Credit Card ending with 4321
        at SAMPLE MERCHANT on 19-04-2026 at 06:16:16 pm. Avl Bal INR 332,890.87.</p>
        </body></html>
        """
        result = parse_email("yesbank", html)
        assert result.transaction is not None
        assert result.email_type == "yesbank_cc_debit_alert"
        assert result.transaction.amount.amount == Decimal("0.05")
        assert result.transaction.card_mask == "4321"
        assert result.transaction.counterparty == "SAMPLE MERCHANT"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("332890.87")


class TestYesbankAccountCreditAlertParser:
    """Test YES BANK account credit alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,</p>
    <p>An amount of INR 4,321.00 has been credited to your A/C. No. XX9999
    on 15-JAN-2026 09:15:45 on account of CHQ DEP TESTBANK 14-JAN-26
    TEST BRANCH JANE DOE.</p>
    <p>Available Balance on 15-JAN-26 is INR 8,765.43 and Total available
    balance (including linked deposits and Limit) is INR 8,765.43.</p>
    <p>This service is a part of our constant endeavor to deliver Superior
    Customer Service Experience to our valued customers. This is a system
    generated message. Please do not reply to this e-mail.</p>
    </body></html>
    """

    def test_parses_cheque_deposit_credit(self):
        result = parse_email("yesbank", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "yesbank_account_credit_alert"
        assert result.bank == "yesbank"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("4321.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XX9999"
        assert (
            result.transaction.counterparty
            == "CHQ DEP TESTBANK 14-JAN-26 TEST BRANCH JANE DOE"
        )
        assert result.transaction.channel == "cheque"
        assert result.transaction.reference_number is None
        assert result.transaction.transaction_date == date(2026, 1, 15)
        assert result.transaction.transaction_time == time(9, 15, 45)
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("8765.43")

        debit = parse_email("yesbank", self.RTGS_DEBIT_HTML)
        assert debit.transaction is not None
        assert debit.email_type == "yesbank_account_debit_alert"
        assert debit.ledger_role == "primary"
        assert debit.transaction.direction == "debit"
        assert debit.transaction.amount.amount == Decimal("12345.00")
        assert debit.transaction.account_mask == "XX0000"
        assert debit.transaction.transaction_date == date(2026, 8, 21)
        assert debit.transaction.transaction_time == time(10, 20, 30)
        assert debit.transaction.channel == "rtgs"
        assert debit.transaction.reference_number == "YESBR9999010100000000"
        assert debit.transaction.counterparty == "Mr JANE DOE"
        assert debit.transaction.balance is not None
        assert debit.transaction.balance.amount == Decimal("23456.78")

        completed = parse_email("yesbank", self.RTGS_COMPLETED_HTML)
        assert completed.transaction is not None
        assert completed.email_type == "yesbank_account_rtgs_completed_alert"
        assert completed.ledger_role == "completion"
        assert completed.transaction.direction == "debit"
        assert completed.transaction.account_mask is None
        assert completed.transaction.counterparty is None
        assert (
            completed.transaction.amount,
            completed.transaction.transaction_date,
            completed.transaction.channel,
            completed.transaction.reference_number,
        ) == (
            debit.transaction.amount,
            debit.transaction.transaction_date,
            debit.transaction.channel,
            debit.transaction.reference_number,
        )

    def test_non_cheque_credit_has_no_channel(self):
        html = """
        <html><body>
        <p>An amount of INR 1,000.00 has been credited to your A/C. No. XX9999
        on 15-JAN-2026 09:15:45 on account of SAMPLE CREDIT REF.</p>
        </body></html>
        """
        result = parse_email("yesbank", html)
        assert result.transaction is not None
        assert result.email_type == "yesbank_account_credit_alert"
        assert result.transaction.counterparty == "SAMPLE CREDIT REF"
        assert result.transaction.channel is None
        assert result.transaction.balance is None

        missing_ref_html = """
        <html><body>
        <p>RTGS Transaction with reference number for INR 12,345.00 has been
        credited to the beneficiary account number XXXXXXX9999 on 21-08-2026
        at 10:20:30.</p>
        </body></html>
        """
        with pytest.raises(ParseError):
            parse_email("yesbank", missing_ref_html)

    @pytest.mark.parametrize(
        ("narration", "channel", "reference", "name"),
        [
            (
                "NEFT:SAMP0000000000/From:Mr. JANE DOE.",
                "neft",
                "SAMP0000000000",
                "Mr. JANE DOE",
            ),
            ("IMPS:600000000000/Mr JANE DOE.", "imps", "600000000000", "Mr JANE DOE"),
        ],
    )
    def test_transfer_credit_splits_narration(
        self, narration, channel, reference, name
    ):
        html = f"""
        <html><body>
        <p>An amount of INR 12,345.00 has been credited to your A/C. No. XX0000
        on 01-JAN-2026 10:20:30 on account of
        {narration}</p>
        </body></html>
        """
        result = parse_email("yesbank", html)
        assert result.transaction is not None
        assert result.email_type == "yesbank_account_credit_alert"
        assert result.transaction.counterparty == name
        assert result.transaction.channel == channel
        assert result.transaction.reference_number == reference

    RTGS_DEBIT_HTML = """
    <html><body>
    <p>An amount of INR 12,345.00 has been debited to your A/C. No. XX0000
    on 21-AUG-2026 10:20:30 on account of RTGS:YESBR9999010100000000/Mr JANE DOE
    Available Balance on 21-AUG-26 is INR 23,456.78 and Total available
    balance (including linked deposits and Limit) is INR 23,456.78.</p>
    <p>For any clarifications contact us at 18001200 (Toll Free).</p>
    </body></html>
    """

    RTGS_COMPLETED_HTML = """
    <html><body>
    <p>Dear Sir/Madam,</p>
    <p>Greetings from YES Bank.</p>
    <p>RTGS Transaction with reference number YESBR9999010100000000 for
    INR 12,345.00 has been credited to the beneficiary account number
    XXXXXXX9999 on 21-08-2026 at 10:20:30.</p>
    <p>With Regards,</p>
    <p>YES BANK Ltd</p>
    </body></html>
    """


class TestIciciCcUpiPaymentAlertParser:
    """Test ICICI CC UPI payment alert parser with synthetic HTML."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,</p>
    <p>Greetings from ICICI Bank!</p>
    <p>Payment of INR 12,345 towards ICICI Bank Credit Card XX1234
    has been received through UPI on March 15, 2026. Thank you.</p>
    <p>Sincerely,</p>
    <p>Customer Service Team,<br>ICICI Bank Limited</p>
    </body></html>
    """

    def test_parses_icici_cc_upi_payment(self):
        result = parse_email("icici", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "icici_cc_upi_payment_alert"
        assert result.bank == "icici"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("12345")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "XX1234"
        assert result.transaction.channel == "upi"
        assert result.transaction.counterparty == "Payment received"

    def test_parses_date(self):
        result = parse_email("icici", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 15

    def test_parses_imps_variant(self):
        html = """
        <html><body>
        <p>Payment of INR 15000 towards ICICI Bank Credit Card XX1234
        has been received through IMPS on March 15, 2026. Thank you.</p>
        </body></html>
        """
        result = parse_email("icici", html)
        assert result.transaction is not None
        assert result.email_type == "icici_cc_upi_payment_alert"
        assert result.transaction.amount.amount == Decimal("15000")
        assert result.transaction.channel == "imps"
        assert result.transaction.card_mask == "XX1234"

    def test_parses_with_decimal_amount(self):
        html = """
        <html><body>
        <p>Payment of INR 12,345.67 towards ICICI Bank Credit Card XX5678
        has been received through UPI on January 05, 2026. Thank you.</p>
        </body></html>
        """
        result = parse_email("icici", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("12345.67")

    def test_rejects_non_icici_payment_email(self):
        html = "<html><body>Some random email</body></html>"
        with pytest.raises(ParseError):
            parse_email("icici", html)


class TestKotakCardRefundParser:
    """Test KotakCardRefundParser for debit card refund/credit email."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br><br>
    Thank you for using Kotak Debit Card.<br><br>
    The amount of Rs. 24.00 has been credited to your Kotak Bank Account XXXXXX3782
    against your recent Debit Card transaction with RRN 610548800719.<br><br>
    We request you to check your account statement for the details.<br><br>
    Assuring you of our best services at all times.<br><br>
    Warm regards,<br>Kotak Mahindra Bank<br><br>
    This message was sent by the System :16/04/26 14:20</p>
    </body></html>
    """

    def test_parses_card_refund(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_card_refund"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("24.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.account_mask == "XXXXXX3782"
        assert result.transaction.reference_number == "610548800719"
        assert result.transaction.channel == "card"

    def test_parses_date_and_time(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 4
        assert result.transaction.transaction_date.day == 16
        assert result.transaction.transaction_time is not None

    def test_parses_without_footer_date(self):
        html = """
        <html><body>
        <p>The amount of Rs. 500.00 has been credited to your Kotak Bank Account XX9988
        against your recent Debit Card transaction with RRN 123456789012.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_card_refund"
        assert result.transaction.amount.amount == Decimal("500.00")
        assert result.transaction.account_mask == "XX9988"
        assert result.transaction.reference_number == "123456789012"
        assert result.transaction.transaction_date is None
        assert result.transaction.transaction_time is None

    def test_parses_inr_variant(self):
        html = """
        <html><body>
        <p>The amount of INR 1500.00 has been credited to your Kotak Bank Account XX1234
        against your recent Debit Card transaction with RRN 987654321098.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("1500.00")

    def test_parses_large_amount_with_commas(self):
        html = """
        <html><body>
        <p>The amount of Rs.1,00,000.00 has been credited to your Kotak Bank Account XX5678
        against your recent Debit Card transaction with RRN 111122223333.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("100000.00")

    def test_captures_numeric_rrn_not_boilerplate(self):
        # The email defines what an RRN is before stating the real one; the
        # numeric-only pattern must skip the "RRN means ..." prose and capture
        # the actual reference.
        html = """
        <html><body>
        <p>RRN means Retrieval Reference Number, a unique identifier.</p>
        <p>The amount of Rs. 24.00 has been credited to your Kotak Bank Account XX1234
        against your recent Debit Card transaction with RRN 345678901234.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.reference_number == "345678901234"

    def test_boilerplate_only_yields_no_garbage_ref(self):
        # No labeled numeric RRN present — the reference must stay None rather
        # than capturing a boilerplate word like "means".
        html = """
        <html><body>
        <p>RRN means Retrieval Reference Number.</p>
        <p>The amount of Rs. 24.00 has been credited to your Kotak Bank Account XX1234
        against your recent Debit Card transaction.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.reference_number is None


class TestKotakCreditCardPaymentParser:
    """Test KotakCreditCardPaymentParser for CC payment confirmation email."""

    SAMPLE_HTML = """
    <html><body>
    <p>Dear Customer,<br><br>
    Thank you for your payment of Rs.2537.75 for your Kotak Credit Card ending with xx7291
    on 14-Mar-2025. Available credit limit is Rs.85000<br><br>
    Assuring you the best of our services at all times.<br><br>
    Warm Regards,<br>Kotak Mahindra Bank Ltd.</p>
    </body></html>
    """

    def test_parses_cc_payment(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_payment"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("2537.75")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "xx7291"
        assert result.transaction.counterparty == "Payment received"
        assert result.transaction.channel == "card"

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2025
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 14

    def test_parses_credit_limit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("85000")

    def test_parses_without_credit_limit(self):
        html = """
        <html><body>
        <p>Thank you for your payment of Rs.1500.00 for your Kotak Credit Card
        ending with XX9988 on 15-Jan-2026.</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_payment"
        assert result.transaction.amount.amount == Decimal("1500.00")
        assert result.transaction.card_mask == "XX9988"
        assert result.transaction.balance is None

    def test_parses_inr_variant(self):
        html = """
        <html><body>
        <p>Thank you for your payment of INR 2500.00 for your Kotak Credit Card
        ending with xx1234 on 03-Mar-2026. Available credit limit is INR 50000.00</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_payment"
        assert result.transaction.amount.amount == Decimal("2500.00")
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("50000.00")

    def test_parses_rupee_symbol_variant(self):
        html = """
        <html><body>
        <p>Thank you for your payment of ₹ 750.50 for your Kotak Credit Card
        ending with xx5678 on 10-Feb-2026. Available credit limit is ₹ 25000</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.email_type == "kotak_cc_payment"
        assert result.transaction.amount.amount == Decimal("750.50")
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("25000")

    def test_parses_large_amount_with_commas(self):
        html = """
        <html><body>
        <p>Thank you for your payment of Rs.1,00,000.00 for your Kotak Credit Card
        ending with xx4242 on 28-Feb-2026. Available credit limit is Rs.2,50,000</p>
        </body></html>
        """
        result = parse_email("kotak", html)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("100000.00")
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("250000")


class TestJupiterUpiDebitAlertParser:
    """Test JupiterUpiDebitAlertParser against synthetic HTML mirroring the real
    'Your UPI payment was successful' email layout."""

    SAMPLE_HTML = """
    <html><body>
    <table>
      <tr><td></td>
          <td><h1>Hey, Sample</h1><p>Your UPI payment</p><p>was successful</p></td>
      </tr>
      <tr>
        <td><p>You paid</p></td>
        <td><p>&#8377;8063</p></td>
      </tr>
      <tr>
        <td><p>Paid to</p></td>
        <td>
          <p>Sample Merchant</p>
          <p>SAMPLE@ybl</p>
        </td>
      </tr>
      <tr>
        <td><p>Date</p></td>
        <td><p>Mar 18, 2026</p></td>
      </tr>
      <tr>
        <td><p>From</p></td>
        <td><p>Sample</p><p>user@example.test</p></td>
      </tr>
      <tr>
        <td><p>Transaction ID</p></td>
        <td><p>1321773823923284962</p></td>
      </tr>
      <tr>
        <td><p>Bank reference Number</p></td>
        <td><p>668354820776</p></td>
      </tr>
    </table>
    </body></html>
    """

    def test_email_type_and_bank(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.email_type == "jupiter_upi_debit_alert"
        assert result.bank == "jupiter"
        assert result.transaction is not None

    def test_direction_and_channel(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.direction == "debit"
        assert result.transaction.channel == "upi"

    def test_amount(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("8063")
        assert result.transaction.amount.currency == "INR"

    def test_counterparty_prefers_vpa_over_name(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is not None
        # Mirrors IndusInd convention: full VPA wins over merchant display name.
        assert result.transaction.counterparty == "SAMPLE@ybl"

    def test_transaction_date(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date is not None
        assert result.transaction.transaction_date.year == 2026
        assert result.transaction.transaction_date.month == 3
        assert result.transaction.transaction_date.day == 18

    def test_reference_number_uses_bank_reference(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is not None
        # Jupiter's 'Bank reference Number' is the UPI RRN -- that is what
        # downstream consumers want as reference_number.
        assert result.transaction.reference_number == "668354820776"

    def test_rejects_unrelated_jupiter_email(self):
        html = "<html><body><p>Welcome to Jupiter, your account is ready.</p></body></html>"
        with pytest.raises(ParseError):
            parse_email("jupiter", html)

    def test_rejects_non_jupiter_upi_email(self):
        html = "<html><body><p>Some random transactional email</p></body></html>"
        with pytest.raises(ParseError):
            parse_email("jupiter", html)


class TestJupiterStatementEmailParser:
    """Test JupiterStatementEmailParser against synthetic HTML mirroring the
    real Edge CSB Bank RuPay Credit Card Statement email layout."""

    SAMPLE_HTML = """
    <html><body>
      <table>
        <tr><td>Your Edge CSB Bank RuPay Credit Card Statement</td></tr>
        <tr><td>Hey <b>Sample</b>,</td></tr>
        <tr><td>Your Edge CSB Bank RuPay Credit Card Statement for
                17 Mar 2026 - 16 Apr 2026 is ready.</td></tr>
        <tr><td>How do I access my statement?</td></tr>
        <tr><td>Your statement is password protected.<br />
                To open, enter the first four letters of your name in UPPER CASE
                followed by your Date of Birth (DDMM).<br /><br />
                For example:-<br />Name: Radhika<br />
                Date of Birth: 11.02.1985 (DD.MM.YYYY)<br />
                Password: RADH1102<br /><br />
                Take a look at the attached PDF for a detailed breakdown.
                Please ignore if already paid.</td></tr>
      </table>
      <div>Jupiter itself is not a bank.</div>
    </body></html>
    """

    def test_email_type_and_bank(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.email_type == "jupiter_statement"
        assert result.bank == "jupiter"

    def test_no_transaction(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert result.transaction is None

    def test_password_hint(self):
        result = parse_email("jupiter", self.SAMPLE_HTML)
        assert (
            result.password_hint
            == "First 4 characters of name (uppercase) + DDMM of birth"
        )

    def test_rejects_welcome_email(self):
        html = (
            "<html><body><p>Welcome to Jupiter! Your account is ready. "
            "Explore rewards, pots, and more on the app.</p></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("jupiter", html)

    def test_rejects_alert_with_statement_footer(self):
        """A transaction alert whose footer mentions 'statement' but lacks
        the password-protected marker must not be matched."""
        html = (
            "<html><body><p>Your UPI payment of Rs 10 was successful. "
            "Review your monthly statement in the Jupiter app.</p></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("jupiter", html)


class TestOnecardDeclinedAlertParser:
    """Declined OneCard payment alerts parse as declined, never as debits."""

    DECLINED_HTML = """
    <html><body>
      <p>Your BOBCARD One Credit Card ending in 9999 payment was unsuccessful.</p>
      <p>Amount: SGD 12.50</p>
      <p>Merchant: SAMPLE MERCHANT PTE LTD</p>
      <p>Date: 15/01/2099</p>
      <p>Time: 08:30:00</p>
      <p>Reason for failure: Insufficient limit</p>
    </body></html>
    """

    SUCCESSFUL_HTML = """
    <html><body>
      <p>Your BOBCARD One Credit Card ending in 9999 was used to make a payment.</p>
      <p>Amount: Rs. 1,234.00</p>
      <p>Merchant: SAMPLE MERCHANT</p>
      <p>Date: 15/01/2099</p>
      <p>Time: 08:30:00</p>
      <p>In case of a failed transaction, the amount is refunded in 7 days.</p>
    </body></html>
    """

    def test_parses_declined_alert(self):
        result = parse_email("onecard", self.DECLINED_HTML)
        assert result.email_type == "onecard_declined_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "declined"
        assert result.transaction.amount == Money(
            amount=Decimal("12.50"), currency="SGD"
        )
        assert result.transaction.counterparty == "SAMPLE MERCHANT PTE LTD"
        assert result.transaction.card_mask == "9999"
        assert result.transaction.transaction_date == date(2099, 1, 15)
        assert result.transaction.transaction_time == time(8, 30, 0)
        assert result.transaction.channel == "card"

    def test_successful_payment_still_parses_as_debit(self):
        result = parse_email("onecard", self.SUCCESSFUL_HTML)
        assert result.email_type == "onecard_debit_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"


class TestOnecardCcStatementParser:
    """Test OnecardCcStatementParser with synthetic HTML matching the body layout.

    Layout in the real email: three parallel cells labeled 'Total amount due',
    'Minimum amount due', 'Payment due date', each followed by an ``<p
    class="amount">`` value. After BeautifulSoup get_text + normalize_whitespace,
    these render as adjacent label-value pairs on the normalized text.
    """

    SAMPLE_HTML = """
    <html><body>
      <p>Your BOBCARD One Credit Card statement for January 2099</p>
      <table>
        <tr>
          <td>
            <p><b>Total amount due</b></p>
            <p class="amount">&#8377; 1,234.56</p>
          </td>
          <td>
            <p><b>Minimum amount due</b></p>
            <p class="amount">&#8377; 100.00</p>
          </td>
          <td>
            <p><b>Payment <br/> due date</b></p>
            <p class="amount">15 Jun, 2099</p>
          </td>
        </tr>
      </table>
    </body></html>
    """

    def test_parses_onecard_statement(self):
        result = parse_email("onecard", self.SAMPLE_HTML)
        assert result.email_type == "onecard_cc_statement"
        assert result.bank == "onecard"
        assert result.transaction is None
        assert result.statement is not None
        assert result.statement.total_amount_due is not None
        assert result.statement.total_amount_due.amount == Decimal("1234.56")
        assert result.statement.total_amount_due.currency == "INR"
        assert result.statement.minimum_amount_due is not None
        assert result.statement.minimum_amount_due.amount == Decimal("100.00")
        assert result.statement.due_date is not None
        assert result.statement.due_date.year == 2099
        assert result.statement.due_date.month == 6
        assert result.statement.due_date.day == 15

    def test_missing_total_raises(self):
        html = """
        <html><body>
          <p>Your BOBCARD One Credit Card statement for January 2099</p>
          <table>
            <tr>
              <td>
                <p>Minimum amount due</p>
                <p class="amount">&#8377; 100.00</p>
              </td>
              <td>
                <p>Payment due date</p>
                <p class="amount">15 Jun, 2099</p>
              </td>
            </tr>
          </table>
        </body></html>
        """
        with pytest.raises(ParseError):
            parse_email("onecard", html)

    def test_rejects_unrelated_html(self):
        html = (
            "<html><body>"
            "<p>Amount: INR 500.00 Merchant: SAMPLE MERCHANT "
            "Date: 15/01/2099 Time: 10:30:00</p>"
            "</body></html>"
        )
        # This matches the debit alert format, not the statement — should parse
        # as a transaction, not a statement.
        result = parse_email("onecard", html)
        assert result.email_type != "onecard_cc_statement"

    @pytest.mark.parametrize(("total", "parses"), [("0.00", True), ("148.00", False)])
    def test_dash_due_date_parses_only_when_nothing_is_due(self, total, parses):
        html = (
            "<html><body>"
            "<p>Your BOBCARD One Credit Card statement for October 2099</p>"
            f'<p>Total amount due</p><p class="amount">&#8377; {total}</p>'
            '<p>Minimum amount due</p><p class="amount">&#8377; 0.00</p>'
            '<p>Payment due date</p><p class="amount">--</p>'
            "</body></html>"
        )
        if not parses:
            with pytest.raises(ParseError):
                parse_email("onecard", html)
            return
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"
        assert result.statement is not None
        assert result.statement.total_amount_due is not None
        assert result.statement.total_amount_due.amount == Decimal("0.00")
        assert result.statement.due_date is None

    def test_rejects_totally_unrelated(self):
        html = "<html><body><p>Promotional offer from OneCard.</p></body></html>"
        with pytest.raises(ParseError):
            parse_email("onecard", html)

    def test_parses_with_colon_labels(self):
        """Label punctuation variant: `Total amount due:` with a colon."""
        html = """
        <html><body>
          <p>Your BOBCARD One Credit Card statement for January 2099</p>
          <table>
            <tr>
              <td>
                <p>Total amount due:</p>
                <p class="amount">&#8377; 2,500.00</p>
              </td>
              <td>
                <p>Minimum amount due :</p>
                <p class="amount">&#8377; 250.00</p>
              </td>
              <td>
                <p>Payment due date:</p>
                <p class="amount">20 Jul, 2099</p>
              </td>
            </tr>
          </table>
        </body></html>
        """
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"
        assert result.statement is not None
        assert result.statement.total_amount_due is not None
        assert result.statement.total_amount_due.amount == Decimal("2500.00")
        assert result.statement.minimum_amount_due is not None
        assert result.statement.minimum_amount_due.amount == Decimal("250.00")
        assert result.statement.due_date is not None
        assert result.statement.due_date.day == 20

    def test_parses_e_statement_variant(self):
        """Marker tolerates 'e-statement' / 'estatement' wording."""
        html = """
        <html><body>
          <p>Your BOBCARD One Credit Card e-statement for March 2099</p>
          <p>Total amount due</p>
          <p class="amount">&#8377; 999.99</p>
          <p>Minimum amount due</p>
          <p class="amount">&#8377; 100.00</p>
          <p>Payment due date</p>
          <p class="amount">10 Apr, 2099</p>
        </body></html>
        """
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"
        assert result.statement is not None
        assert result.statement.total_amount_due is not None
        assert result.statement.total_amount_due.amount == Decimal("999.99")

    @pytest.mark.parametrize("marker", ["e-statement", "estatement", "E-Statement"])
    def test_parses_e_statement_wording_variants(self, marker):
        """The 'e-statement' / 'estatement' tolerance covers case + hyphen variants."""
        html = (
            f"<html><body>"
            f"<p>Your BOBCARD One Credit Card {marker} for March 2099</p>"
            f'<p>Total amount due</p><p class="amount">&#8377; 500.00</p>'
            f'<p>Payment due date</p><p class="amount">10 Apr, 2099</p>'
            f"</body></html>"
        )
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"

    def test_parses_multi_token_month_marker(self):
        """Marker allows 1–3 tokens before the year (e.g. 'Early January')."""
        html = """
        <html><body>
          <p>Your BOBCARD One Credit Card statement for Early January 2099</p>
          <p>Total amount due</p>
          <p class="amount">&#8377; 500.00</p>
          <p>Payment due date</p>
          <p class="amount">10 Feb, 2099</p>
        </body></html>
        """
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"

    def test_parses_without_minimum_amount(self):
        """Minimum amount is optional — should still succeed if it's absent."""
        html = """
        <html><body>
          <p>Your BOBCARD One Credit Card statement for April 2099</p>
          <p>Total amount due</p>
          <p class="amount">&#8377; 5,000.00</p>
          <p>Payment due date</p>
          <p class="amount">25 May, 2099</p>
        </body></html>
        """
        result = parse_email("onecard", html)
        assert result.email_type == "onecard_cc_statement"
        assert result.statement is not None
        assert result.statement.total_amount_due is not None
        assert result.statement.minimum_amount_due is None
        assert result.statement.due_date is not None


class TestKotakDigitalTransactionParser:
    """Kotak "Transaction Successful" digital transaction, matching the real
    Kotak Mahindra Bank email layout: a labeled three-column grid
    (Transaction ID | Amount in ₹ | Status) whose value cells live in the
    following table row. The outer template wraps the whole body in nested
    tables; the value row uses rowspan so Status sits in a separate <tr>.

    Direction is credit: every observed instance of this template
    (Feb/May/Jun/Jul 2026) accompanied money moving INTO the Kotak account
    via the 811 add-money / self-transfer flow, while Kotak's outgoing
    debits arrive under dedicated templates ("Card transaction -
    successful", "Credit Card bill paid successfully!").
    """

    SAMPLE_HTML = """
    <html><body>
    <table width="100%"><tbody><tr><td>
      <p>If you are unable to view the below e-mailer, please<a href="#">click here</a>.</p>
      <p>Hello SAMPLE CUSTOMER,</p>
      <p>Your transaction of &#8377; 7777.00 has been processed successfully.</p>
      <p>Please find the transaction details as mentioned below:</p>
      <table width="600"><tbody>
        <tr>
          <th>Transaction ID</th>
          <th>Amount in &#8377;</th>
          <th>Status</th>
        </tr>
        <tr>
          <td rowspan="2">999000111222</td>
          <td rowspan="2">7777.00</td>
        </tr>
        <tr>
          <td>SUCCESS</td>
        </tr>
      </tbody></table>
      <p>Warm regards,<br>Kotak Mahindra Bank</p>
    </td></tr></tbody></table>
    </body></html>
    """

    def test_routes_to_digital_parser(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_digital_transaction"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("7777.00")

    def test_extracts_real_transaction_id_not_boilerplate(self):
        # Regression: the table scrape used to grab the first <tr> whose
        # cell contained "transaction id" — in the real nested template that
        # is the outer wrapper row, so reference_number became the
        # "If you are unable to view ... click here" boilerplate. Every
        # digital debit then shared that identical ref and collided on the
        # (bank, reference_number, direction) merge key, swallowing distinct
        # transactions into one row.
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.reference_number == "999000111222"

    def test_never_emits_boilerplate_as_reference(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        ref = result.transaction.reference_number or ""
        assert "unable to view" not in ref.lower()
        assert "click here" not in ref.lower()


class TestSliceCcTransactionAlertParser:
    """Slice credit card purchase alerts, including international (forex) spends.

    All values are fabricated. The real alert that motivated this parser is a
    foreign-currency spend; it is not reproduced here because this repo is
    public.
    """

    FOREX_HTML = """
    <html><body>
    <p>Hi SAMPLE,<br>
    Transaction of USD 42.50 | ₹ 3,571.00 at EXAMPLE CLOUD INC SAN FRANCISCO US
    from your slice credit card xx1234 was successful.</p>
    </body></html>
    """

    def test_parses_forex_cc_spend(self):
        result = parse_email("slice", self.FOREX_HTML)
        assert result.transaction is not None
        assert result.email_type == "slice_cc_transaction_alert"
        assert result.bank == "slice"
        assert result.transaction.direction == "debit"
        # The amount is the settled INR figure, not the USD original.
        assert result.transaction.amount.amount == Decimal("3571.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.counterparty == "EXAMPLE CLOUD INC SAN FRANCISCO US"
        assert result.transaction.card_mask == "xx1234"
        assert result.transaction.channel == "card"

    def test_parses_domestic_inr_spend(self):
        """A same-shaped alert with no foreign-currency prefix parses too."""
        html = """
        <html><body>
        <p>Transaction of ₹ 999.00 at SAMPLE STORE BENGALURU IN
        from your slice credit card xx5678 was successful.</p>
        </body></html>
        """
        result = parse_email("slice", html)
        assert result.transaction is not None
        assert result.email_type == "slice_cc_transaction_alert"
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("999.00")
        assert result.transaction.counterparty == "SAMPLE STORE BENGALURU IN"
        assert result.transaction.card_mask == "xx5678"
        assert result.transaction.channel == "card"

    def test_rejects_pathologically_long_merchant(self):
        """The merchant capture is length-bounded to keep rejection linear.

        An unbounded lazy match backtracks quadratically: ``.search`` retries
        at every repeated 'Transaction of ₹X at …' position, each scanning to
        end of input for a delimiter that never appears. A merchant longer than
        the bound does not parse, which also pins the bound against regression.
        """
        html = (
            "<html><body><p>Transaction of ₹ 1.00 at "
            + "X" * 300
            + " from your slice credit card xx1234 was successful.</p></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("slice", html)

    def test_parses_upi_spend(self):
        html = """
        <html><body><table>
          <tr><td>Hi SAMPLE,</td></tr>
          <tr><td>₹250 spent on your slice credit card xx1234 via UPI.</td></tr>
          <tr><td><table>
            <tr><td>Transaction date</td><td>05-Oct-26</td></tr>
            <tr><td>To</td><td>Sample Mart</td></tr>
            <tr><td>RRN</td><td>000011112222</td></tr>
          </table></td></tr>
        </table></body></html>
        """
        result = parse_email("slice", html)
        assert result.email_type == "slice_cc_transaction_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("250")
        assert result.transaction.card_mask == "xx1234"
        assert result.transaction.account_mask is None
        assert result.transaction.counterparty == "Sample Mart"
        assert result.transaction.reference_number == "000011112222"
        assert result.transaction.transaction_date == date(2026, 10, 5)
        assert result.transaction.channel == "card"


class TestSliceTransferAlertWithoutChannel:
    HTML = """
    <html><body><table>
      <tr><td>Hi SAMPLE,</td></tr>
      <tr><td> Transaction of ₹75 from your slice bank a/c xx0000 {status} </td></tr>
      <tr><td><table>
        <tr><td>Transaction Date</td><td>06-Oct-26</td></tr>
        <tr><td>Beneficiary Name</td><td>Sample Payee</td></tr>
        <tr><td>Beneficiary Acc No.</td><td>xx9999</td></tr>
        <tr><td>Beneficiary Bank</td><td>Sample Bank</td></tr>
        <tr><td>Ref No.</td><td>000033334444</td></tr>
      </table></td></tr>
    </table></body></html>
    """

    def test_parses_successful_debit(self):
        result = parse_email("slice", self.HTML.replace("{status}", "is successful!"))
        assert result.email_type == "slice_transfer_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("75")
        assert result.transaction.account_mask == "xx0000"
        assert result.transaction.counterparty == "Sample Payee"
        assert result.transaction.reference_number == "000033334444"
        assert result.transaction.transaction_date == date(2026, 10, 6)
        assert result.transaction.channel is None

    def test_rejects_failed_debit(self):
        with pytest.raises(ParseError):
            parse_email("slice", self.HTML.replace("{status}", "has failed."))


class TestKotakUpiCreditParser:
    """Kotak811 UPI incoming credit alert.

    All values are fabricated; the real alert is a self-transfer whose sender
    is the account holder, so it is not reproduced here (public repo).
    """

    SAMPLE_HTML = """
    <html><body>
    <p>Hi 811 Customer,<br>
    You&rsquo;ve received a UPI Credit in your Kotak A/c (XX9999).<br>
    Here's the summary of your transaction:<br>
    Date: 15-Mar-26<br>
    Amount: ₹2500.50<br>
    Sender: SAMPLE PERSON NAME<br>
    UPI Reference Number (RRN): 999888777666<br>
    View balance: https://kotak811.com/mbapp/pay</p>
    </body></html>
    """

    def test_parses_upi_credit(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.email_type == "kotak_upi_credit"
        assert result.bank == "kotak"
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("2500.50")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.counterparty == "SAMPLE PERSON NAME"
        assert result.transaction.reference_number == "999888777666"
        assert result.transaction.account_mask == "XX9999"
        assert result.transaction.channel == "upi"

    def test_parses_date(self):
        result = parse_email("kotak", self.SAMPLE_HTML)
        assert result.transaction is not None
        assert result.transaction.transaction_date == date(2026, 3, 15)

    @pytest.mark.parametrize(
        "body",
        [
            # No Sender row.
            "received a UPI Credit in your Kotak A/c (XX1). Date: 15-Mar-26 "
            "Amount: ₹1.00 UPI Reference Number (RRN): 111222333",
            # Empty Sender: the following labels must not be read as the name.
            "received a UPI Credit in your Kotak A/c (XX1). Date: 15-Mar-26 "
            "Amount: ₹1.00 Sender: UPI Reference Number (RRN): 111222333",
            # No RRN — the dedup key is required.
            "received a UPI Credit in your Kotak A/c (XX1). Date: 15-Mar-26 "
            "Amount: ₹1.00 Sender: SAMPLE NAME",
            # No Date.
            "received a UPI Credit in your Kotak A/c (XX1). Amount: ₹1.00 "
            "Sender: SAMPLE NAME UPI Reference Number (RRN): 111222333",
            # Present but impossible Date.
            "received a UPI Credit in your Kotak A/c (XX1). Date: 31-Feb-26 "
            "Amount: ₹1.00 Sender: SAMPLE NAME UPI Reference Number (RRN): 111222333",
            # Sender is the last field before a long footer with no terminating
            # label; the bounded capture must refuse, not bleed the footer into
            # the counterparty (the downstream event identity).
            "received a UPI Credit in your Kotak A/c (XX1). Date: 15-Mar-26 "
            "Amount: ₹1.00 UPI Reference Number (RRN): 111222333 "
            "Sender: SAMPLE NAME " + "footer " * 30,
        ],
        ids=[
            "no-sender",
            "empty-sender",
            "no-rrn",
            "no-date",
            "bad-date",
            "footer-bleed",
        ],
    )
    def test_rejects_incomplete_or_malformed_credit(self, body):
        with pytest.raises(ParseError):
            parse_email("kotak", f"<html><body><p>{body}</p></body></html>")

    def test_prefers_summary_values_over_earlier_decoys(self):
        """Amount/Date are read from the summary that follows the marker, not an
        earlier promotional line, and 'Date:' does not match inside 'Update:'."""
        html = (
            "<html><body><p>"
            "Update: 02-Feb-26 Promotional Amount: ₹9 "
            "You&rsquo;ve received a UPI Credit in your Kotak A/c (XX9999). "
            "Date: 01-Jan-26 Amount: ₹1.00 Sender: SAMPLE PERSON NAME "
            "UPI Reference Number (RRN): 111222333"
            "</p></body></html>"
        )
        result = parse_email("kotak", html)
        assert result.transaction.amount.amount == Decimal("1.00")
        assert result.transaction.transaction_date == date(2026, 1, 1)
        assert result.transaction.counterparty == "SAMPLE PERSON NAME"


class TestIdfcNeftBeneficiaryCreditParser:
    """IDFC NEFT beneficiary-received confirmation (outward transfer)."""

    SAMPLE_TEXT = (
        "Dear Mr. CUSTOMER NAME,\n\n"
        "Greetings from IDFC FIRST Bank.\n\n"
        "Your beneficiary CUSTOMER NAME  has received ₹12,345.00 on "
        "15-01-2026 transferred via NEFT UTR IDFB0000X0000000.\n\n"
        "This is an auto generated e-mail. Please do not reply.\n"
    )

    def test_parses_beneficiary_received(self):
        result = parse_email("idfc", self.SAMPLE_TEXT)
        assert result.email_type == "idfc_account_neft_beneficiary_credit_alert"
        assert result.bank == "idfc"
        assert result.ledger_role == "completion"
        txn = result.transaction
        assert txn is not None
        # The event describes money leaving the user (an outward NEFT
        # confirmed from the beneficiary's side), not an inbound credit.
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("12345.00")
        assert txn.amount.currency == "INR"
        assert txn.transaction_date == date(2026, 1, 15)
        assert txn.counterparty == "CUSTOMER NAME"
        assert txn.reference_number == "IDFB0000X0000000"
        assert txn.channel == "neft"
        assert txn.account_mask is None

    def test_parses_rtgs_variant(self):
        body = self.SAMPLE_TEXT.replace("via NEFT UTR", "via RTGS UTR")
        result = parse_email("idfc", body)
        assert result.ledger_role == "completion"
        assert result.transaction is not None
        assert result.transaction.channel == "rtgs"
        assert result.transaction.reference_number == "IDFB0000X0000000"

    def test_parses_rs_prefix_variant(self):
        body = self.SAMPLE_TEXT.replace("₹12,345.00", "Rs. 12,345.00")
        result = parse_email("idfc", body)
        assert result.transaction is not None
        assert result.transaction.amount.amount == Decimal("12345.00")

    def test_rejects_body_without_utr(self):
        body = self.SAMPLE_TEXT.replace("transferred via NEFT UTR IDFB0000X0000000", "")
        with pytest.raises(ParseError):
            parse_email("idfc", body)

    def test_rejects_impossible_date(self):
        body = self.SAMPLE_TEXT.replace("15-01-2026", "31-02-2026")
        with pytest.raises(ParseError):
            parse_email("idfc", body)


class TestHdfcRupayUpiDebitFraudCheckVariant:
    """HDFC RuPay CC UPI debit — fraud-check template ("Paid to ... Date: ...")."""

    SAMPLE_HTML = (
        "<html><body>"
        "<p>Dear Customer , Greetings from HDFC Bank! We're sharing this alert "
        "to help you quickly check a recent UPI transaction made using your "
        "RuPay Credit Card.</p>"
        "<p>Transaction Details: Rs.123.00 has been debited from your RuPay "
        "Credit Card (ending 0000) Paid to samplemerchant@upi Date: 15-01-26</p>"
        "<p>UPI Transaction Reference Number: 000000000000</p>"
        "<p>Important Note: If you made this transaction, no action is needed.</p>"
        "</body></html>"
    )

    def test_parses_fraud_check_variant(self):
        result = parse_email("hdfc", self.SAMPLE_HTML)
        assert result.email_type == "hdfc_rupay_upi_debit"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("123.00")
        assert txn.transaction_date == date(2026, 1, 15)
        assert txn.counterparty == "samplemerchant@upi"
        assert txn.card_mask == "0000"
        assert txn.reference_number == "000000000000"
        assert txn.channel == "upi"

    def test_rejects_truncated_date(self):
        html = self.SAMPLE_HTML.replace("Date: 15-01-26", "Date: 15")
        with pytest.raises(ParseError):
            parse_email("hdfc", html)


class TestSbiDcTransactionAlertParser:
    """SBI debit card POS/ECOM purchase alert (label/value table)."""

    @staticmethod
    def _html(txn_type: str = "PURCHASE") -> str:
        rows = [
            ("Terminal Owner Name", "SAMPLE MERCHANT"),
            ("Terminal Id", "ABC00000"),
            ("Date &amp; Time", "Jan 15, 2026, 15:58"),
            ("Transaction Number", "000000000000"),
            ("Amount (INR)", "1234.00"),
            ("Last 4 Digit of Card", "X0000"),
            ("Transaction Type", txn_type),
            ("Channel", "POS / ECOM"),
            ("City", "Mumbai"),
            ("Location", "SAMPLE MERCHANT"),
        ]
        table = "".join(
            f"<tr><td>{label}</td><td>{value}</td></tr>" for label, value in rows
        )
        return (
            "<html><body>"
            "<p>Dear Valued SBI Debit Card Holder, The below transaction has "
            "been done using your SBI debit card.</p>"
            f"<table><tr><th>Description</th><th>Value</th></tr>{table}</table>"
            "<p>If not done by you, forward this email from email id registered "
            "with SBI to block your card.</p>"
            "</body></html>"
        )

    def test_parses_purchase(self):
        result = parse_email("sbi", self._html())
        assert result.email_type == "sbi_dc_transaction_alert"
        assert result.bank == "sbi"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("1234.00")
        assert txn.amount.currency == "INR"
        assert txn.transaction_date == date(2026, 1, 15)
        assert txn.transaction_time == time(15, 58)
        assert txn.counterparty == "SAMPLE MERCHANT"
        assert txn.card_mask == "X0000"
        assert txn.reference_number == "000000000000"
        assert txn.channel == "card"

    def test_rejects_unknown_transaction_type(self):
        with pytest.raises(ParseError):
            parse_email("sbi", self._html(txn_type="REFUND"))

    def test_rejects_unparseable_date_time(self):
        html = self._html().replace("Jan 15, 2026, 15:58", "not a date")
        with pytest.raises(ParseError):
            parse_email("sbi", html)

    def test_rejects_cc_spend_email(self):
        """The debit-card parser must not shadow the CC spend shape."""
        html = (
            "<html><body><p>Rs.1,500.00 spent on your SBI Credit Card ending "
            "1234 at SAMPLE MERCHANT on 15/01/26.</p></body></html>"
        )
        result = parse_email("sbi", html)
        assert result.email_type == "sbi_cc_transaction_alert"


class TestSbiAccountNeftCreditParser:
    """SBI savings account inbound NEFT credit (plain-text detail block)."""

    SAMPLE = (
        "Dear Customer, Thank you for banking with State Bank of India. "
        "Your account has been credited for NEFT received as per the details "
        "given below Credited to Your A/c:  XX9999 Amount:  INR 12,345.00 "
        "UTR No.:  SAMP1234A5678901 Date:  15/01/2026 "
        "Sent by:  Mr SAMPLE SENDER Sender Bank IFSC:  SAMP0001234 "
    )

    def test_parses_credit(self):
        result = parse_email("sbi", self.SAMPLE)
        assert result.email_type == "sbi_account_neft_credit"
        assert result.bank == "sbi"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "credit"
        assert txn.amount.amount == Decimal("12345.00")
        assert txn.amount.currency == "INR"
        assert txn.transaction_date == date(2026, 1, 15)
        assert txn.counterparty == "Mr SAMPLE SENDER"
        assert txn.account_mask == "XX9999"
        assert txn.reference_number == "SAMP1234A5678901"
        assert txn.channel == "neft"

    def test_parses_reordered_detail_block(self):
        """Each label is matched independently, so field order does not matter."""
        reordered = (
            "Your account has been credited for NEFT received as per the "
            "details given below Date:  15/01/2026 Amount:  INR 12,345.00 "
            "Sent by:  Mr SAMPLE SENDER Sender Bank IFSC:  SAMP0001234 "
            "UTR No.:  SAMP1234A5678901 Credited to Your A/c:  XX9999 "
        )
        txn = parse_email("sbi", reordered).transaction
        assert txn is not None
        assert txn.amount.amount == Decimal("12345.00")
        assert txn.reference_number == "SAMP1234A5678901"
        assert txn.account_mask == "XX9999"

    def test_rejects_missing_date(self):
        html = self.SAMPLE.replace("Date:  15/01/2026 ", "")
        with pytest.raises(ParseError):
            parse_email("sbi", html)

    def test_rejects_missing_utr(self):
        """The UTR is the reconciler's dedup key, so its absence must fail."""
        html = self.SAMPLE.replace("UTR No.:  SAMP1234A5678901 ", "")
        with pytest.raises(ParseError):
            parse_email("sbi", html)

    def test_rejects_empty_utr_value(self):
        """An empty UTR field must not capture the following label token."""
        html = self.SAMPLE.replace("SAMP1234A5678901", "")
        with pytest.raises(ParseError):
            parse_email("sbi", html)

    def test_missing_ifsc_does_not_overswallow_sender(self):
        """Without the IFSC marker the sender is dropped, not over-captured."""
        html = self.SAMPLE.replace("Sender Bank IFSC:  SAMP0001234 ", "")
        txn = parse_email("sbi", html).transaction
        assert txn is not None
        assert txn.counterparty is None
        assert txn.amount.amount == Decimal("12345.00")
        assert txn.reference_number == "SAMP1234A5678901"

    def test_rejects_cc_spend_email(self):
        """The NEFT-credit parser must not shadow the CC spend shape."""
        html = (
            "<html><body><p>Rs.1,500.00 spent on your SBI Credit Card ending "
            "1234 at SAMPLE MERCHANT on 15/01/26.</p></body></html>"
        )
        result = parse_email("sbi", html)
        assert result.email_type == "sbi_cc_transaction_alert"


class TestHdfcAccountRtgsInitiatedDebit:
    """HDFC outward RTGS submission leg: the row that the ledger holds."""

    SAMPLE = (
        "<html><body><p>Dear Customer, Thank you for banking with HDFC Bank. "
        "You have successfully initiated a RTGS transaction of Rs. 99,999.99 "
        "from your HDFC Bank A/c XX0000 for a transfer to payee Sample Payee "
        "using HDFC Bank Online Banking. Not you? Call 00000000000/SMS "
        "'BLOCK OB' to 0000000000 from your registered mobile number."
        "</p></body></html>"
    )

    def test_parses_the_submission_leg(self):
        result = parse_email("hdfc", self.SAMPLE)
        assert result.email_type == "hdfc_account_rtgs_debit_alert"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "debit"
        assert txn.amount.amount == Decimal("99999.99")
        assert txn.account_mask == "XX0000"
        assert txn.counterparty == "Sample Payee"
        assert txn.channel == "rtgs"

    def test_carries_no_reference(self):
        """The submission leg has no UTR. The settlement leg supplies it."""
        txn = parse_email("hdfc", self.SAMPLE).transaction
        assert txn is not None
        assert txn.reference_number is None

    def test_takes_its_time_from_arrival(self):
        """The body has no date or time, so the consumer uses arrival."""
        result = parse_email("hdfc", self.SAMPLE)
        assert result.event_time_source == "message_arrival"
        txn = result.transaction
        assert txn is not None
        assert txn.transaction_date is None

    def test_does_not_take_the_neft_shape(self):
        """A NEFT debit must keep its own email_type."""
        html = (
            "<html><body><p>Rs. 1234.56 has been deducted from your HDFC Bank "
            "account ending in XX0000 for a transfer to payee Sample Payee via "
            "NEFT using HDFC Bank Online Banking.</p></body></html>"
        )
        assert parse_email("hdfc", html).email_type == "hdfc_account_neft_debit_alert"


class TestHdfcAccountRtgsCompleted:
    """HDFC outward RTGS settlement leg: it carries the reference."""

    SAMPLE = (
        "<html><body><p>Dear Customer, Greetings from HDFC Bank! Important "
        "Note: Your RTGS transfer has been completed successfully. We know "
        "timely updates matter, and we are happy to confirm this for you. "
        "Transaction Details: Amount: INR 99,999.99 Credited to beneficiary "
        "A/c ending: XX1111 Date &amp; Time: 15-01-2026 at 10:30:00 Reference "
        "Number: SAMPLER00000000000000 Thank you for banking with us."
        "</p></body></html>"
    )

    def test_parses_the_settlement_leg(self):
        result = parse_email("hdfc", self.SAMPLE)
        assert result.email_type == "hdfc_account_rtgs_completed_alert"
        txn = result.transaction
        assert txn is not None
        assert txn.amount.amount == Decimal("99999.99")
        assert txn.reference_number == "SAMPLER00000000000000"
        assert txn.channel == "rtgs"

    def test_reads_the_exact_date_and_time(self):
        """The settlement leg is the only leg that states a time."""
        txn = parse_email("hdfc", self.SAMPLE).transaction
        assert txn is not None
        assert txn.transaction_date == date(2026, 1, 15)
        assert txn.transaction_time == time(10, 30, 0)

    def test_sets_no_account_mask(self):
        """The body names the beneficiary account, not the source account.

        The reconciler drops every candidate whose stored mask disagrees
        with the incoming mask. A beneficiary mask would empty the
        candidate set, and an empty set makes the reconciler call the
        event new and insert a SECOND debit for one transfer.
        """
        txn = parse_email("hdfc", self.SAMPLE).transaction
        assert txn is not None
        assert txn.account_mask is None

    def test_keeps_the_beneficiary_account_for_debugging(self):
        """The mask still reaches raw_description, which dumps exclude."""
        txn = parse_email("hdfc", self.SAMPLE).transaction
        assert txn is not None
        assert "XX1111" in (txn.raw_description or "")

    def test_rejects_a_reference_that_is_footer_text(self):
        """An empty reference field must not capture the next word.

        The reconciler reads the reference as the identity of the event,
        so a word of boilerplate there would match the wrong row.
        """
        html = self.SAMPLE.replace(
            "Reference Number: SAMPLER00000000000000",
            "Reference Number: Thank you for banking with us",
        )
        with pytest.raises(ParseError):
            parse_email("hdfc", html)

    def test_rejects_a_body_without_the_reference(self):
        """The reference is the only field this leg exists to supply."""
        html = self.SAMPLE.replace("Reference Number: SAMPLER00000000000000 ", "")
        with pytest.raises(ParseError):
            parse_email("hdfc", html)


class TestIdfcCcReversal:
    """IDFC CC reversal, including the foreign-currency case."""

    SAMPLE = (
        "<html><body><p>Dear Cardmember, Transaction of SGD 99.99 done at "
        "SAMPLE MERCHANT on 15 JAN 2026 has been reversed to your IDFC FIRST "
        "Bank Credit Card ending XX0000. As per regulatory guidelines, if you "
        "have already paid for this transaction you may request for a refund "
        "of this amount in your bank account by calling us. Kindly note, in "
        "cases where the refund value amounts is Rs 50,000 or above, it is "
        "mandatory to share your most recent bank statement, for verification "
        "of account details. Do not share your Card Number, CVV, PIN, OTP, "
        "Internet Banking User ID and Password with anyone."
        "</p></body></html>"
    )

    def test_parses_a_foreign_currency_reversal(self):
        result = parse_email("idfc", self.SAMPLE)
        assert result.email_type == "idfc_cc_reversal_alert"
        txn = result.transaction
        assert txn is not None
        assert txn.direction == "credit"
        assert txn.amount.amount == Decimal("99.99")
        assert txn.counterparty == "SAMPLE MERCHANT"
        assert txn.card_mask == "XX0000"

    def test_keeps_the_currency_the_bank_writes(self):
        """The body carries no INR value, so the parser must not claim one."""
        txn = parse_email("idfc", self.SAMPLE).transaction
        assert txn is not None
        assert txn.amount.currency == "SGD"

    def test_parses_an_inr_reversal(self):
        html = self.SAMPLE.replace("SGD 99.99", "INR 500.00")
        txn = parse_email("idfc", html).transaction
        assert txn is not None
        assert txn.amount.currency == "INR"
        assert txn.amount.amount == Decimal("500.00")

    def test_is_not_taken_by_the_statement_stub(self):
        """The body names a "bank statement" and a "Password".

        Those two words once let the statement stub claim this email and
        drop the transaction.
        """
        result = parse_email("idfc", self.SAMPLE)
        assert result.email_type != "idfc_account_statement"
        assert result.transaction is not None


class TestIdfcStatementStubStillMatches:
    """The tightened statement anchor must keep real statements."""

    def test_account_statement(self):
        html = (
            "<html><body><p>Your Account Statement for the month of August "
            "2026 is attached. The password to open the statement is your "
            "date of birth in DDMMYYYY format.</p></body></html>"
        )
        assert parse_email("idfc", html).email_type == "idfc_account_statement"

    def test_credit_card_statement_at_a_glance(self):
        html = (
            "<html><body><p>Here's your FIRST Wealth Credit Card statement at "
            "a glance for card ending with XXXX0000: Statement Date 24/Jan/2026 "
            "Total Amount Due 1,234.00 Payment Due Date 08/Feb/2026. To access "
            "your e-statement, open the PDF file provided in this email. You "
            "will be prompted to enter a password to open the attachment."
            "</p></body></html>"
        )
        assert parse_email("idfc", html).email_type == "idfc_account_statement"


class TestIdfcStatementAnchorStaysTight:
    """The statement anchor must not re-admit alert boilerplate.

    Every IDFC alert warns about a "Password", and a reversal names a
    "bank statement". The pair of words alone once let the statement stub
    claim a reversal and drop its transaction.
    """

    def test_comma_less_boilerplate_is_not_a_statement(self):
        """The anchor must reject the boilerplate on its own merit.

        The reversal parser runs earlier and would catch a real reversal,
        but the stub must not depend on that order.
        """
        html = (
            "<html><body><p>Please share your bank statement for "
            "verification. Do not share your Password with anyone."
            "</p></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("idfc", html)

    def test_attached_your_statement_is_a_statement(self):
        """A bare "your statement" names the statement as the subject."""
        html = (
            "<html><body><p>Please find attached your statement. The "
            "password is your date of birth.</p></body></html>"
        )
        assert parse_email("idfc", html).email_type == "idfc_account_statement"

    def test_reversal_boilerplate_is_not_a_statement(self):
        html = (
            "<html><body><p>Dear Cardmember, Some alert text. Kindly note, in "
            "cases where the refund value amounts is Rs 50,000 or above, it is "
            "mandatory to share your most recent bank statement, for "
            "verification of account details. Do not share your Card Number, "
            "CVV, PIN, OTP, Internet Banking User ID and Password with anyone."
            "</p></body></html>"
        )
        with pytest.raises(ParseError):
            parse_email("idfc", html)


class TestIdfcStatementAttachmentWordings:
    """The anchor must read either word order, and hyphenated modifiers."""

    @pytest.mark.parametrize(
        "body",
        [
            "Please find the statement attached.",
            "Please find the statement enclosed.",
            "We have attached a password-protected statement.",
            "Please find attached the statement.",
            "Please find enclosed the monthly bank statement.",
        ],
    )
    def test_accepts_ordinary_attachment_wordings(self, body: str):
        html = f"<html><body><p>{body} The password is your date of birth.</p></body></html>"
        assert parse_email("idfc", html).email_type == "idfc_account_statement"


class TestCounterpartySource:
    """A parser states where the counterparty name came from."""

    NEFT = (
        "<html><body><p>Rs. 99,999.99 has been deducted from your HDFC Bank "
        "account ending in XX0000 for a transfer to payee Sample Payee via "
        "NEFT using HDFC Bank Online Banking.</p></body></html>"
    )

    def test_hdfc_transfer_reports_a_user_alias(self):
        """HDFC prints the payee label the user saved, not the account holder."""
        assert parse_email("hdfc", self.NEFT).counterparty_source == "user_alias"

    def test_a_bank_stated_name_is_not_an_alias(self):
        """ICICI states the beneficiary, so the name stays authoritative."""
        html = (
            "<html><body><p>Dear Customer, You have made an online ICICI fund "
            "transfer payment of Rs. 100.00 towards Sample Person from your "
            "ICICI Bank Savings Account XXXX0000 on Aug 28, 2026 at 04:30 p.m.. "
            "The Transaction ID is ABC123.</p></body></html>"
        )
        assert parse_email("icici", html).counterparty_source == "bank"


class TestBobCcTransactionAlert:
    SAMPLE_HTML = """
    <html><body><div><p>Dear Customer,</p><p>Thank you for using your BOBCARD **0000 for a transaction of  INR 1,000.00  at samplestore on 30-09-2026.</p>
    <p>Following this transaction, the available balance on your card is  Rs 99,000.00,
    with a total outstanding of  Rs 0.00.</p><p>Team BOBCARD</p></div></body></html>
    """

    def test_parses_spend(self):
        result = parse_email("bob", self.SAMPLE_HTML)

        assert result.email_type == "bob_cc_transaction_alert"
        assert result.bank == "bob"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("1000.00")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.card_mask == "0000"
        assert result.transaction.counterparty == "samplestore"
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("99000.00")
        assert result.transaction.transaction_date == date(2026, 9, 30)

    def test_upi_spend_drops_rail_prefix(self):
        html = self.SAMPLE_HTML.replace("at samplestore", "at upi-sample store")
        result = parse_email("bob", html)

        assert result.transaction is not None
        assert result.transaction.counterparty == "sample store"
        assert result.transaction.channel == "upi"


class TestSliceDebitedAlert:
    HTML = """
    <html><body><table>
      <tr><td>Hi Customer,</td></tr>
      <tr><td> ₹100 debited from your slice {kind}account xx0000 via UPI. </td></tr>
      <tr><td><table>
        <tr><td>Transaction date</td><td>30-Sep-26</td></tr>
        <tr><td>To</td><td>Sample Merchant</td></tr>
        <tr><td>RRN</td><td>000000000000</td></tr>
      </table></td></tr>
    </table></body></html>
    """

    @pytest.mark.parametrize("kind", ["bank ", ""])
    def test_parses_debit(self, kind):
        result = parse_email("slice", self.HTML.replace("{kind}", kind))

        assert result.email_type == "slice_transaction_alert"
        assert result.transaction is not None
        assert result.transaction.direction == "debit"
        assert result.transaction.amount.amount == Decimal("100")
        assert result.transaction.account_mask == "xx0000"
        assert result.transaction.channel == "upi"
        assert result.transaction.counterparty == "Sample Merchant"
        assert result.transaction.reference_number == "000000000000"
        assert result.transaction.transaction_date == date(2026, 9, 30)


class TestRevolutPocketTopup:
    HTML = """
    <html><body><table>
      <tr><td><h1>Money has been added to your Pocket</h1></td></tr>
      <tr><td>Hi Sample Customer,</td></tr>
      <tr><td>We're happy to let you know that your Pocket has been credited
        successfully. You can find details of your top-up below:</td></tr>
      <tr><td><p>Transaction date:</p><p>12 March 2026 7:05 PM IST</p></td></tr>
      <tr><td><span>Amount credited</span>:<p>&#8377;1,250.50</p></td></tr>
      <tr><td>Your current Pocket balance is &#8377;2,000.75.</td></tr>
      <tr><td>Revolut Payments India Private Limited</td></tr>
    </table></body></html>
    """

    def test_parses_topup_as_credit_with_balance(self):
        result = parse_email("revolut", self.HTML)

        assert result.email_type == "revolut_pocket_topup"
        assert result.bank == "revolut"
        assert result.transaction is not None
        assert result.transaction.direction == "credit"
        assert result.transaction.amount.amount == Decimal("1250.50")
        assert result.transaction.amount.currency == "INR"
        assert result.transaction.transaction_date == date(2026, 3, 12)
        assert result.transaction.transaction_time == time(19, 5)
        assert result.transaction.balance is not None
        assert result.transaction.balance.amount == Decimal("2000.75")
        assert result.transaction.counterparty == "Self"

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("Your current Pocket balance is &#8377;2,000.75.", ""),
            ("&#8377;1,250.50", "&#8377;1,250<span>.50</span>"),
        ],
        ids=["no-balance", "split-amount"],
    )
    def test_rejects_topup_without_a_whole_field(self, old, new):
        with pytest.raises(ParseError):
            parse_email("revolut", self.HTML.replace(old, new))

    def test_rejects_other_revolut_email(self):
        html = """
        <html><body><table>
          <tr><td>Money has been added to your Pocket</td></tr>
          <tr><td>Hi Sample Customer, your Pocket has been credited
            successfully. Sample Friend sent you money.</td></tr>
          <tr><td>Transaction date: 12 March 2026 7:05 PM IST</td></tr>
          <tr><td>Amount credited: &#8377;300</td></tr>
          <tr><td>Your current Pocket balance is &#8377;900.</td></tr>
          <tr><td>Revolut Payments India Private Limited</td></tr>
        </table></body></html>
        """

        with pytest.raises(ParseError):
            parse_email("revolut", html)
