"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, ci, secrets-scan, subprocess]
owner: engine-team
status: active
--- /L9_META ---

GGSHIELD_IMAGE is allowlisted before it reaches `docker run` argv (CEG #642).

The nightly scan flagged dangerous-subprocess-use-tainted-env-args at the
`docker run` in tools/scanner_outcomes.py: the image name comes from the
environment. The call already passes an argument list (no shell), but a value
beginning with `-` would still be read by docker as its own option. Only a
digest-pinned gitguardian/ggshield image may reach argv; anything else is
refused and docker never starts.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tools import scanner_outcomes as so

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "scanner_outcomes.py"
PINNED = "gitguardian/ggshield:v1.53.0@sha256:" + "a" * 64

HOSTILE = [
    "--privileged",
    "-v /:/host alpine",
    "--entrypoint=sh",
    "gitguardian/ggshield:v1.53.0 --privileged",
    "gitguardian/ggshield:latest",
    "gitguardian/ggshield:v1.53.0",
    "alpine@sha256:" + "a" * 64,
    "evil.example/gitguardian/ggshield:v1.53.0@sha256:" + "a" * 64,
    PINNED + "\n--privileged",
    "gitguardian/ggshield:v1.53.0@sha256:" + "A" * 64,
    "gitguardian/ggshield:v1.53.0@sha256:" + "a" * 63,
]


def test_the_workflow_image_is_admitted() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci-quality.yml").read_text())
    images = [
        step["env"]["GGSHIELD_IMAGE"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if "GGSHIELD_IMAGE" in (step.get("env") or {})
    ]
    assert images, "ci-quality.yml no longer sets GGSHIELD_IMAGE"
    for image in images:
        assert so.ggshield_image_defect(image) is None, image


def test_a_pinned_image_reaches_argv_as_one_positional_argument(tmp_path: Path) -> None:
    argv = so.gitguardian_docker_argv(PINNED, tmp_path)
    assert argv.count(PINNED) == 1
    assert argv[argv.index(PINNED) + 1 :] == ["secret", "scan", "ci", "--json"]


@pytest.mark.parametrize("image", HOSTILE)
def test_a_hostile_image_is_refused_before_argv_is_built(image: str, tmp_path: Path) -> None:
    assert so.ggshield_image_defect(image) is not None
    with pytest.raises(ValueError, match="not a digest-pinned ggshield image"):
        so.gitguardian_docker_argv(image, tmp_path)


def test_an_empty_image_is_refused() -> None:
    assert so.ggshield_image_defect("") == "GGSHIELD_IMAGE is not set; the workflow must name the pinned image"


@pytest.mark.parametrize("image", HOSTILE[:3])
def test_the_entry_point_refuses_a_hostile_env_value_and_never_starts_docker(image: str, tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    started = tmp_path / "docker.started"
    docker = bin_dir / "docker"
    docker.write_text(f'#!/bin/sh\ntouch "{started}"\nexit 0\n')
    docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "GGSHIELD_IMAGE": image,
        "GITGUARDIAN_API_KEY": "stand-in-key",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "CI": "true",
        "GITHUB_ACTIONS": "true",
    }
    completed = subprocess.run(  # noqa: S603 -- fixed repository-owned script and interpreter
        [sys.executable, str(TOOL), "gitguardian-scan"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "not a digest-pinned ggshield image" in completed.stdout + completed.stderr
    assert not started.exists(), "docker ran with a hostile GGSHIELD_IMAGE"
