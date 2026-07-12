# NOVA OS Security Documentation

> **Defense-in-Depth for an AI-Native Operating System**
>
> NOVA OS is designed with security as a foundational principle, not an afterthought. Every component — from cryptographic primitives to the self-upgrade mechanism — follows defense-in-depth principles.

---

## Table of Contents

1. [Security Architecture Overview](#1-security-architecture-overview)
2. [Threat Model](#2-threat-model)
3. [The 10 Security Layers](#3-the-10-security-layers)
4. [Cryptographic Primitives](#4-cryptographic-primitives)
5. [Self-Upgrade Security](#5-self-upgrade-security)
6. [Audit & Logging](#6-audit--logging)
7. [Consent & Privacy](#7-consent--privacy)
8. [Hardening Guide](#8-hardening-guide)
9. [Incident Response](#9-incident-response)
10. [Security Checklist](#10-security-checklist)

---

## 1. Security Architecture Overview

NOVA OS implements a **defense-in-depth security model** with 10 concentric layers of protection. Each layer is designed to be independently effective — if one layer is compromised, the others still protect the system.

```
┌─────────────────────────────────────────────────────────────┐
│  Layer 1:  NETWORK GUARD      — TLS, egress filtering       │
│  Layer 2:  THREAT GUARDIAN    — Behavioral anomaly detection │
│  Layer 3:  AUTHENTICATION     — Sessions, capabilities       │
│  Layer 4:  POLICY ENGINE      — Configurable security rules  │
│  Layer 5:  INPUT VALIDATOR    — Schema validation, sanitization│
│  Layer 6:  INTEGRITY MONITOR  — File integrity, tamper detection│
│  Layer 7:  HARDENED SANDBOX   — seccomp, namespaces, cgroups │
│  Layer 8:  CRYPTOGRAPHY       — AES-GCM, ChaCha20, Argon2   │
│  Layer 9:  AUDIT & RECOVERY   — Immutable logs, backups      │
│  Layer 10: CONSENT ENGINE     — Explicit user approval       │
└─────────────────────────────────────────────────────────────┘
```

### Security Design Principles

| Principle | Implementation |
|---|---|
| **Least Privilege** | Every service runs with minimal permissions. Sandboxed execution restricts capabilities. |
| **Fail Secure** | On any security failure, the system defaults to denying access. |
| **Defense in Depth** | 10 independent security layers — no single point of failure. |
| **Zero Trust** | Every action is verified, every input is validated, every access is logged. |
| **Explicit Consent** | Cloud processing requires per-data-type user approval. |
| **Immutable Audit** | All actions are logged to tamper-resistant storage. |
| **Atomic Recovery** | Pre-update snapshots enable instant rollback on failure. |

---

## 2. Threat Model

### Assets

| Asset | Value | Protection |
|---|---|---|
| User data (files, screen content, clipboard) | Critical | Local-only by default, encrypted stores, explicit consent |
| AI model weights | High | Local GPU only, no external transmission |
| API keys & tokens | Critical | Encrypted SQLite vault, hardware-backed where available |
| World model (user memory) | Critical | Encrypted ChromaDB + SQLite, local only |
| System integrity | Critical | File integrity monitoring, signed updates, sandboxing |
| Audit logs | High | Immutable SQLite with tamper-resistant timestamps |

### Threat Actors

| Actor | Motivation | Mitigation |
|---|---|---|
| Remote attacker | Exfiltrate data, gain control | Network guard, TLS pinning, egress filtering, sandboxing |
| Malicious AI command | Delete files, send data | Safety layer, confirmation for risky ops, policy engine |
| Compromised dependency | Supply chain attack | Signed manifests, hash verification, sandboxed execution |
| Insider (user) | Bypass restrictions | Audit logging, immutable records, capability-based access |
| Physical attacker | Access offline data | Full-disk encryption, encrypted key vault, secure boot |

### Attack Scenarios & Defenses

#### Scenario 1: Prompt Injection Leading to Data Exfiltration
**Attack**: Adversarial input tricks the AI into sending user data to a remote server.
**Defense**:
- Input validator sanitizes all prompts (Layer 5)
- Network guard blocks unauthorized egress (Layer 1)
- Consent engine requires explicit approval for cloud data transmission (Layer 10)
- Audit log records the attempt (Layer 9)

#### Scenario 2: Malicious Generated Utility
**Attack**: User asks NOVA to generate a script that contains malicious code.
**Defense**:
- AST-based security scanning detects dangerous patterns (nova-utility validator)
- Shellcheck validates shell scripts
- Sandboxed execution tests the utility in isolation (Layer 7)
- Capability-based permissions restrict filesystem/network access
- Digital signing ensures integrity after validation

#### Scenario 3: Compromised Update Server
**Attack**: Attacker serves a malicious update manifest.
**Defense**:
- All manifests are Ed25519-signed (self-upgrade crypto)
- Trust anchor store verifies signatures against known keys
- Package hashes are verified during download
- Atomic snapshots enable instant rollback if health checks fail

#### Scenario 4: Memory Dump Attack
**Attack**: Attacker dumps process memory to extract secrets.
**Defense**:
- Secure memory zeroization wipes keys after use (crypto-guard zeroize)
- Hardware-backed key vault (TPM/YubiKey) never exposes keys to RAM
- Argon2id memory-hard hashing resists brute-force

---

## 3. The 10 Security Layers

### Layer 1: Network Guard (`fortress_network.py`)
- **TLS Certificate Pinning**: Prevents MITM attacks on known endpoints
- **Egress Filtering**: Only allows connections to whitelisted hosts
- **Connection Policies**: Rate limiting, timeout enforcement, protocol restrictions
- **DNS-over-HTTPS**: Optional encrypted DNS to prevent DNS poisoning

### Layer 2: Threat Guardian (`fortress_guardian.py`)
- **Behavioral Anomaly Detection**: Baselines normal behavior and flags deviations
- **Rate Limiting**: Per-endpoint request throttling
- **IP Reputation**: Blocks known malicious IPs
- **Real-time Alerts**: Integrates with OS awareness for immediate notification

### Layer 3: Authentication (`fortress_auth.py`)
- **Session Management**: Cryptographically secure session tokens with expiration
- **Capability-Based Access Control (CBAC)**: Fine-grained permissions per operation
- **Multi-Factor Authentication**: Optional MFA for critical operations
- **Privilege Escalation Detection**: Alerts on unexpected permission changes

### Layer 4: Policy Engine (`fortress_policy.py`)
- **Configurable Rules**: JSON/TOML-based security policies
- **Risk Scoring**: Every action is scored as low/medium/high/critical
- **Auto-Blocking**: High-risk actions are blocked by default
- **Policy Versioning**: Policies are versioned and auditable

### Layer 5: Input Validator (`fortress_validator.py`)
- **Schema Validation**: Pydantic models enforce strict input types
- **Injection Prevention**: SQL, command, and path injection sanitization
- **Length Limits**: Maximum input sizes prevent DoS
- **Content-Type Enforcement**: Rejects unexpected payload formats

### Layer 6: Integrity Monitor (`fortress_integrity.py`)
- **File Integrity Checks**: SHA-256 baselines for critical files
- **Secure Boot Verification**: Validates boot chain integrity
- **Tamper Detection**: Alerts when protected files are modified
- **Baseline Management**: Automatic baseline creation and updates

### Layer 7: Hardened Sandbox (`fortress_sandbox.py`)
- **seccomp BPF Filters**: Syscall whitelisting
- **Linux Namespaces**: PID, mount, network, IPC, UTS isolation
- **cgroups v2**: Resource limits (CPU, memory, I/O)
- **Capability Dropping**: Removes unnecessary Linux capabilities
- **Read-Only Root**: Sandbox filesystem is read-only

### Layer 8: Cryptography (`crypto-guard` + `fortress_crypto.py`)
- **Dual-Cipher Encryption**: AES-256-GCM + ChaCha20-Poly1305
- **Argon2id Key Derivation**: Memory-hard password hashing
- **Ed25519 Digital Signatures**: Fast, secure signing
- **Hardware-Backed Storage**: TPM/YubiKey integration
- **Secure Random**: CSPRNG with 256+ bits entropy
- **Constant-Time Operations**: Prevents timing side-channels

### Layer 9: Audit & Recovery (`audit.py` + `fortress_recovery.py`)
- **Immutable Audit Logs**: SQLite with tamper-resistant timestamps
- **Action Reversibility**: Every action stores undo data where possible
- **Secure Backups**: Encrypted backups of critical data
- **Disaster Recovery**: Automated recovery procedures

### Layer 10: Consent Engine (`consent.py`)
- **Per-Data-Type Consent**: Separate approval for screen, clipboard, files, etc.
- **Explicit Approval**: Default-deny for all cloud processing
- **Consent Revocation**: Users can revoke consent at any time
- **Audit Trail**: All consent decisions are logged

---

## 4. Cryptographic Primitives

NOVA OS uses the `crypto-guard` module for all cryptographic operations. This is a purpose-built library designed for defense-in-depth.

### Dual-Cipher Encryption

Every sensitive payload is encrypted with **two layers** of authenticated encryption:

```
Plaintext
    ↓
[ AES-256-GCM ]  ← Inner layer (hardware-accelerated via AES-NI)
    ↓
[ ChaCha20-Poly1305 ]  ← Outer layer (quantum-resistant stream cipher)
    ↓
[ HMAC-SHA256 ]  ← Payload integrity verification
    ↓
EncryptedPayload (serialized)
```

**Why dual-cipher?**
- **Defense if either cipher is broken**: If AES is compromised, ChaCha20 still protects. If ChaCha20 is compromised, AES still protects.
- **Quantum resistance**: ChaCha20 is believed to be resistant to known quantum attacks.
- **Hardware acceleration**: AES-NI provides near-zero overhead on modern CPUs.

### Key Derivation

```
Master Key (32 bytes)
    ↓
[ HKDF-SHA256 ]  ← With domain-specific info strings
    ↓
├─ Inner Key (AES-256-GCM)
├─ Outer Key (ChaCha20-Poly1305)
└─ HMAC Key (SHA-256)
```

### Password Hashing

Default: **Argon2id** (OWASP 2023 recommended)
- Time cost: 3 iterations
- Memory cost: 64 MiB
- Parallelism: 4 lanes
- Hash length: 32 bytes

FIPS Fallback: **PBKDF2-SHA256**
- Iterations: 600,000

### Digital Signatures

**Ed25519** for all signing operations:
- Manifest signature verification (self-upgrades)
- Utility signing (nova-utility)
- Audit log integrity

### Secure Memory

- **SecureBuffer**: Cache-line-aligned (64-byte) memory for keys
- **Multi-Pass Zeroization**: `0x00` → `0xFF` → `0x00` pattern to prevent remanence
- **Automatic Cleanup**: Context managers ensure keys are wiped after use

---

## 5. Self-Upgrade Security

The self-upgrade system is designed with a **zero-trust** model for updates.

### Update Lifecycle

```
1. FETCH manifest from HTTPS URL
   ↓  [Verify Ed25519 signature]
2. CHECK version compatibility + consent requirements
   ↓  [User approval if needed]
3. DOWNLOAD packages with streaming hash verification
   ↓  [SHA-256 verification per chunk]
4. SNAPSHOT current system (atomic)
   ↓  [rsync/btrfs/zfs snapshot]
5. STAGE installation to temp directory
   ↓  [Atomic rename on same filesystem]
6. VERIFY health (all services responsive)
   ↓  [HealthChecker validates core services]
7. COMMIT or ROLLBACK
   ↓  [Auto-rollback if health checks fail]
```

### Security Controls

| Control | Implementation |
|---|---|
| **Manifest Signing** | Ed25519 signatures from trusted keys |
| **Trust Anchor Store** | `~/.nova/trust/` — user-managed trusted keys |
| **Expiration** | Manifests include expiry timestamps; expired manifests are rejected |
| **Hash Verification** | SHA-256 of every package verified during download |
| **Atomic Snapshots** | Pre-update snapshot enables instant rollback |
| **Health Verification** | Post-update checks ensure all services are healthy |
| **Consent Requirements** | Critical/security/major updates require explicit user consent |
| **Immutable Audit** | Every upgrade action is logged with signature details |

---

## 6. Audit & Logging

### Audit Log Schema

All NOVA OS components write to a unified audit log:

```sql
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    timestamp TEXT NOT NULL,      -- ISO 8601 with timezone
    intent TEXT NOT NULL,         -- Human-readable action description
    action_type TEXT NOT NULL,    -- Categorized action type
    details TEXT,                 -- JSON-encoded details
    reversible INTEGER,           -- 0 or 1
    undo_data TEXT,               -- JSON-encoded undo information
    user_id TEXT                  -- Actor identifier
);
```

### Components with Audit Logging

| Component | What is Logged |
|---|---|
| **nova-core** | All intents, actions, model routing decisions |
| **security-fortress** | All security checks, violations, scans |
| **self-upgrade** | Manifest fetches, downloads, snapshots, commits, rollbacks |
| **nova-performance** | All optimization actions, thermal events, service restarts |
| **nova-utility** | All generations, validations, sandbox tests |
| **integration-manager** | All CRUD operations on integration configs |
| **crypto-guard** | Key rotations, encryption/decryption events (metadata only) |

### Audit Log Protection

- **Immutable Storage**: Append-only SQLite database
- **Tamper-Resistant Timestamps**: Signed or sequenced timestamps
- **Retention Policy**: Configurable (default 365 days)
- **Export**: Signed export format for external SIEM integration

---

## 7. Consent & Privacy

### Default-Deny Privacy Model

NOVA OS operates on a **local-first, default-deny** privacy model:

| Data Type | Default | Can Cloud Process |
|---|---|---|
| Screen content | Local only | Requires explicit consent |
| Clipboard | Local only | Requires explicit consent |
| Files | Local only | Requires explicit consent |
| Calendar | Local only | Requires explicit consent |
| Contacts | Local only | Requires explicit consent |
| Voice audio | Local only | Never sent to cloud |
| Conversation history | Local only | Requires explicit consent |

### Consent API

```python
from nova_core.security.consent import ConsentManager, DataType

consent = ConsentManager()
allowed = consent.can_send_to_cloud(DataType.SCREEN_CONTENT)
# Returns False unless user has explicitly granted consent
```

### Encrypted Context Store

All persistent user data is stored encrypted:
- **World Model** (SQLite): AES-256-GCM encrypted at rest
- **Vector Memory** (ChromaDB): Encrypted embeddings
- **Screenshots**: Never stored by default; ephemeral only
- **Audit Logs**: Tamper-resistant, local only

---

## 8. Hardening Guide

### System-Level Hardening

```bash
# 1. Enable full-disk encryption during Ubuntu install (LUKS)

# 2. Disable SSH root login
sudo sed -i 's/#PermitRootLogin prohibit-password/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl restart sshd

# 3. Enable UFW firewall
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp   # SSH
sudo ufw enable

# 4. Enable AppArmor or SELinux
sudo aa-enforce /etc/apparmor.d/*

# 5. Configure automatic security updates
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades
```

### NOVA OS-Specific Hardening

```bash
# 1. Review and customize security policy
cp config/nova.toml ~/.config/nova/nova.toml
# Edit [security] section

# 2. Generate a strong master key for crypto-guard
python3 -c "from crypto_guard import CipherSuite; import base64; k = CipherSuite.generate_master_key(); print(base64.b64encode(k).decode())"
# Store in NOVA_CRYPTO_MASTER_KEY environment variable

# 3. Enable TPM-backed key vault (if available)
# Edit [crypto.key_vault] type = "tpm"

# 4. Set up Ed25519 trust anchors for updates
mkdir -p ~/.nova/trust
# Place authorized public keys in ~/.nova/trust/

# 5. Enable strict sandbox mode
# Edit [security.fortress] sandbox_enabled = true

# 6. Review integration secrets
python3 -c "from nova_integration import ConfigManager; m = ConfigManager(); print(m.verify_integrity())"

# 7. Run a full security scan
python3 -c "
import asyncio
from nova_core.security import SecurityFortress
async def main():
    f = SecurityFortress()
    report = await f.full_system_scan()
    print(report)
asyncio.run(main())
"
```

### Service Hardening (systemd)

All NOVA services include systemd security hardening:

```ini
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictRealtime=true
RestrictNamespaces=true
LockPersonality=true
MemoryDenyWriteExecute=true
SystemCallFilter=@system-service
```

---

## 9. Incident Response

### Detecting a Security Incident

Signs of compromise:
- Unexpected network connections (check `ss -tulpn`)
- Modified critical files (integrity monitor alerts)
- Failed authentication attempts (audit log review)
- Anomalous resource usage (performance monitor)
- Unknown processes (OS awareness process monitor)

### Response Playbook

```bash
# Step 1: Isolate
sudo ufw default deny outgoing  # Block all outbound traffic

# Step 2: Preserve Evidence
sudo cp -r ~/.nova/logs /tmp/nova-evidence-$(date +%s)

# Step 3: Check Audit Logs
sqlite3 ~/.nova/audit.db "SELECT * FROM audit_log WHERE timestamp > datetime('now', '-1 hour');"

# Step 4: Run Security Scan
python3 -c "
import asyncio
from nova_core.security import SecurityFortress
async def main():
    f = SecurityFortress()
    await f.initialize()
    report = await f.full_system_scan()
    print(report)
    await f.shutdown()
asyncio.run(main())
"

# Step 5: Rollback if needed (self-upgrade snapshot)
python3 -c "
import asyncio
from nova_core.upgrade import UpgradeManager
async def main():
    m = UpgradeManager()
    snapshots = m.list_snapshots()
    for s in snapshots:
        print(f'{s.snapshot_id}: {s.created_at}')
asyncio.run(main())
"

# Step 6: Rotate compromised keys
python3 -c "from nova_integration import ConfigManager; m = ConfigManager(); m.rotate_encryption_key()"

# Step 7: Re-enable services after verification
sudo ufw default allow outgoing
```

---

## 10. Security Checklist

### Pre-Deployment

- [ ] Full-disk encryption enabled (LUKS)
- [ ] Strong master key generated for crypto-guard
- [ ] TPM/YubiKey configured for key vault (if available)
- [ ] Ed25519 trust anchors set up for updates
- [ ] Security policy reviewed and customized
- [ ] Firewall enabled (UFW)
- [ ] SSH root login disabled
- [ ] Automatic security updates configured
- [ ] All NOVA services tested with `make test`
- [ ] Security scan run: `python3 -m nova_core.security.fortress_core`

### Ongoing

- [ ] Review audit logs weekly
- [ ] Verify integrity baseline monthly
- [ ] Check for unauthorized integrations
- [ ] Review consent settings after major updates
- [ ] Rotate encryption keys every 90 days
- [ ] Update trust anchors when team changes
- [ ] Run full security scan after any suspicious activity
- [ ] Maintain offline backup of audit logs

---

## Reporting Security Issues

If you discover a security vulnerability in NOVA OS, please report it responsibly:

1. **Do not** open a public issue
2. Email **security@arrnaya.com** with details
3. Include steps to reproduce and potential impact
4. Allow 90 days for disclosure before public discussion

We are committed to addressing security issues promptly and transparently.

---

> *Security is not a product, but a process. NOVA OS is designed to be secure by default, hardened by design, and transparent in operation.*
