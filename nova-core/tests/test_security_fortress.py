"""Tests for the NOVA OS Security Fortress module.

Run with: pytest tests/test_security_fortress.py -v
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest

from nova_core.security.fortress_core import SecurityFortress
from nova_core.security.fortress_crypto import (
    DecryptionError,
    FortressCrypto,
)
from nova_core.security.fortress_sandbox import (
    HardenedSandbox,
    SandboxLimits,
    SecurityViolation,
)
from nova_core.security.fortress_auth import (
    AuthResult,
    Capability,
    Role,
    SessionManager,
    SessionToken,
)
from nova_core.security.fortress_guardian import (
    AlertType,
    SecurityEvent,
    ThreatGuardian,
    ThreatLevel,
)
from nova_core.security.fortress_validator import (
    InputValidator,
    StringConstraints,
    ValidationFailure,
    ValidationResult,
)
from nova_core.security.fortress_integrity import IntegrityMonitor
from nova_core.security.fortress_network import (
    EgressBlockedError,
    NetworkGuard,
)
from nova_core.security.fortress_policy import (
    ActionVerdict,
    RiskLevel,
    SecurityPolicyEngine,
)
from nova_core.security.fortress_recovery import DisasterRecovery


# ---------------------------------------------------------------------------
# FortressCrypto Tests
# ---------------------------------------------------------------------------

class TestFortressCrypto:
    """Test suite for FortressCrypto."""

    def test_derive_and_verify_password(self) -> None:
        crypto = FortressCrypto()
        derived = crypto.derive_key("hunter2")
        assert crypto.verify_password("hunter2", derived) is True
        assert crypto.verify_password("wrong", derived) is False

    def test_aead_encrypt_decrypt(self) -> None:
        crypto = FortressCrypto()
        plaintext = "NOVA OS secret message"
        sealed = crypto.encrypt_aead(plaintext)
        decrypted = crypto.decrypt_aead(sealed)
        assert decrypted.decode("utf-8") == plaintext

    def test_aead_with_aad(self) -> None:
        crypto = FortressCrypto()
        sealed = crypto.encrypt_aead("data", associated_data=b"context")
        decrypted = crypto.decrypt_aead(sealed, associated_data=b"context")
        assert decrypted.decode("utf-8") == "data"

    def test_aead_tamper_detection(self) -> None:
        crypto = FortressCrypto()
        sealed = crypto.encrypt_aead("data")
        # Tamper with ciphertext
        tampered = type(sealed)(
            ciphertext=sealed.ciphertext[:-1] + bytes([sealed.ciphertext[-1] ^ 0xFF]),
            nonce=sealed.nonce,
            tag=sealed.tag,
        )
        with pytest.raises(DecryptionError):
            crypto.decrypt_aead(tampered)

    def test_hmac_sign_verify(self) -> None:
        crypto = FortressCrypto()
        sig = crypto.hmac_sign("important")
        assert crypto.hmac_verify("important", sig) is True
        assert crypto.hmac_verify("tampered", sig) is False

    def test_secure_hash(self) -> None:
        crypto = FortressCrypto()
        h1 = crypto.secure_hash("test", algorithm="sha3_256")
        h2 = crypto.secure_hash("test", algorithm="sha3_256")
        assert h1 == h2
        assert len(h1) == 64

    def test_pack_unpack_sealed(self) -> None:
        crypto = FortressCrypto()
        sealed = crypto.encrypt_aead("roundtrip")
        packed = FortressCrypto.pack_sealed(sealed)
        unpacked = FortressCrypto.unpack_sealed(packed)
        assert unpacked.nonce == sealed.nonce
        assert unpacked.tag == sealed.tag
        assert unpacked.ciphertext == sealed.ciphertext

    def test_secure_random(self) -> None:
        t1 = FortressCrypto.secure_token(32)
        t2 = FortressCrypto.secure_token(32)
        assert t1 != t2
        assert len(t1) > 32


# ---------------------------------------------------------------------------
# HardenedSandbox Tests
# ---------------------------------------------------------------------------

class TestHardenedSandbox:
    """Test suite for HardenedSandbox."""

    @pytest.fixture
    def sandbox(self) -> HardenedSandbox:
        return HardenedSandbox()

    @pytest.mark.asyncio
    async def test_echo_command(self, sandbox: HardenedSandbox) -> None:
        result = await sandbox.execute(["echo", "hello"])
        assert result.success is True
        assert "hello" in result.stdout
        assert result.killed_by_sandbox is False

    @pytest.mark.asyncio
    async def test_timeout(self, sandbox: HardenedSandbox) -> None:
        result = await sandbox.execute(
            ["sleep", "10"],
            limits=SandboxLimits(max_wall_time=1),
        )
        assert result.killed_by_sandbox is True
        assert "timeout" in result.kill_reason

    @pytest.mark.asyncio
    async def test_python_execution(self, sandbox: HardenedSandbox) -> None:
        result = await sandbox.execute_python("print(2 + 2)")
        assert result.success is True
        assert "4" in result.stdout

    @pytest.mark.asyncio
    async def test_python_with_context(self, sandbox: HardenedSandbox) -> None:
        result = await sandbox.execute_python(
            "print(name)",
            context={"name": "NOVA"},
        )
        assert result.success is True
        assert "NOVA" in result.stdout

    def test_sandbox_availability_report(self, sandbox: HardenedSandbox) -> None:
        report = sandbox.is_available()
        assert "rlimit" in report
        assert report["rlimit"] is True


# ---------------------------------------------------------------------------
# SessionManager Tests
# ---------------------------------------------------------------------------

class TestSessionManager:
    """Test suite for SessionManager."""

    @pytest.fixture
    def manager(self) -> SessionManager:
        return SessionManager()

    def test_authenticate_success(self, manager: SessionManager) -> None:
        result = manager.authenticate(
            "alice",
            {"password": "secret"},
            role=Role.USER,
        )
        assert result.success is True
        assert result.session is not None
        assert result.session.user_id == "alice"
        assert result.session.role == Role.USER

    def test_authenticate_rate_limit(self, manager: SessionManager) -> None:
        # Exhaust rate limit
        for _ in range(6):
            manager.authenticate("bob", {"password": "wrong"}, client_ip="1.2.3.4")
        result = manager.authenticate("bob", {"password": "wrong"}, client_ip="1.2.3.4")
        assert result.success is False
        assert result.retry_after > 0

    def test_validate_session(self, manager: SessionManager) -> None:
        auth = manager.authenticate("charlie", {"password": "ok"})
        assert auth.session is not None
        validated = manager.validate_session(auth.session.token)
        assert validated is not None
        assert validated.token == auth.session.token

    def test_revoke_session(self, manager: SessionManager) -> None:
        auth = manager.authenticate("dave", {"password": "ok"})
        assert auth.session is not None
        assert manager.revoke_session(auth.session.token) is True
        assert manager.validate_session(auth.session.token) is None

    def test_capability_check(self, manager: SessionManager) -> None:
        auth = manager.authenticate("eve", {"password": "ok"}, role=Role.USER)
        assert auth.session is not None
        assert SessionManager.has_capability(auth.session, Capability.AI_LOCAL) is True
        assert SessionManager.has_capability(auth.session, Capability.ADMIN_AUDIT_READ) is False

    def test_require_capability(self, manager: SessionManager) -> None:
        auth = manager.authenticate("frank", {"password": "ok"}, role=Role.ADMIN)
        assert auth.session is not None
        assert manager.require_capability(auth.session.token, Capability.ADMIN_POLICY_EDIT) is True


# ---------------------------------------------------------------------------
# ThreatGuardian Tests
# ---------------------------------------------------------------------------

class TestThreatGuardian:
    """Test suite for ThreatGuardian."""

    @pytest.fixture
    def guardian(self) -> ThreatGuardian:
        tg = ThreatGuardian()
        tg.start_monitoring()
        yield tg
        tg.stop_monitoring()

    def test_ingest_dangerous_command(self, guardian: ThreatGuardian) -> None:
        guardian.ingest(
            "nova-exec",
            "command_exec",
            "rm -rf /",
            severity=ThreatLevel.HIGH,
        )
        # The guardian may emit an alert async; check recent events
        events = guardian.get_recent_events("nova-exec")
        assert len(events) >= 1
        assert events[0].payload == "rm -rf /"

    def test_sequence_detection(self, guardian: ThreatGuardian) -> None:
        guardian._sequence_state["test-source"] = []
        guardian._check_sequences("test-source")
        # Should not crash with empty sequence
        assert guardian.get_status()["monitored_sources"] >= 0

    def test_status(self, guardian: ThreatGuardian) -> None:
        status = guardian.get_status()
        assert status["status"] == "monitoring"


# ---------------------------------------------------------------------------
# InputValidator Tests
# ---------------------------------------------------------------------------

class TestInputValidator:
    """Test suite for InputValidator."""

    @pytest.fixture
    def validator(self) -> InputValidator:
        return InputValidator()

    def test_validate_string_success(self, validator: InputValidator) -> None:
        result = validator.validate_string("hello", StringConstraints(min_length=1))
        assert result.valid is True
        assert result.value == "hello"

    def test_validate_string_too_short(self, validator: InputValidator) -> None:
        result = validator.validate_string("h", StringConstraints(min_length=2))
        assert result.valid is False
        assert "too short" in result.errors[0]

    def test_validate_path_traversal(self, validator: InputValidator) -> None:
        result = validator.validate_path("../../../etc/passwd")
        assert result.valid is False

    def test_validate_command_injection(self, validator: InputValidator) -> None:
        result = validator.validate_command("ls; rm -rf /")
        assert result.valid is False

    def test_validate_email(self, validator: InputValidator) -> None:
        assert validator.validate_email("test@example.com").valid is True
        assert validator.validate_email("not-an-email").valid is False

    def test_validate_url_blocks_localhost(self, validator: InputValidator) -> None:
        assert validator.validate_url("http://localhost:8080").valid is False
        assert validator.validate_url("https://example.com").valid is True

    def test_validate_json(self, validator: InputValidator) -> None:
        result = validator.validate_json('{"key": "value"}')
        assert result.valid is True
        assert result.value == {"key": "value"}

    def test_sanitize_html(self, validator: InputValidator) -> None:
        dirty = '<script>alert("xss")</script>hello'
        clean = validator.sanitize_html(dirty)
        assert "<script>" not in clean
        assert "hello" in clean

    def test_validate_intent(self, validator: InputValidator) -> None:
        result = validator.validate_intent({"text": "Open file", "source": "voice"})
        assert result.valid is True
        assert result.value.text == "Open file"


# ---------------------------------------------------------------------------
# IntegrityMonitor Tests
# ---------------------------------------------------------------------------

class TestIntegrityMonitor:
    """Test suite for IntegrityMonitor."""

    def test_initialize_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            nova_home = Path(tmpdir)
            monitor = IntegrityMonitor(nova_home=nova_home)
            baseline = monitor.initialize_baseline()
            assert isinstance(baseline, dict)

    def test_scan_no_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            nova_home = Path(tmpdir)
            monitor = IntegrityMonitor(nova_home=nova_home)
            monitor.initialize_baseline()
            report = monitor.scan()
            assert report.status in ("ok", "warning")

    def test_secure_boot_check(self) -> None:
        monitor = IntegrityMonitor()
        result = monitor.verify_secure_boot()
        assert isinstance(result, dict)
        assert "secure_boot_enabled" in result


# ---------------------------------------------------------------------------
# NetworkGuard Tests
# ---------------------------------------------------------------------------

class TestNetworkGuard:
    """Test suite for NetworkGuard."""

    @pytest.fixture
    def guard(self) -> NetworkGuard:
        ng = NetworkGuard()
        ng.load_policies()
        return ng

    def test_private_ip_blocked(self, guard: NetworkGuard) -> None:
        with pytest.raises(EgressBlockedError):
            guard.check_egress("192.168.1.1", port=443)

    def test_localhost_blocked(self, guard: NetworkGuard) -> None:
        with pytest.raises(EgressBlockedError):
            guard.check_egress("127.0.0.1", port=8080)

    def test_allowed_egress(self, guard: NetworkGuard) -> None:
        # DNS should be allowed
        assert guard.check_egress("8.8.8.8", port=53, protocol="udp") is True

    def test_status(self, guard: NetworkGuard) -> None:
        status = guard.get_status()
        assert status["tls_minimum_version"] == "TLSv1.3"


# ---------------------------------------------------------------------------
# SecurityPolicyEngine Tests
# ---------------------------------------------------------------------------

class TestSecurityPolicyEngine:
    """Test suite for SecurityPolicyEngine."""

    @pytest.fixture
    def engine(self) -> SecurityPolicyEngine:
        spe = SecurityPolicyEngine()
        spe.load_rules()
        return spe

    def test_delete_file_risk(self, engine: SecurityPolicyEngine) -> None:
        result = engine.evaluate_action("delete the report file")
        assert result["risk_level"] == RiskLevel.HIGH.name
        assert result["requires_confirmation"] is True

    def test_format_disk_blocked(self, engine: SecurityPolicyEngine) -> None:
        result = engine.evaluate_action("format the system disk")
        assert result["blocked"] is True
        assert result["risk_level"] == RiskLevel.CRITICAL.name

    def test_safe_action(self, engine: SecurityPolicyEngine) -> None:
        result = engine.evaluate_action("open the browser")
        assert result["risk_level"] == RiskLevel.SAFE.name
        assert result["blocked"] is False

    def test_batch_evaluation(self, engine: SecurityPolicyEngine) -> None:
        actions = ["send email", "delete file", "open app"]
        summary = engine.get_risk_summary(actions)
        assert summary["highest_risk"] == RiskLevel.HIGH.name
        assert summary["confirmation_count"] >= 1


# ---------------------------------------------------------------------------
# DisasterRecovery Tests
# ---------------------------------------------------------------------------

class TestDisasterRecovery:
    """Test suite for DisasterRecovery."""

    def test_create_and_list_backups(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            nova_home = Path(tmpdir)
            recovery = DisasterRecovery(nova_home=nova_home)
            manifest = recovery.create_backup(label="test")
            assert manifest.backup_id.startswith("nova_backup_")

            backups = recovery.list_backups()
            assert len(backups) >= 1
            assert backups[0].backup_id == manifest.backup_id

    def test_sanitize_for_export(self) -> None:
        recovery = DisasterRecovery()
        dirty = {
            "user": "alice",
            "api_key": "super_secret_key_12345",
            "nested": {"password": "hunter2"},
        }
        clean = recovery.sanitize_for_export(dirty)
        assert clean["api_key"] == "[REDACTED]"
        assert clean["nested"]["password"] == "[REDACTED]"
        assert clean["user"] == "alice"

    def test_incident_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            nova_home = Path(tmpdir)
            recovery = DisasterRecovery(nova_home=nova_home)
            snapshot = recovery.create_incident_snapshot("TEST-001")
            assert snapshot.exists()
            assert snapshot.name == "TEST-001"


# ---------------------------------------------------------------------------
# SecurityFortress Integration Tests
# ---------------------------------------------------------------------------

class TestSecurityFortress:
    """Integration tests for the full SecurityFortress."""

    @pytest.mark.asyncio
    async def test_guard_context_manager(self) -> None:
        fortress = SecurityFortress()
        async with fortress.guard():
            assert fortress._initialized is True
            status = fortress.integrity.get_status()
            assert "baseline_files" in status

    def test_check_safety(self) -> None:
        fortress = SecurityFortress()
        result = fortress.check_safety("delete all files")
        assert result["blocked"] is False  # HIGH requires confirmation, not block
        assert result["risk_level"] == RiskLevel.HIGH.name

    def test_require_consent(self) -> None:
        fortress = SecurityFortress()
        from nova_core.security.consent import DataType
        result = fortress.require_consent(DataType.SCREEN_CONTENT)
        assert result is False  # Default: no consent
