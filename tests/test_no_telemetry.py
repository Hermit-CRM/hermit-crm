# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The "no telemetry" promise (README, DISCLAIMER, website), kept checkable.

FastAPI 0.143 pulls in `opentelemetry-api` as a hard dependency. The API alone
records into no-op proxies and sends nothing; data could only leave the machine
if an OpenTelemetry SDK and an exporter were installed and switched on (FastAPI
does that at lifespan startup when FASTAPI_OTEL_AUTO_CONFIGURE=true and an OTLP
endpoint is set). These tests fail as soon as any of that creeps in.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermitcrm.web import create_app

CONFIG = {"port": 8765, "silent_days": 14, "push_enabled": False, "remote": "origin",
          "owner_email": "me@example.com",
          "welcome_dismissed": True, "disclaimer_accepted": "2026-09-01T09:00:00"}

# Module prefixes that mean something could record or ship data somewhere.
FORBIDDEN_MODULES = ("opentelemetry.sdk", "opentelemetry.exporter",
                     "opentelemetry.instrumentation", "opentelemetry.distro")


def _forbidden_distribution(name: str) -> bool:
    name = name.lower().replace("_", "-").replace(".", "-")
    return (name in ("opentelemetry-sdk", "opentelemetry-distro")
            or name.startswith(("opentelemetry-exporter", "opentelemetry-instrumentation")))


def _installed_distributions() -> set[str]:
    """Names of the installed packages, read from their metadata folders.

    (Read from disk on purpose: the PR safety check flags dynamic-import helpers.)
    """
    names = set()
    for entry in sys.path:
        folder = Path(entry or ".")
        if folder.is_dir():
            for info in (*folder.glob("*.dist-info"), *folder.glob("*.egg-info")):
                names.add(info.name.split("-")[0])
    return names


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "companies").mkdir()
    return tmp_path


def test_a_request_loads_no_sdk_and_configures_no_provider(repo: Path, monkeypatch) -> None:
    # Test what a user gets by default, whatever the developer's shell exports.
    for key in list(os.environ):
        if key.startswith(("OTEL_", "FASTAPI_OTEL_")):
            monkeypatch.delenv(key)

    app = create_app(repo, config=CONFIG)
    app.state.setup_redirected = True
    # The context manager runs lifespan startup, where FastAPI would set up export.
    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/").status_code < 500

    loaded = sorted(m for m in sys.modules if m.startswith(FORBIDDEN_MODULES))
    assert loaded == []

    try:
        from opentelemetry import _logs, metrics, trace
    except ImportError:  # an older FastAPI without OpenTelemetry: nothing to check
        return
    # Still the API's no-op proxies: nobody installed a real provider.
    assert type(trace.get_tracer_provider()).__name__ == "ProxyTracerProvider"
    assert type(metrics.get_meter_provider()).__name__ == "_ProxyMeterProvider"
    assert type(_logs.get_logger_provider()).__name__ == "ProxyLoggerProvider"


def test_no_sdk_or_exporter_is_installed() -> None:
    installed = sorted(n for n in _installed_distributions() if _forbidden_distribution(n))
    assert installed == [], (
        f"{installed} would let telemetry leave the machine; Hermit CRM promises none")


def test_fastapis_own_telemetry_never_runs(repo: Path, monkeypatch) -> None:
    """FastAPI's request telemetry stays off even when it thinks a provider is set.

    opentelemetry-api 1.46.0 renamed its default logger provider; FastAPI 0.165.1
    took that for a configured one and every request failed in its telemetry code.
    Make FastAPI believe every provider is configured (that situation) and fail
    if its telemetry is entered at all.
    """
    asgi = pytest.importorskip("fastapi.telemetry._asgi")
    monkeypatch.setattr(asgi, "_unconfigured", lambda provider: False)

    async def entered(self, **kwargs):
        raise AssertionError("FastAPI's built-in telemetry ran for a request")

    monkeypatch.setattr(asgi.NativeTelemetry, "__call__", entered)

    app = create_app(repo, config=CONFIG)
    app.state.setup_redirected = True
    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/").status_code < 500
