"""OS awareness router — exposes system state via REST endpoints.

Provides read-only endpoints for querying resource usage, process state,
security posture, and hardware health. All endpoints return sanitized,
immutable snapshot data.
"""

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/os/resources")
async def get_resources(request: Request) -> dict:
    """Get current system resource snapshot.

    Returns CPU, memory, disk, network, and GPU metrics.
    """
    snapshot = request.app.state.os_awareness.latest_snapshot.resources
    return {
        "uptime_seconds": snapshot.uptime_seconds,
        "cpu": {
            "percent": snapshot.cpu.percent,
            "per_core": snapshot.cpu.per_core,
            "load_average": {
                "1m": snapshot.cpu.load_average_1m,
                "5m": snapshot.cpu.load_average_5m,
                "15m": snapshot.cpu.load_average_15m,
            },
        },
        "memory": {
            "total_mb": snapshot.memory.total_mb,
            "available_mb": snapshot.memory.available_mb,
            "used_mb": snapshot.memory.used_mb,
            "percent": snapshot.memory.percent,
            "swap_total_mb": snapshot.memory.swap_total_mb,
            "swap_used_mb": snapshot.memory.swap_used_mb,
        },
        "disks": [
            {
                "mount": d.mount,
                "filesystem": d.filesystem,
                "total_gb": d.total_gb,
                "used_gb": d.used_gb,
                "free_gb": d.free_gb,
                "percent": d.percent,
            }
            for d in snapshot.disks
        ],
        "networks": [
            {
                "interface": n.interface,
                "rx_mb": n.rx_mb,
                "tx_mb": n.tx_mb,
                "rx_errors": n.rx_errors,
                "tx_errors": n.tx_errors,
            }
            for n in snapshot.networks
        ],
        "gpus": [
            {
                "index": g.index,
                "name": g.name,
                "temperature_c": g.temperature_c,
                "power_draw_w": g.power_draw_w,
                "power_limit_w": g.power_limit_w,
                "memory_used_mb": g.memory_used_mb,
                "memory_total_mb": g.memory_total_mb,
                "utilization_percent": g.utilization_percent,
                "driver_version": g.driver_version,
            }
            for g in snapshot.gpus
        ],
        "timestamp": snapshot.timestamp_iso,
    }


@router.get("/os/processes")
async def get_processes(request: Request) -> dict:
    """Get current process and service snapshot.

    Returns NOVA service statuses and top resource-consuming processes.
    """
    snapshot = request.app.state.os_awareness.latest_snapshot.processes
    return {
        "total_processes": snapshot.total_processes,
        "zombie_count": snapshot.zombie_count,
        "nova_services": [
            {
                "name": s.name,
                "state": s.state.value,
                "sub_state": s.sub_state,
                "enabled": s.enabled,
                "uptime_seconds": s.uptime_seconds,
                "pid": s.pid,
                "memory_mb": s.memory_mb,
            }
            for s in snapshot.nova_services
        ],
        "top_cpu_processes": [
            {
                "pid": p.pid,
                "name": p.name,
                "user": p.user,
                "cpu_percent": p.cpu_percent,
                "memory_mb": p.memory_mb,
            }
            for p in snapshot.top_cpu_processes[:10]
        ],
        "top_memory_processes": [
            {
                "pid": p.pid,
                "name": p.name,
                "user": p.user,
                "cpu_percent": p.cpu_percent,
                "memory_mb": p.memory_mb,
            }
            for p in snapshot.top_memory_processes[:10]
        ],
        "timestamp": snapshot.timestamp_iso,
    }


@router.get("/os/security")
async def get_security(request: Request) -> dict:
    """Get current security posture snapshot.

    Returns firewall status, MAC state, failed logins, SSH config, and
    kernel hardening parameters.
    """
    snapshot = request.app.state.os_awareness.latest_snapshot.security
    return {
        "firewall": {
            "state": snapshot.firewall.state.value,
            "backend": snapshot.firewall.backend,
            "default_incoming": snapshot.firewall.default_incoming,
            "default_outgoing": snapshot.firewall.default_outgoing,
            "rule_count": snapshot.firewall.rule_count,
        },
        "mac": {
            "state": snapshot.mac_state.value,
            "type": snapshot.mac_type,
        },
        "failed_logins": [
            {
                "service": f.service,
                "user": f.user,
                "source_ip": f.source_ip,
            }
            for f in snapshot.failed_logins[:10]
        ],
        "failed_login_count": snapshot.failed_login_count,
        "kernel_hardening": {
            "ptr_restrict": snapshot.kernel_ptr_restrict,
            "kptr_restrict": snapshot.kernel_kptr_restrict,
            "dmesg_restrict": snapshot.kernel_dmesg_restrict,
            "aslr_enabled": snapshot.aslr_enabled,
        },
        "ssh": {
            "root_login_permitted": snapshot.ssh_root_login,
            "password_auth_enabled": snapshot.ssh_password_auth,
        },
        "pending_updates": snapshot.pending_updates,
        "timestamp": snapshot.timestamp_iso,
    }


@router.get("/os/hardware")
async def get_hardware(request: Request) -> dict:
    """Get current hardware health snapshot.

    Returns CPU/GPU temperatures, fan speeds, voltages, and overall health.
    """
    snapshot = request.app.state.os_awareness.latest_snapshot.hardware
    return {
        "cpu": {
            "package_temp_c": snapshot.cpu.package_temp_c,
            "core_temps_c": snapshot.cpu.core_temps_c,
            "throttled": snapshot.cpu.throttled,
        },
        "gpus": [
            {
                "temperature_c": g.temperature_c,
                "power_draw_w": g.power_draw_w,
                "fan_speed_percent": g.fan_speed_percent,
            }
            for g in snapshot.gpus
        ],
        "fans": [
            {"name": f.name, "value": f.value, "unit": f.unit}
            for f in snapshot.fans
        ],
        "voltages": [
            {"name": v.name, "value": v.value, "unit": v.unit}
            for v in snapshot.voltages
        ],
        "overall_healthy": snapshot.overall_healthy,
        "timestamp": snapshot.timestamp_iso,
    }


@router.get("/os/state")
async def get_os_state(request: Request) -> dict:
    """Get the complete OS awareness summary.

    Returns a human-readable summary plus pointers to detailed endpoints.
    This is the primary endpoint for LLM context injection.
    """
    snapshot = request.app.state.os_awareness.latest_snapshot
    return {
        "summary": snapshot.summary,
        "resources_timestamp": snapshot.resources.timestamp_iso,
        "processes_timestamp": snapshot.processes.timestamp_iso,
        "security_timestamp": snapshot.security.timestamp_iso,
        "hardware_timestamp": snapshot.hardware.timestamp_iso,
        "detail_endpoints": {
            "resources": "/os/resources",
            "processes": "/os/processes",
            "security": "/os/security",
            "hardware": "/os/hardware",
        },
    }
