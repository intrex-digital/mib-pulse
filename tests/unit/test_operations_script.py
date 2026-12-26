import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mibpulse.sh"
BASH = os.environ.get("MIBPULSE_TEST_BASH") or shutil.which("bash")

pytestmark = pytest.mark.skipif(
    BASH is None,
    reason="The deployment operations script requires Bash.",
)


def _fixture_repo(
    tmp_path: Path,
    *,
    fail_postgres_dump: bool = False,
    empty_secrets: bool = False,
) -> tuple[Path, dict]:
    root = tmp_path / "repo"
    scripts = root / "scripts"
    secrets = root / "secrets"
    deploy = root / "deploy"
    mock_bin = tmp_path / "bin"
    scripts.mkdir(parents=True)
    secrets.mkdir()
    deploy.mkdir()
    mock_bin.mkdir()
    shutil.copy2(SCRIPT, scripts / "mibpulse.sh")
    (root / ".env").write_text(
        "POSTGRES_DB=mibpulse\nPOSTGRES_USER=postgres\nDB_APP_USER=mibpulse_app\nHTTP_PORT=8080\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_text(
        ".env\nsecrets/\nbackups/\n.mibpulse/\n",
        encoding="utf-8",
    )
    (deploy / "compose.yaml").write_text("name: test\n", encoding="utf-8")
    db_password = "b" * 64
    cache_password = "c" * 64
    durable_password = "d" * 64
    secret_values = {
        "postgres_password": "a" * 64,
        "db_app_password": db_password,
        "django_secret_key": "django-test-key",
        "pgbouncer_userlist": f'"mibpulse_app" "{db_password}"',
        "redis_cache.conf": (
            f"requirepass {cache_password}\nmaxmemory 256mb\n"
            'maxmemory-policy allkeys-lru\nsave ""\nappendonly no\n'
        ),
        "redis_cache_password": cache_password,
        "redis_durable.conf": (
            f"requirepass {durable_password}\nmaxmemory 1gb\n"
            "maxmemory-policy noeviction\nappendonly yes\nappendfsync everysec\n"
        ),
        "redis_durable_password": durable_password,
        "totp_encryption_key": "test-totp-key",
        "device_credential_encryption_key": "test-device-key",
        "email_host_password": "",
        "telegram_bot_token": "",
    }
    for name, value in ({} if empty_secrets else secret_values).items():
        (secrets / name).write_text(value, encoding="utf-8")

    git = shutil.which("git")
    assert git is not None
    subprocess.run([git, "init", "-q", str(root)], check=True)
    subprocess.run([git, "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(
        [git, "-C", str(root), "config", "user.email", "test@example.test"],
        check=True,
    )
    subprocess.run(
        [
            git,
            "-C",
            str(root),
            "add",
            ".gitignore",
            "deploy/compose.yaml",
            "scripts/mibpulse.sh",
        ],
        check=True,
    )
    subprocess.run(
        [git, "-C", str(root), "commit", "-qm", "initial fixture"],
        check=True,
    )
    (root / "tracked-marker").write_text("new release", encoding="utf-8")
    subprocess.run(
        [git, "-C", str(root), "add", "tracked-marker"],
        check=True,
    )
    subprocess.run(
        [git, "-C", str(root), "commit", "-qm", "second fixture revision"],
        check=True,
    )

    docker_mock = mock_bin / "docker"
    docker_mock.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "${FAKE_DOCKER_LOG:-/dev/null}"
if [[ "${1:-}" != "compose" ]]; then
  if [[ "${1:-}" == "volume" ]]; then
    if [[ "${FAKE_POSTGRES_VOLUME:-0}" == "1" ]]; then
      echo "mibpulse_postgres_data"
    fi
    exit 0
  fi
  exit 2
fi
shift
if [[ " $* " == *" version "* ]]; then
  echo "Docker Compose version v2"
  exit 0
fi
if [[ " $* " == *" ps --all --format "* ]]; then
  for service in backend proxy postgres pgbouncer redis-cache redis-durable poller metric-writer trap-receiver email-worker; do
    printf '%s|running|healthy\\n' "$service"
  done
  exit 0
fi
if [[ " $* " == *" ps --all "* ]]; then
  echo "NAME SERVICE STATUS"
  exit 0
fi
if [[ " $* " == *" up --build --detach "* ]]; then
  exit 0
fi
if [[ " $* " == *" build "* || " $* " == *" run --rm backend python manage.py migrate --noinput "* ]]; then
  if [[ " $* " == *" migrate --noinput "* && "${FAKE_MIGRATE_FAIL:-0}" == "1" ]]; then
    exit 18
  fi
  exit 0
fi
if [[ " $* " == *" up --detach "* ]]; then
  exit 0
fi
if [[ " $* " == *" exec -T postgres sh -ec "* ]]; then
  if [[ "${FAKE_PG_DUMP_FAIL:-0}" == "1" ]]; then
    exit 18
  fi
  printf 'fake postgres archive'
  exit 0
fi
if [[ " $* " == *" exec -T postgres pg_restore --list - "* ]]; then
  archive="$(cat)"
  [[ "$archive" == "fake postgres archive" ]]
  exit
fi
if [[ " $* " == *" INFO persistence "* ]]; then
  printf 'rdb_bgsave_in_progress:0\\nrdb_last_bgsave_status:ok\\n'
  exit 0
fi
if [[ " $* " == *" BGSAVE "* ]]; then
  echo "Background saving started"
  exit 0
fi
if [[ " $* " == *" exec -T redis-durable cat /data/dump.rdb "* ]]; then
  printf 'fake redis rdb'
  exit 0
fi
echo "Unexpected docker invocation: $*" >&2
exit 2
""",
        encoding="utf-8",
    )
    docker_mock.chmod(0o755)
    environment = os.environ.copy()
    environment["PATH"] = f"{mock_bin}{os.pathsep}{environment['PATH']}"
    environment["MIBPULSE_BACKUP_DIR"] = str(tmp_path / "backups")
    environment["FAKE_DOCKER_LOG"] = str(tmp_path / "docker.log")
    curl_mock = mock_bin / "curl"
    curl_mock.write_text(
        "#!/usr/bin/env bash\nexit \"${FAKE_CURL_STATUS:-0}\"\n",
        encoding="utf-8",
    )
    curl_mock.chmod(0o755)
    if fail_postgres_dump:
        environment["FAKE_PG_DUMP_FAIL"] = "1"
    return root, environment


def _run(root: Path, environment: dict, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH or "bash", str(root / "scripts" / "mibpulse.sh"), *arguments],
        cwd=root,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def _add_origin(root: Path, tmp_path: Path) -> tuple[str, str]:
    git = shutil.which("git")
    assert git is not None
    branch = subprocess.check_output(
        [git, "-C", str(root), "branch", "--show-current"],
        text=True,
    ).strip()
    current = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    origin = tmp_path / "origin.git"
    subprocess.run([git, "init", "--bare", "-q", str(origin)], check=True)
    subprocess.run(
        [git, "-C", str(root), "remote", "add", "origin", str(origin)],
        check=True,
    )
    subprocess.run(
        [git, "-C", str(root), "push", "-q", "-u", "origin", branch],
        check=True,
    )
    return branch, current


def test_operations_script_help_and_unknown_command(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path)

    help_result = _run(root, environment, "--help")
    invalid_result = _run(root, environment, "destroy")

    assert help_result.returncode == 0
    assert "setup|backup|update|rollback|status" in help_result.stdout
    assert invalid_result.returncode != 0
    assert "Choose one of" in invalid_result.stderr


def test_backup_writes_verified_data_only_files(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path)

    result = _run(root, environment, "backup")

    assert result.returncode == 0, result.stderr
    backup_dir = next((tmp_path / "backups").glob("mibpulse-*"))
    assert (backup_dir / "postgres.dump").read_text() == "fake postgres archive"
    assert (backup_dir / "redis-durable.rdb").read_text() == "fake redis rdb"
    manifest = (backup_dir / "manifest").read_text()
    assert "secrets_included=false" in manifest
    assert "cross_service_atomic=false" in manifest
    assert "test-secret" not in manifest
    checksum = subprocess.run(
        [
            BASH or "bash",
            "-c",
            'cd -- "$1" && sha256sum --check SHA256SUMS',
            "check-backup",
            str(backup_dir),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert checksum.returncode == 0, checksum.stderr
    if os.name != "nt":
        assert backup_dir.stat().st_mode & 0o777 == 0o700
        assert (backup_dir / "postgres.dump").stat().st_mode & 0o777 == 0o600


def test_failed_backup_does_not_publish_partial_files(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path, fail_postgres_dump=True)

    result = _run(root, environment, "backup")

    assert result.returncode != 0
    assert "PostgreSQL backup failed" in result.stderr
    assert not list((tmp_path / "backups").glob("mibpulse-*"))
    assert not list((tmp_path / "backups").glob(".mibpulse-backup.*"))


def test_setup_does_not_regenerate_missing_secret_for_existing_database(
    tmp_path: Path,
) -> None:
    root, environment = _fixture_repo(tmp_path)
    (root / "secrets" / "postgres_password").unlink()
    environment["FAKE_POSTGRES_VOLUME"] = "1"

    result = _run(root, environment, "setup")

    assert result.returncode != 0
    assert "Restore the original secrets" in result.stderr
    assert not (root / "secrets" / "postgres_password").exists()
    assert "up --build" not in (tmp_path / "docker.log").read_text()


def test_setup_is_idempotent_and_preserves_existing_secrets(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path, empty_secrets=True)
    environment["MIBPULSE_HEALTH_TIMEOUT"] = "3"

    first = _run(root, environment, "setup")
    assert first.returncode == 0, first.stderr
    original_password = (root / "secrets" / "postgres_password").read_text()
    second = _run(root, environment, "setup")

    assert second.returncode == 0, second.stderr
    assert (root / "secrets" / "postgres_password").read_text() == original_password
    cache_password = (root / "secrets" / "redis_cache_password").read_text()
    durable_password = (root / "secrets" / "redis_durable_password").read_text()
    cache_config = (root / "secrets" / "redis_cache.conf").read_text()
    durable_config = (root / "secrets" / "redis_durable.conf").read_text()
    db_password = (root / "secrets" / "db_app_password").read_text()
    pgbouncer_userlist = (root / "secrets" / "pgbouncer_userlist").read_text()
    assert f"requirepass {cache_password}" in cache_config
    assert f"requirepass {durable_password}" in durable_config
    assert f'"mibpulse_app" "{db_password}"' in pgbouncer_userlist
    state = (root / ".mibpulse" / "deployment-state").read_text()
    assert "version=1" in state
    assert f"current={subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()}" in state


@pytest.mark.parametrize("fail_migration", [False, True])
def test_update_backs_up_first_and_restores_prior_code_on_failure(
    tmp_path: Path,
    fail_migration: bool,
) -> None:
    root, environment = _fixture_repo(tmp_path)
    branch, previous = _add_origin(root, tmp_path)
    state_dir = root / ".mibpulse"
    state_dir.mkdir()
    (state_dir / "deployment-state").write_text(
        f"version=1\ncurrent={previous}\nprevious=\nbranch={branch}\n",
        encoding="utf-8",
    )
    (root / "tracked-marker").write_text("next release", encoding="utf-8")
    git = shutil.which("git")
    assert git is not None
    subprocess.run([git, "-C", str(root), "add", "tracked-marker"], check=True)
    subprocess.run(
        [git, "-C", str(root), "commit", "-qm", "next release"],
        check=True,
    )
    subprocess.run(
        [git, "-C", str(root), "push", "-q", "origin", branch],
        check=True,
    )
    target = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    subprocess.run(
        [git, "-C", str(root), "checkout", "-q", "--detach", previous],
        check=True,
    )
    environment["MIBPULSE_HEALTH_TIMEOUT"] = "3"
    environment["MIBPULSE_BACKUP_TIMEOUT"] = "3"
    if fail_migration:
        environment["FAKE_MIGRATE_FAIL"] = "1"

    result = _run(root, environment, "update")

    if fail_migration:
        assert result.returncode != 0
        assert "Prior application code was restored" in result.stderr
        assert subprocess.check_output(
            [git, "-C", str(root), "rev-parse", "HEAD"],
            text=True,
        ).strip() == previous
        state = (state_dir / "deployment-state").read_text()
        assert f"current={previous}" in state
    else:
        assert result.returncode == 0, result.stderr
        assert subprocess.check_output(
            [git, "-C", str(root), "rev-parse", "HEAD"],
            text=True,
        ).strip() == target
        state = (state_dir / "deployment-state").read_text()
        assert f"current={target}" in state
        assert f"previous={previous}" in state
    backup_dir = next((tmp_path / "backups").glob("mibpulse-*"))
    assert f"application_revision={previous}" in (backup_dir / "manifest").read_text()
    docker_calls = (tmp_path / "docker.log").read_text()
    assert "migrate --noinput" in docker_calls
    assert "pg_restore -d" not in docker_calls


def test_update_refuses_to_deploy_a_dirty_worktree(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path)
    (root / "uncommitted-change").write_text("local change", encoding="utf-8")

    result = _run(root, environment, "update")

    assert result.returncode != 0
    assert "Git working tree is not clean" in result.stderr
    assert "fetch" not in (tmp_path / "docker.log").read_text()
    assert not (tmp_path / "backups").exists()


def test_mutating_command_refuses_an_existing_operation_lock(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path)
    lock = root / ".mibpulse" / "operation.lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text("1234\n", encoding="utf-8")

    result = _run(root, environment, "backup")

    assert result.returncode != 0
    assert "Another operation may be running" in result.stderr
    assert (lock / "pid").read_text() == "1234\n"


def test_rollback_changes_code_revision_without_restoring_data(tmp_path: Path) -> None:
    root, environment = _fixture_repo(tmp_path)
    git = shutil.which("git")
    assert git is not None
    current = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    previous = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD^"],
        text=True,
    ).strip()
    branch = subprocess.check_output(
        [git, "-C", str(root), "branch", "--show-current"],
        text=True,
    ).strip()
    state_dir = root / ".mibpulse"
    state_dir.mkdir()
    (state_dir / "deployment-state").write_text(
        f"version=1\ncurrent={current}\nprevious={previous}\nbranch={branch}\n",
        encoding="utf-8",
    )

    result = _run(root, environment, "rollback")

    assert result.returncode == 0, result.stderr
    deployed = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    assert deployed == previous
    state = (state_dir / "deployment-state").read_text()
    assert f"current={previous}" in state
    assert f"previous={current}" in state
    docker_calls = (tmp_path / "docker.log").read_text()
    assert "up --build --detach" in docker_calls
    assert "migrate" not in docker_calls
    assert "pg_restore" not in docker_calls
