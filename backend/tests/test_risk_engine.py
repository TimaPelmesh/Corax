import json
from datetime import datetime, timedelta, timezone

from starlette.testclient import TestClient

from app.models import Computer, DiskVolume
from app.risk_engine import antivirus_posture, canonical_rule, evaluate_computer, group_problem_findings


def _computer(**overrides) -> Computer:
    values = {
        "id": 7,
        "hostname": "WS-RISK-07",
        "os_name": "Windows 11 Pro",
        "last_report_at": datetime.now(timezone.utc),
        "memory_used_percent": 40,
        "raw_payload": json.dumps(
            {
                "extended": {
                    "antivirus": [{"display_name": "Microsoft Defender"}],
                    "bitlocker": [{"mount_point": "C:", "protected": True}],
                    "tpm": {"present": True, "enabled": True},
                    "physical_disks": [{"friendly_name": "NVMe", "health_status": "0"}],
                    "modules_result": {
                        "antivirus": {"status": "ok"},
                        "bitlocker": {"status": "ok"},
                    },
                }
            }
        ),
    }
    values.update(overrides)
    return Computer(**values)


def test_ssd_wear_is_a_reading_not_a_disk_action():
    quiet = evaluate_computer(
        _computer(
            raw_payload=json.dumps(
                {
                    "extended": {
                        "antivirus": [{"display_name": "Microsoft Defender"}],
                        "bitlocker": [{"mount_point": "C:", "protected": True}],
                        "tpm": {"present": True, "enabled": True},
                        "physical_disks": [
                            {"friendly_name": "Samsung SSD", "health_status": "Healthy", "wear_percent": 4}
                        ],
                        "modules_result": {
                            "antivirus": {"status": "ok"},
                            "bitlocker": {"status": "ok"},
                        },
                    }
                }
            )
        ),
        volumes=[DiskVolume(id=1, computer_id=7, mount="C:", used_percent=45)],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    assert quiet == []
    worn = evaluate_computer(
        _computer(
            raw_payload=json.dumps(
                {
                    "extended": {
                        "antivirus": [{"display_name": "Microsoft Defender"}],
                        "bitlocker": [{"mount_point": "C:", "protected": True}],
                        "tpm": {"present": True, "enabled": True},
                        "physical_disks": [
                            {"friendly_name": "Samsung SSD", "health_status": "Healthy", "wear_percent": 96}
                        ],
                        "modules_result": {
                            "antivirus": {"status": "ok"},
                            "bitlocker": {"status": "ok"},
                        },
                    }
                }
            )
        ),
        volumes=[DiskVolume(id=1, computer_id=7, mount="C:", used_percent=45)],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    assert [item.rule for item in worn] == ["disk-wear"]
    assert worn[0].severity == "high"
    caution = evaluate_computer(
        _computer(
            raw_payload=json.dumps(
                {
                    "extended": {
                        "antivirus": [{"display_name": "Microsoft Defender"}],
                        "bitlocker": [{"mount_point": "C:", "protected": True}],
                        "tpm": {"present": True, "enabled": True},
                        "physical_disks": [
                            {"friendly_name": "Samsung SSD", "health_status": "caution", "wear_percent": 4}
                        ],
                        "modules_result": {
                            "antivirus": {"status": "ok"},
                            "bitlocker": {"status": "ok"},
                        },
                    }
                }
            )
        ),
        volumes=[DiskVolume(id=1, computer_id=7, mount="C:", used_percent=45)],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    assert [item.rule for item in caution] == ["physical-disk-caution"]
    good = evaluate_computer(
        _computer(
            raw_payload=json.dumps(
                {
                    "extended": {
                        "antivirus": [{"display_name": "Microsoft Defender"}],
                        "bitlocker": [{"mount_point": "C:", "protected": True}],
                        "tpm": {"present": True, "enabled": True},
                        "physical_disks": [
                            {"friendly_name": "Samsung SSD", "health_status": "good", "health_percent": 98}
                        ],
                        "modules_result": {
                            "antivirus": {"status": "ok"},
                            "bitlocker": {"status": "ok"},
                        },
                    }
                }
            )
        ),
        volumes=[DiskVolume(id=1, computer_id=7, mount="C:", used_percent=45)],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    assert good == []


def test_healthy_computer_has_no_findings():
    findings = evaluate_computer(
        _computer(),
        volumes=[DiskVolume(id=1, computer_id=7, mount="C:", used_percent=45)],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    assert findings == []


def test_security_and_capacity_rules_are_deterministic():
    computer = _computer(
        os_name="Windows 10 Pro",
        memory_used_percent=97,
        raw_payload=json.dumps(
            {
                "extended": {
                    "antivirus": [],
                    "bitlocker": [{"mount_point": "C:", "protected": False}],
                    "tpm": {"present": False},
                    "modules_result": {
                        "antivirus": {"status": "degraded"},
                        "bitlocker": {"status": "ok"},
                    },
                }
            }
        ),
    )
    findings = evaluate_computer(
        computer,
        volumes=[DiskVolume(id=2, computer_id=7, mount="C:", used_percent=96)],
        overdue_tickets=2,
        now=datetime.now(timezone.utc),
    )
    ids = {item.id for item in findings}
    assert "7:os-eol-win10" in ids
    assert "7:antivirus-missing" in ids
    assert "7:bitlocker-system" in ids
    assert "7:tpm-missing" in ids
    assert "7:volume-critical-2" in ids
    assert "7:memory-pressure" in ids
    assert "7:tickets-overdue" in ids
    volume = next(item for item in findings if item.id == "7:volume-critical-2")
    assert volume.rule == "volume-critical"
    assert canonical_rule("volume-warning-9") == "volume-warning"


def test_group_problem_findings_sorts_by_problem_not_pc():
    from app.risk_engine import _finding
    from app.risk_schemas import RiskComputer

    pc_a = _computer(id=1, hostname="AAA")
    pc_b = _computer(id=2, hostname="BBB")
    findings = [
        _finding(
            computer=pc_a,
            rule="antivirus-outdated",
            category="security",
            severity="high",
            score=18,
            title="Антивирусные базы требуют обновления",
            description="устарели",
            recommendation="обновить",
        ),
        _finding(
            computer=pc_b,
            rule="antivirus-outdated",
            category="security",
            severity="high",
            score=18,
            title="Антивирусные базы требуют обновления",
            description="устарели",
            recommendation="обновить",
        ),
        _finding(
            computer=pc_a,
            rule="pending-reboot",
            category="operations",
            severity="medium",
            score=8,
            title="Для завершения обслуживания нужна перезагрузка",
            description="reboot",
            recommendation="reboot",
        ),
    ]
    groups = group_problem_findings(
        findings,
        {
            1: RiskComputer(
                id=1,
                hostname="AAA",
                risk_score=26,
                level="medium",
                antivirus_status="attention",
                finding_count=2,
            ),
            2: RiskComputer(
                id=2,
                hostname="BBB",
                risk_score=18,
                level="medium",
                antivirus_status="attention",
                finding_count=1,
            ),
        },
    )
    assert [item.rule for item in groups] == ["antivirus-outdated", "pending-reboot"]
    outdated = groups[0]
    assert outdated.affected_computers == 2
    assert {pc.hostname for pc in outdated.computers} == {"AAA", "BBB"}
    assert outdated.finding_id == "rule:antivirus-outdated"



def test_skipped_antivirus_does_not_create_false_alarm():
    computer = _computer(
        raw_payload=json.dumps(
            {
                "extended": {
                    "antivirus": [],
                    "modules_result": {"antivirus": {"status": "skipped"}},
                }
            }
        ),
        last_report_at=datetime.now(timezone.utc) - timedelta(days=8),
    )
    findings = evaluate_computer(
        computer,
        volumes=[],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    ids = {item.id for item in findings}
    assert "7:antivirus-missing" not in ids
    assert "7:agent-stale" in ids


def test_powershell_bitlocker_status_on_is_treated_as_protected():
    computer = _computer(
        raw_payload=json.dumps(
            {
                "extended": {
                    "bitlocker": [{"mount_point": "C:", "protection_status": "On"}],
                    "secure_boot_enabled": False,
                    "pending_reboot": True,
                    "modules_result": {"bitlocker": {"status": "ok"}},
                }
            }
        )
    )
    findings = evaluate_computer(
        computer,
        volumes=[],
        overdue_tickets=0,
        now=datetime.now(timezone.utc),
    )
    ids = {item.id for item in findings}
    assert "7:bitlocker-system" not in ids
    assert "7:secure-boot-disabled" in ids
    assert "7:pending-reboot" in ids


def test_antivirus_posture_decodes_security_center_and_software_fallback():
    active = _computer(
        raw_payload=json.dumps(
            {
                "extended": {
                    "antivirus": [
                        {"display_name": "Microsoft Defender", "product_state": "397568"}
                    ],
                    "modules_result": {"antivirus": {"status": "ok"}},
                }
            }
        )
    )
    disabled = _computer(
        raw_payload=json.dumps(
            {
                "extended": {
                    "antivirus": [
                        {"display_name": "Microsoft Defender", "product_state": "393472"}
                    ],
                    "modules_result": {"antivirus": {"status": "ok"}},
                }
            }
        )
    )
    unknown = _computer(raw_payload=json.dumps({"extended": {"modules_result": {}}}))

    assert antivirus_posture(active) == ("protected", "security-center")
    assert antivirus_posture(disabled) == ("attention", "disabled")
    assert antivirus_posture(unknown, security_software=["Dr.Web Security Space"]) == (
        "protected",
        "software-fallback",
    )
    assert antivirus_posture(unknown) == ("unknown", "not-collected")


def test_risk_overview_requires_authentication(client: TestClient):
    client.cookies.clear()
    response = client.get("/api/v1/risks/overview")
    assert response.status_code == 401


def test_risk_overview_contract(client: TestClient, auth_headers: dict[str, str]):
    response = client.get("/api/v1/risks/overview", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert 0 <= body["fleet_health_score"] <= 100
    assert body["computers_total"] >= 0
    assert (
        body["antivirus_protected"]
        + body["antivirus_attention"]
        + body["antivirus_unknown"]
        == body["computers_total"]
    )
    assert isinstance(body["categories"], list)
    assert isinstance(body["computers"], list)
    assert isinstance(body["findings"], list)
    assert isinstance(body.get("problem_groups"), list)
    assert "findings_open" in body
    assert "findings_acknowledged" in body
    assert "findings_ignored" in body


def test_risk_history_and_finding_actions(
    client: TestClient,
    auth_headers: dict[str, str],
    agent_headers: dict[str, str],
):
    from helpers import sample_inventory, unique_hostname

    hostname = unique_hostname("risk-hist")
    posted = client.post("/api/v1/agent/inventory", json=sample_inventory(hostname), headers=agent_headers)
    assert posted.status_code == 200, posted.text

    overview = client.get("/api/v1/risks/overview", headers=auth_headers)
    assert overview.status_code == 200, overview.text
    body = overview.json()
    findings = body["findings"]
    assert isinstance(findings, list)

    history = client.get("/api/v1/risks/history", headers=auth_headers)
    assert history.status_code == 200, history.text
    assert isinstance(history.json()["items"], list)
    assert len(history.json()["items"]) >= 1

    target = next((item for item in findings if item.get("hostname") == hostname), None)
    if target is None and findings:
        target = findings[0]
    if target is None:
        return

    finding_id = target["id"]
    acked = client.post(
        "/api/v1/risks/findings/actions",
        headers=auth_headers,
        json={"finding_id": finding_id, "status": "acknowledged"},
    )
    assert acked.status_code == 200, acked.text
    assert acked.json()["status"] == "acknowledged"

    after = client.get("/api/v1/risks/overview", headers=auth_headers)
    assert after.status_code == 200
    after_body = after.json()
    after_finding = next((item for item in after_body["findings"] if item["id"] == finding_id), None)
    assert after_finding is not None
    assert after_finding["status"] == "acknowledged"
    assert int(after_body["findings_acknowledged"]) >= 1
    computer_after = next((item for item in after_body["computers"] if item["id"] == target["computer_id"]), None)
    if computer_after is not None:
        assert all(item["id"] != finding_id for item in computer_after["top_findings"])

    reopened = client.post(
        "/api/v1/risks/findings/actions",
        headers=auth_headers,
        json={"finding_id": finding_id, "status": "open"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "open"


def test_risk_rule_ignore_hides_problem_type(
    client: TestClient,
    auth_headers: dict[str, str],
    agent_headers: dict[str, str],
):
    from helpers import sample_inventory, unique_hostname

    hostname = unique_hostname("risk-rule")
    posted = client.post("/api/v1/agent/inventory", json=sample_inventory(hostname), headers=agent_headers)
    assert posted.status_code == 200, posted.text

    overview = client.get("/api/v1/risks/overview", headers=auth_headers)
    assert overview.status_code == 200, overview.text
    groups = overview.json().get("problem_groups") or []
    target = next((item for item in groups if item.get("status", "open") == "open"), None)
    if target is None:
        return

    ignored = client.post(
        "/api/v1/risks/findings/actions",
        headers=auth_headers,
        json={"finding_id": target["finding_id"], "status": "ignored"},
    )
    assert ignored.status_code == 200, ignored.text
    assert ignored.json()["finding_id"] == target["finding_id"]

    after = client.get("/api/v1/risks/overview", headers=auth_headers)
    assert after.status_code == 200
    after_groups = after.json().get("problem_groups") or []
    same = next((item for item in after_groups if item["rule"] == target["rule"]), None)
    assert same is not None
    assert same["status"] == "ignored"

    reopened = client.post(
        "/api/v1/risks/findings/actions",
        headers=auth_headers,
        json={"finding_id": target["finding_id"], "status": "open"},
    )
    assert reopened.status_code == 200


def test_risk_ai_insights_accepts_json_body(
    client: TestClient,
    auth_headers: dict[str, str],
):
    response = client.post(
        "/api/v1/risks/ai-insights",
        headers=auth_headers,
        json={"response_mode": "fast", "force": True},
    )
    assert response.status_code != 422, response.text


def test_risk_ai_insights_maps_connect_error_to_503(
    client: TestClient,
    auth_headers: dict[str, str],
    monkeypatch,
):
    import httpx

    async def skip_ctx(*_args, **_kwargs):
        return 16384

    async def boom(*_args, **_kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("app.routers.risks.ensure_model_num_ctx", skip_ctx)
    monkeypatch.setattr("app.routers.risks.lm_studio_chat", boom)
    response = client.post(
        "/api/v1/risks/ai-insights",
        headers=auth_headers,
        json={"response_mode": "fast", "force": True, "base_url": "http://127.0.0.1:11434/v1"},
    )
    assert response.status_code == 503, response.text
    assert "Internal server error" not in response.text
