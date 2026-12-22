from datetime import date, datetime, timedelta
import io
import os
import tempfile
import uuid

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.models.auth import UserAuth, hash_password
from backend.models.database import Base, get_db
from backend.models.expense import Expense
from backend.models.merchant import Merchant
from backend.models.obligation import Obligation
from backend.models.refund import Refund
from backend.models.settlement import Settlement
from backend.models.transaction import Transaction


_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
TEST_DB_URL = f"sqlite:///{_tmp_db.name}"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _seed_isolated_db():
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    try:
        today = date.today()

        # 1. Mature demo merchant: merch_urbancart (120 days up to today)
        urban_start = today - timedelta(days=119)
        m_urban = Merchant(
            merchant_id="merch_urbancart",
            business_name="UrbanCart Direct",
            business_type="D2C_RETAIL",
            created_at=datetime.combine(urban_start, datetime.min.time()),
            starting_balance=650000.0,
            minimum_operating_cash=150000.0,
            settlement_cycle="T+2",
            currency="INR",
        )
        db.add(m_urban)

        for i in range(120):
            d = urban_start + timedelta(days=i)
            db.add(Transaction(
                transaction_id=f"u_txn_{i}",
                merchant_id="merch_urbancart",
                timestamp=datetime.combine(d - timedelta(days=2), datetime.min.time()),
                amount=26000.0,
                payment_method="UPI",
                status="SUCCESS",
                customer_segment="RETAIL",
                order_value=26000.0,
            ))
            db.add(Settlement(
                settlement_id=f"u_stl_{i}",
                merchant_id="merch_urbancart",
                source_transaction_date=d - timedelta(days=2),
                settlement_date=d,
                gross_amount=26000.0,
                fees=500.0,
                taxes=100.0,
                adjustments=0.0,
                net_amount=25400.0,
                status="SETTLED",
            ))
            db.add(Expense(
                expense_id=f"u_exp_{i}",
                merchant_id="merch_urbancart",
                date=d,
                category="OPERATIONS",
                amount=23500.0,
                priority="HIGH",
            ))

        db.add(Refund(
            refund_id="u_ref_1",
            merchant_id="merch_urbancart",
            transaction_id="u_txn_100",
            timestamp=datetime.combine(today - timedelta(days=5), datetime.min.time()),
            amount=1200.0,
            reason="DAMAGED",
        ))
        db.add(Obligation(
            obligation_id="u_ob_supplier",
            merchant_id="merch_urbancart",
            due_date=today + timedelta(days=5),
            amount=750000.0,
            category="SUPPLIER",
            priority="MANDATORY",
            recurring=False,
            status="UPCOMING",
        ))

        # 2. Onboarding merchant: merch_newonboard (9 days history)
        new_start = today - timedelta(days=8)
        m_new = Merchant(
            merchant_id="merch_newonboard",
            business_name="Apex Logistics (New Account)",
            business_type="LOGISTICS",
            created_at=datetime.combine(new_start, datetime.min.time()),
            starting_balance=150000.0,
            minimum_operating_cash=50000.0,
            settlement_cycle="T+2",
            currency="INR",
        )
        db.add(m_new)
        for i in range(9):
            d = new_start + timedelta(days=i)
            db.add(Settlement(
                settlement_id=f"n_stl_{i}",
                merchant_id="merch_newonboard",
                source_transaction_date=d - timedelta(days=2),
                settlement_date=d,
                gross_amount=8000.0,
                fees=150.0,
                taxes=50.0,
                adjustments=0.0,
                net_amount=7800.0,
                status="SETTLED",
            ))

        # 3. Isolated merchant for statement upload & obligation tests
        m_iso = Merchant(
            merchant_id="merch_test_isolated",
            business_name="Test Store Isolated",
            business_type="D2C",
            created_at=datetime.combine(today - timedelta(days=30), datetime.min.time()),
            starting_balance=500000.0,
            minimum_operating_cash=100000.0,
            settlement_cycle="T+2",
            currency="INR",
        )
        db.add(m_iso)

        db.add_all([
            UserAuth(
                email="admin@urbancart.in",
                merchant_id="merch_urbancart",
                password_hash=hash_password("admin123"),
                role="Merchant Administrator",
            ),
            UserAuth(
                email="accounts@apexlogistics.in",
                merchant_id="merch_newonboard",
                password_hash=hash_password("admin123"),
                role="Merchant Administrator",
            ),
            UserAuth(
                email="isolated@test.com",
                merchant_id="merch_test_isolated",
                password_hash=hash_password("admin123"),
                role="Merchant Administrator",
            ),
        ])
        db.commit()
    finally:
        db.close()


_seed_isolated_db()
app.dependency_overrides[get_db] = _override_get_db
client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _cleanup_isolated_db():
    yield
    app.dependency_overrides.pop(get_db, None)
    test_engine.dispose()
    if os.path.exists(_tmp_db.name):
        os.remove(_tmp_db.name)


def _auth_headers(email: str = "admin@urbancart.in", password: str = "admin123") -> dict:
    resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_endpoint():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "HEALTHY"
    assert "model_version" in data


def test_protected_endpoints_require_authentication():
    assert client.get("/api/v1/merchants").status_code == 401
    assert client.get("/api/v1/merchants/merch_urbancart/summary").status_code == 401
    assert client.post("/api/v1/merchants/merch_urbancart/update-balance", json={"new_balance": 1000.0}).status_code == 401


def test_cross_merchant_access_forbidden():
    headers = _auth_headers("accounts@apexlogistics.in")
    resp = client.get("/api/v1/merchants/merch_urbancart/summary", headers=headers)
    assert resp.status_code == 403


def test_list_merchants_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    response = client.get("/api/v1/merchants", headers=headers)
    assert response.status_code == 200
    merchants = response.json()
    assert len(merchants) == 1
    assert merchants[0]["merchant_id"] == "merch_urbancart"


def test_merchant_summary_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    response = client.get("/api/v1/merchants/merch_urbancart/summary", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["merchant_id"] == "merch_urbancart"
    assert data["current_cash"] > 0
    assert data["minimum_operating_cash"] > 0
    assert data["data_quality_score"] > 0
    assert data["risk_level"] in ["LOW", "MODERATE", "HIGH", "CRITICAL"]


def test_merchant_cashflow_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    response = client.get("/api/v1/merchants/merch_urbancart/cashflow", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert len(data["entries"]) >= 100
    assert data["current_balance"] > 0


def test_merchant_forecast_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    response = client.get("/api/v1/merchants/merch_urbancart/forecast?horizon_days=30", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["horizon_days"] == 30
    assert len(data["points"]) == 30
    assert data["confidence"] > 0.60


def test_evaluate_decision_caution_for_urbancart():
    headers = _auth_headers("admin@urbancart.in")
    payload = {
        "amount": 200000.0,
        "category": "INVENTORY",
        "commitment_date": (date.today() + timedelta(days=1)).isoformat(),
    }
    response = client.post("/api/v1/merchants/merch_urbancart/decision", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["decision"] in ["CAUTION", "HIGH_RISK"]
    assert len(data["evidence"]) >= 3
    assert len(data["safer_alternatives"]) >= 1


def test_evaluate_decision_abstention_for_new_merchant():
    headers = _auth_headers("accounts@apexlogistics.in")
    payload = {
        "amount": 30000.0,
        "category": "INVENTORY",
    }
    response = client.post("/api/v1/merchants/merch_newonboard/decision", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["decision"] == "INSUFFICIENT_CONFIDENCE"
    assert data["abstention_reason"] is not None


def test_scenario_simulation_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    payload = {
        "revenue_change_pct": -15.0,
        "refund_change_pct": 20.0,
        "settlement_delay_days": 2,
    }
    response = client.post("/api/v1/merchants/merch_urbancart/scenario", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["delta_min_cash"] < 0
    assert len(data["trajectory"]) == 30


def test_copilot_chat_intent_endpoint():
    headers = _auth_headers("admin@urbancart.in")
    payload = {"question": "Can I spend ₹2,00,000 tomorrow?"}
    response = client.post("/api/v1/merchants/merch_urbancart/copilot", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["intent_detected"] == "EVALUATE_COMMITMENT"
    assert "Verdict" in data["response_text"]
    assert len(data["grounded_evidence"]) > 0


def test_models_evaluation_endpoint():
    response = client.get("/api/v1/models/evaluation")
    assert response.status_code == 200
    data = response.json()
    assert "benchmarks" in data
    assert len(data["benchmarks"]) == 4


def test_upload_merchant_statement_csv():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    csv_content = b"Date,Description,Amount,Type\n2026-08-25,Test Inflow,50000.0,INFLOW\n2026-08-26,Test Outflow,15000.0,OUTFLOW\n"
    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("statement.csv", csv_content, "text/csv")},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["rows_processed"] == 2
    assert data["inflows_added"] == 1
    assert data["outflows_added"] == 1


def test_upload_statement_with_balance_sync():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    csv_with_balance = (
        b"Date,Description,Credit,Debit,Balance\n"
        b"2026-08-28,Opening Balance,0.0,0.0,850000.00\n"
        b"2026-08-29,Vendor Payout,0.0,20000.00,830000.00\n"
        b"2026-08-30,Client Settlement,120000.00,0.0,950000.00\n"
    )
    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("hdfc_statement.csv", csv_with_balance, "text/csv")},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["closing_balance_extracted"] == 950000.0
    assert data["new_cash"] == 950000.0


def test_upload_excel_statement():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws.append(["Date", "Description", "Credit", "Debit", "Balance"])
    ws.append(["2026-08-25", "Client Payout", 75000.0, 0.0, 875000.0])
    ws.append(["2026-08-26", "Office Supplies", 0.0, 5000.0, 870000.0])

    buf = io.BytesIO()
    wb.save(buf)
    excel_bytes = buf.getvalue()

    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("statement.xlsx", excel_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["rows_processed"] == 2
    assert data["inflows_added"] == 1
    assert data["outflows_added"] == 1
    assert data["closing_balance_extracted"] == 870000.0


def test_upload_statement_with_hdfc_bank_format():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    statement = (
        b"Txn Date,Particulars,Withdrawal Amt.,Deposit Amt.,Closing Balance (INR)\n"
        b"28-Aug-2026,UPI-SETTLEMENT-PAYOUT,0.0,95000.00,980000.00\n"
        b"29-Aug-2026,SUPPLIER RAW MATERIALS,42000.00,0.0,938000.00\n"
    )
    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("hdfc_aug_statement.csv", statement, "text/csv")},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["rows_processed"] == 2
    assert data["inflows_added"] == 1
    assert data["outflows_added"] == 1
    assert data["closing_balance_extracted"] == 938000.0
    assert data["new_cash"] == 938000.0
    assert len(data["preview_rows"]) == 2


def test_upload_statement_with_manual_balance_override():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    csv_data = b"Date,Description,Amount,Type\n2026-08-30,Retail Inflow,30000.0,INFLOW\n"
    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("inflow_only.csv", csv_data, "text/csv")},
        data={"closing_balance": "1050000.00"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["closing_balance_extracted"] == 1050000.0
    assert data["new_cash"] == 1050000.0


def test_get_merchant_statement_history():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    response = client.get(f"/api/v1/merchants/{m_id}/statement-history", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "entries" in data
    assert "current_balance" in data
    assert "total_credits" in data
    assert "total_debits" in data


def test_login_or_register_new_merchant_with_real_email():
    unique_email = f"fresh_{uuid.uuid4().hex[:6]}@gmail.com"
    payload = {
        "email": unique_email,
        "password": "SecurePassword123",
        "business_name": "Fresh Organic Store",
        "initial_balance": 2000.0,
    }
    response = client.post("/api/v1/merchants/login-or-register", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == unique_email
    assert data["business_name"] == "Fresh Organic Store"
    assert data["is_new"] is True
    assert "merch_" in data["merchant_id"]
    assert data["access_token"]


def test_login_existing_merchant_and_wrong_password():
    test_email = f"existing_{uuid.uuid4().hex[:6]}@gmail.com"
    client.post("/api/v1/merchants/login-or-register", json={"email": test_email, "password": "SecurePassword123"})

    resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": test_email, "password": "SecurePassword123"},
    )
    assert resp.status_code == 200
    assert resp.json()["is_new"] is False
    assert resp.json()["access_token"]

    wrong_resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": test_email, "password": "WrongPassword"},
    )
    assert wrong_resp.status_code == 401


def test_reset_password_endpoint(monkeypatch):
    import uuid
    from backend.services import password_reset_service
    from backend.models.database import Base

    Base.metadata.create_all(bind=test_engine)
    test_email = f"reset_{uuid.uuid4().hex[:6]}@gmail.com"
    client.post("/api/v1/merchants/login-or-register", json={"email": test_email, "password": "OldPassword123"})

    monkeypatch.setattr(password_reset_service.settings, "PASSWORD_RESET_SECRET", "test-reset-secret-" * 3)
    monkeypatch.setattr(password_reset_service.settings, "SMTP_HOST", "smtp.test.local")
    monkeypatch.setattr(password_reset_service.settings, "SMTP_PORT", 587)
    monkeypatch.setattr(password_reset_service.settings, "SMTP_USERNAME", "test-user")
    monkeypatch.setattr(password_reset_service.settings, "SMTP_PASSWORD", "test-password")
    monkeypatch.setattr(password_reset_service.settings, "SMTP_FROM_EMAIL", "no-reply@test.local")

    sent_codes = []
    monkeypatch.setattr(
        password_reset_service,
        "send_password_reset_email",
        lambda email, code: sent_codes.append((email, code)),
    )
    unknown_resp = client.post(
        "/api/v1/merchants/reset-password/request",
        json={"email": f"missing_{uuid.uuid4().hex[:6]}@gmail.com"},
    )
    request_resp = client.post(
        "/api/v1/merchants/reset-password/request",
        json={"email": test_email},
    )
    assert unknown_resp.status_code == request_resp.status_code == 202
    assert unknown_resp.json() == request_resp.json()
    assert len(sent_codes) == 1
    code = sent_codes[0][1]

    reset_payload = {
        "email": test_email,
        "code": "00000000" if code != "00000000" else "00000001",
        "new_password": "NewPassword456",
    }
    invalid_resp = client.post("/api/v1/merchants/reset-password", json=reset_payload)
    assert invalid_resp.status_code == 400

    reset_payload["code"] = code
    reset_resp = client.post("/api/v1/merchants/reset-password", json=reset_payload)
    assert reset_resp.status_code == 200
    assert code not in str(reset_resp.json())

    login_resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": test_email, "password": "NewPassword456"},
    )
    assert login_resp.status_code == 200
    assert client.post("/api/v1/merchants/reset-password", json=reset_payload).status_code == 400


def test_password_reset_locks_after_five_invalid_codes(monkeypatch):
    import uuid
    from backend.services import password_reset_service
    from backend.models.database import Base

    Base.metadata.create_all(bind=test_engine)
    for key, value in {
        "PASSWORD_RESET_SECRET": "test-reset-secret-" * 3,
        "SMTP_HOST": "smtp.test.local",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "test-user",
        "SMTP_PASSWORD": "test-password",
        "SMTP_FROM_EMAIL": "no-reply@test.local",
    }.items():
        monkeypatch.setattr(password_reset_service.settings, key, value)

    email = f"locked_{uuid.uuid4().hex[:6]}@gmail.com"
    password = "OriginalPassword123"
    client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": email, "password": password},
    )
    sent_codes = []
    monkeypatch.setattr(
        password_reset_service,
        "send_password_reset_email",
        lambda recipient, code: sent_codes.append(code),
    )
    client.post("/api/v1/merchants/reset-password/request", json={"email": email})
    code = sent_codes[0]
    invalid_code = "00000000" if code != "00000000" else "00000001"

    for _ in range(5):
        response = client.post(
            "/api/v1/merchants/reset-password",
            json={
                "email": email,
                "code": invalid_code,
                "new_password": "ReplacementPassword123",
            },
        )
        assert response.status_code == 400

    locked_response = client.post(
        "/api/v1/merchants/reset-password",
        json={
            "email": email,
            "code": code,
            "new_password": "ReplacementPassword123",
        },
    )
    assert locked_response.status_code == 400
    login_response = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": email, "password": password},
    )
    assert login_response.status_code == 200


def test_password_reset_fails_closed_without_smtp_configuration(monkeypatch):
    from backend.services import password_reset_service

    monkeypatch.setattr(password_reset_service.settings, "PASSWORD_RESET_SECRET", "")
    response = client.post(
        "/api/v1/merchants/reset-password/request",
        json={"email": "someone@example.com"},
    )
    assert response.status_code == 503


def test_legacy_password_hash_is_upgraded_after_login():
    import hashlib
    import uuid
    from backend.models.auth import UserAuth

    email = f"legacy_{uuid.uuid4().hex[:6]}@gmail.com"
    password = "LegacyPassword123"
    register_resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": email, "password": password},
    )
    assert register_resp.status_code == 200

    db = TestingSessionLocal()
    try:
        auth_entry = db.query(UserAuth).filter(UserAuth.email == email).first()
        auth_entry.password_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        db.commit()
    finally:
        db.close()

    login_resp = client.post(
        "/api/v1/merchants/login-or-register",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200

    db = TestingSessionLocal()
    try:
        auth_entry = db.query(UserAuth).filter(UserAuth.email == email).first()
        assert auth_entry.password_hash.startswith("pbkdf2_sha256$")
    finally:
        db.close()


def test_new_account_requires_strong_password():
    import uuid

    response = client.post(
        "/api/v1/merchants/login-or-register",
        json={
            "email": f"weak_{uuid.uuid4().hex[:6]}@gmail.com",
            "password": "shortpass",
        },
    )
    assert response.status_code == 422


def test_upload_phonepe_statement_not_extracting_platform_fee_as_balance():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    phonepe_csv = (
        b"Date,Description,Amount,Type\n"
        b"2026-08-15,Paid to Merchant XYZ (Platform fee Rs 6.00),2000.00,OUTFLOW\n"
        b"2026-08-20,Received from Client ABC,1500.00,INFLOW\n"
    )
    response = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("PhonePe_Statement_Aug2026.csv", phonepe_csv, "text/csv")},
        data={"closing_balance": "2000.00", "replace_mode": "true"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["closing_balance_extracted"] != 6.0
    assert data["new_cash"] == 2000.0
    assert data["rows_processed"] == 2
    assert data["inflows_added"] == 1
    assert data["outflows_added"] == 1


def test_balance_update_and_upload_do_not_reduce_obligations():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    due_str = (date.today() + timedelta(days=7)).isoformat()
    ob_resp = client.post(
        f"/api/v1/merchants/{m_id}/obligations",
        json={
            "category": "SUPPLIER",
            "amount": 100000.0,
            "due_date": due_str,
            "priority": "MANDATORY",
            "recurring": False,
        },
        headers=headers,
    )
    assert ob_resp.status_code == 200
    ob_id = ob_resp.json()["obligation_id"]

    # Lower balance drastically -> obligation must stay 100000.0
    bal_resp = client.post(
        f"/api/v1/merchants/{m_id}/update-balance",
        json={"new_balance": 10000.0},
        headers=headers,
    )
    assert bal_resp.status_code == 200

    # Upload statement in replace_mode with low closing balance -> obligation must still stay 100000.0
    csv_data = b"Date,Description,Amount,Type\n2026-08-30,Retail Inflow,5000.0,INFLOW\n"
    up_resp = client.post(
        f"/api/v1/merchants/{m_id}/upload-statement",
        files={"file": ("small.csv", csv_data, "text/csv")},
        data={"closing_balance": "10000.0", "replace_mode": "true"},
        headers=headers,
    )
    assert up_resp.status_code == 200

    obs = client.get(f"/api/v1/merchants/{m_id}/obligations", headers=headers).json()
    matched = [o for o in obs if o["obligation_id"] == ob_id]
    assert len(matched) == 1
    assert matched[0]["amount"] == 100000.0

    client.delete(f"/api/v1/merchants/{m_id}/obligations/{ob_id}", headers=headers)


def test_create_and_delete_obligation_endpoint():
    headers = _auth_headers("isolated@test.com")
    m_id = "merch_test_isolated"
    due_1 = (date.today() + timedelta(days=10)).isoformat()
    due_2 = (date.today() + timedelta(days=17)).isoformat()

    payload = {
        "category": "PAYROLL",
        "amount": 15000.0,
        "due_date": due_1,
        "priority": "MANDATORY",
        "recurring": True,
    }
    create_res = client.post(f"/api/v1/merchants/{m_id}/obligations", json=payload, headers=headers)
    assert create_res.status_code == 200
    ob_data = create_res.json()
    assert ob_data["amount"] == 15000.0
    assert ob_data["category"] == "PAYROLL"
    assert ob_data["status"] == "UPCOMING"
    ob_id = ob_data["obligation_id"]

    get_res = client.get(f"/api/v1/merchants/{m_id}/obligations", headers=headers)
    assert get_res.status_code == 200
    obs = get_res.json()
    assert any(o["obligation_id"] == ob_id for o in obs)

    update_res = client.put(
        f"/api/v1/merchants/{m_id}/obligations/{ob_id}",
        json={"amount": 18500.0, "category": "MARKETING", "due_date": due_2, "priority": "HIGH"},
        headers=headers,
    )
    assert update_res.status_code == 200
    up_data = update_res.json()
    assert up_data["amount"] == 18500.0
    assert up_data["category"] == "MARKETING"
    assert up_data["due_date"] == due_2
    assert up_data["priority"] == "HIGH"

    del_res = client.delete(f"/api/v1/merchants/{m_id}/obligations/{ob_id}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "SUCCESS"


def test_new_merchant_has_starter_obligations():
    test_email = f"merchant_bills_{uuid.uuid4().hex[:6]}@gmail.com"
    reg_resp = client.post("/api/v1/merchants/login-or-register", json={"email": test_email, "password": "StrongPassword123"})
    assert reg_resp.status_code == 200
    reg_data = reg_resp.json()
    m_id = reg_data["merchant_id"]
    headers = {"Authorization": f"Bearer {reg_data['access_token']}"}

    obs_resp = client.get(f"/api/v1/merchants/{m_id}/obligations", headers=headers)
    assert obs_resp.status_code == 200
    obs = obs_resp.json()
    assert len(obs) >= 1
    categories = [o["category"] for o in obs]
    assert "TAX" in categories or "UTILITIES" in categories
