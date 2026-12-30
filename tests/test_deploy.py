"""把上線規則寫成測試：CI 每次都檢查，不靠人記得。"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
CI = ROOT / ".github/workflows/ci.yml"
COMPOSE = ROOT / "compose.yaml"

# app 是一次性 CLI（跑 Demo 題目後結束），健康檢查對它沒有意義。
ONE_SHOT_SERVICES = {"app"}


def _load_compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_actions_pinned_to_sha():
    flow = CI.read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", flow)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses


def test_ci_has_ruff_step():
    assert "ruff check" in CI.read_text(encoding="utf-8")


def test_ci_has_trivy_security_job():
    ci = yaml.safe_load(CI.read_text(encoding="utf-8"))
    security = ci["jobs"]["security"]
    steps = security["steps"]
    build = next(s for s in steps if "build-push-action" in s.get("uses", ""))
    assert build["with"]["load"] is True
    assert build["with"].get("push") is False
    trivy = next(s for s in steps if "trivy-action" in s.get("uses", ""))
    assert trivy["with"]["image-ref"] == build["with"]["tags"]
    assert trivy["with"]["severity"] == "CRITICAL"
    assert trivy["with"]["ignore-unfixed"] is True
    assert str(trivy["with"]["exit-code"]) == "1"


def test_compose_services_have_healthcheck():
    compose = _load_compose()
    for name, svc in compose["services"].items():
        if name in ONE_SHOT_SERVICES:
            continue
        assert "healthcheck" in svc, name


def test_compose_services_have_limits_and_logs():
    compose = _load_compose()
    for name, svc in compose["services"].items():
        limits = svc["deploy"]["resources"]["limits"]
        assert limits["memory"], name
        assert limits["cpus"], name
        options = svc["logging"]["options"]
        assert options["max-size"] == "10m", name
        assert options["max-file"] == "3", name


def test_no_plaintext_secrets():
    for path in (CI, COMPOSE):
        text = path.read_text(encoding="utf-8")
        # 金鑰只能用 ${VAR:-} 這種變數形式，不能寫死值。
        assert not re.search(r"LLM_API_KEY=[^$\s\"']", text), path
        assert not re.search(r"(?i)password:\s*[\"']?[^$\s\"']", text), path
        assert not re.search(r"sk-[A-Za-z0-9]{16,}", text), path
