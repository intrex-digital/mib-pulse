import hashlib
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mibpulse.sh"
BASH = os.environ.get("MIBPULSE_TEST_BASH") or shutil.which("bash")
DOCKER = shutil.which("docker")
POSTGRES_IMAGE = "timescale/timescaledb:2.32.3-pg17"
REDIS_IMAGE = "redis:8.12.2-alpine"
REQUIRED_COMMANDS = ("git", "openssl", "python3", "sha256sum", "curl", "install")


def _command(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
        **kwargs,
    )


def _require_docker_images() -> None:
    if BASH is None or DOCKER is None:
        pytest.skip("Docker and Bash are required for the backup restore test.")
    command_check = _command(
        [
            BASH,
            "-c",
            'missing=0; for tool do '
            'if ! command -v "$tool"; then printf "MISSING %s\\n" "$tool"; '
            'missing=1; fi; done; exit "$missing"',
            "required-tools",
            *REQUIRED_COMMANDS,
        ]
    )
    if command_check.returncode != 0:
        missing_commands = [
            line.removeprefix("MISSING ")
            for line in command_check.stdout.splitlines()
            if line.startswith("MISSING ")
        ]
        pytest.skip(
            "The backup script requires these commands: "
            + ", ".join(missing_commands)
        )
    try:
        docker_info = _command(
            [DOCKER, "info", "--format", "{{.ServerVersion}}"],
            timeout=45,
        )
    except subprocess.TimeoutExpired:
        pytest.skip("The Docker daemon did not respond to docker info.")
    if docker_info.returncode != 0:
        pytest.skip("A running Docker daemon is required for the backup restore test.")
    for image in (POSTGRES_IMAGE, REDIS_IMAGE):
        try:
            image_result = _command(
                [DOCKER, "image", "inspect", image],
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            pytest.skip(f"Docker did not respond while inspecting {image}.")
        if image_result.returncode != 0:
            pytest.skip(f"Required local integration image is unavailable: {image}")


def _run_checked(command: list[str], **kwargs) -> str:
    kwargs.setdefault("timeout", 60)
    result = _command(command, **kwargs)
    if result.returncode != 0:
        pytest.fail(
            f"Command failed: {command!r}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def _write_fixture_repo(root: Path, mock_bin: Path) -> tuple[str, str]:
    secrets = root / "secrets"
    deploy = root / "deploy"
    scripts = root / "scripts"
    secrets.mkdir(parents=True)
    deploy.mkdir()
    scripts.mkdir()
    shutil.copy2(SCRIPT, scripts / "mibpulse.sh")

    db_password = "task036-postgres-password"
    redis_password = "task036-redis-durable-password"
    (root / ".env").write_text(
        "POSTGRES_DB=task036_restore\n"
        "POSTGRES_USER=postgres\n"
        "DB_APP_USER=mibpulse_app\n"
        "HTTP_PORT=8080\n",
        encoding="utf-8",
    )
    secret_values = {
        "postgres_password": db_password,
        "db_app_password": "task036-db-app-password",
        "django_secret_key": "task036-django-secret-key",
        "pgbouncer_userlist": '"mibpulse_app" "task036-db-app-password"',
        "redis_cache.conf": "requirepass task036-redis-cache-password\n",
        "redis_cache_password": "task036-redis-cache-password",
        "redis_durable.conf": (
            f"requirepass {redis_password}\n"
            "appendonly yes\n"
            "appendfsync everysec\n"
        ),
        "redis_durable_password": redis_password,
        "totp_encryption_key": "task036-totp-key",
        "device_credential_encryption_key": "task036-device-key",
        "email_host_password": "",
        "telegram_bot_token": "",
    }
    for name, value in secret_values.items():
        (secrets / name).write_bytes(value.encode("utf-8"))
    (deploy / "compose.yaml").write_text(
        "name: task036-restore-test\nservices: {}\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_text(
        ".env\nsecrets/\nbackups/\n.mibpulse/\n",
        encoding="utf-8",
    )

    shim = mock_bin / "docker"
    shim.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "compose" ]]; then
  shift
  while (($#)); do
    case "$1" in
      --env-file|-f) shift 2 ;;
      *) break ;;
    esac
  done
  if [[ "${1:-}" == "version" ]]; then
    echo "Docker Compose version v2"
    exit 0
  fi
  if [[ "${1:-}" != "exec" ]]; then
    echo "Unsupported test docker compose command: $*" >&2
    exit 2
  fi
  shift
  [[ "${1:-}" == "-T" ]] && shift
  service="${1:-}"
  shift
  case "$service" in
    postgres) container="${TASK036_POSTGRES_CONTAINER:?}" ;;
    redis-durable) container="${TASK036_REDIS_CONTAINER:?}" ;;
    *) echo "Unexpected test service: $service" >&2; exit 2 ;;
  esac
  exec "$REAL_DOCKER" exec -i "$container" "$@"
fi
exec "$REAL_DOCKER" "$@"
""",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "config", "user.email", "test@example.test"],
        check=True,
    )
    subprocess.run(
        [
            "git",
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
        ["git", "-C", str(root), "commit", "-qm", "restore fixture"],
        check=True,
    )
    return db_password, redis_password


def _create_container(
    containers: list[str],
    name: str,
    image: str,
    *,
    options: tuple[str, ...] = (),
    command: tuple[str, ...] = (),
) -> str:
    container_id = _run_checked(
        [DOCKER or "docker", "create", "--network", "none", "--name", name,
         *options, image, *command]
    ).strip()
    containers.append(container_id)
    return container_id


def _copy_file_to_container(source: Path, container_id: str, destination: str) -> None:
    _run_checked(
        [
            DOCKER or "docker",
            "exec",
            "--user",
            "0",
            container_id,
            "mkdir",
            "-p",
            str(Path(destination).parent).replace("\\", "/"),
        ]
    )
    _run_checked(
        [DOCKER or "docker", "cp", str(source), f"{container_id}:{destination}"]
    )


def _wait_for_container(command: list[str], service: str) -> None:
    deadline = time.monotonic() + 60
    last_result = None
    ready_checks = 0
    while time.monotonic() < deadline:
        try:
            last_result = _command(command, timeout=10)
        except subprocess.TimeoutExpired:
            last_result = None
        if last_result is not None and last_result.returncode == 0:
            ready_checks += 1
            if ready_checks >= 4:
                return
        else:
            ready_checks = 0
        time.sleep(1)
    pytest.fail(
        f"Timed out waiting for {service} to become ready.\n"
        f"stdout:\n{last_result.stdout if last_result else ''}\n"
        f"stderr:\n{last_result.stderr if last_result else ''}"
    )


def _redis_command(container_id: str, *arguments: str) -> list[str]:
    command = (
        'export REDISCLI_AUTH="$(sed -n "s/^requirepass //p" '
        '/run/secrets/redis_durable_config)"; '
        'exec redis-cli --no-auth-warning --raw "$@"'
    )
    return [
        DOCKER or "docker",
        "exec",
        container_id,
        "sh",
        "-ec",
        command,
        "sh",
        *arguments,
    ]


def test_backup_restores_postgres_and_durable_redis_in_disposable_containers(
    tmp_path: Path,
) -> None:
    _require_docker_images()
    root = tmp_path / "restore-test"
    mock_bin = tmp_path / "bin"
    root.mkdir()
    mock_bin.mkdir()
    db_password, redis_password = _write_fixture_repo(root, mock_bin)
    suffix = uuid.uuid4().hex[:12]
    containers: list[str] = []
    environment = os.environ.copy()
    environment["PATH"] = f"{mock_bin}{os.pathsep}{environment['PATH']}"
    environment["MIBPULSE_BACKUP_DIR"] = str(tmp_path / "backups")
    environment["REAL_DOCKER"] = DOCKER or "docker"
    environment["MSYS2_ARG_CONV_EXCL"] = "/data"

    try:
        postgres_source = _create_container(
            containers,
            f"task036-pg-source-{suffix}",
            POSTGRES_IMAGE,
            options=(
                "-e",
                "POSTGRES_DB=task036_restore",
                "-e",
                "POSTGRES_USER=postgres",
                "-e",
                f"POSTGRES_PASSWORD={db_password}",
            ),
        )
        environment["TASK036_POSTGRES_CONTAINER"] = postgres_source
        _run_checked([DOCKER or "docker", "start", postgres_source])
        _wait_for_container(
            [
                DOCKER or "docker",
                "exec",
                postgres_source,
                "pg_isready",
                "-U",
                "postgres",
                "-d",
                "task036_restore",
            ],
            "source PostgreSQL",
        )
        _copy_file_to_container(
            root / "secrets" / "postgres_password",
            postgres_source,
            "/run/secrets/postgres_password",
        )
        _run_checked(
            [
                DOCKER or "docker",
                "exec",
                postgres_source,
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "task036_restore",
                "-c",
                "CREATE TABLE task036_probe (id integer PRIMARY KEY, payload text NOT NULL)",
                "-c",
                "INSERT INTO task036_probe VALUES (1, 'postgres-restored')",
            ]
        )

        redis_source = _create_container(
            containers,
            f"task036-redis-source-{suffix}",
            REDIS_IMAGE,
            command=(
                "redis-server",
                "--requirepass",
                redis_password,
                "--appendonly",
                "yes",
                "--appendfsync",
                "everysec",
            ),
        )
        environment["TASK036_REDIS_CONTAINER"] = redis_source
        _run_checked([DOCKER or "docker", "start", redis_source])
        _copy_file_to_container(
            root / "secrets" / "redis_durable.conf",
            redis_source,
            "/run/secrets/redis_durable_config",
        )
        _wait_for_container(
            _redis_command(redis_source, "PING"),
            "source durable Redis",
        )
        _run_checked(
            _redis_command(redis_source, "SET", "task036:probe", "redis-restored")
        )

        backup_result = subprocess.run(
            [BASH or "bash", str(root / "scripts" / "mibpulse.sh"), "backup"],
            cwd=root,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
            timeout=240,
        )
        assert backup_result.returncode == 0, backup_result.stderr
        backup_dir = next((tmp_path / "backups").glob("mibpulse-*"))
        checksums = {}
        for line in (backup_dir / "SHA256SUMS").read_text(
            encoding="utf-8"
        ).splitlines():
            digest, filename = line.split(maxsplit=1)
            checksums[filename.lstrip(" *")] = digest
        for filename in ("postgres.dump", "redis-durable.rdb"):
            actual_hash = hashlib.sha256(
                (backup_dir / filename).read_bytes()
            ).hexdigest()
            assert actual_hash == checksums[filename]

        postgres_restore = _create_container(
            containers,
            f"task036-pg-restore-{suffix}",
            POSTGRES_IMAGE,
            options=(
                "-e",
                "POSTGRES_DB=task036_restore",
                "-e",
                "POSTGRES_USER=postgres",
                "-e",
                f"POSTGRES_PASSWORD={db_password}",
            ),
        )
        _run_checked([DOCKER or "docker", "start", postgres_restore])
        _wait_for_container(
            [
                DOCKER or "docker",
                "exec",
                postgres_restore,
                "pg_isready",
                "-U",
                "postgres",
                "-d",
                "task036_restore",
            ],
            "restore target PostgreSQL",
        )
        _copy_file_to_container(
            root / "secrets" / "postgres_password",
            postgres_restore,
            "/run/secrets/postgres_password",
        )
        restore_postgres = subprocess.run(
            [
                DOCKER or "docker",
                "exec",
                "-i",
                postgres_restore,
                "sh",
                "-ec",
                'export PGPASSWORD="$(cat /run/secrets/postgres_password)"; '
                'exec pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
            ],
            input=(backup_dir / "postgres.dump").read_bytes(),
            capture_output=True,
        )
        assert restore_postgres.returncode == 0, restore_postgres.stderr.decode()
        restored_row = _run_checked(
            [
                DOCKER or "docker",
                "exec",
                postgres_restore,
                "psql",
                "-At",
                "-U",
                "postgres",
                "-d",
                "task036_restore",
                "-c",
                "SELECT payload FROM task036_probe WHERE id = 1",
            ]
        )
        assert restored_row.strip() == "postgres-restored"

        redis_restore = _create_container(
            containers,
            f"task036-redis-restore-{suffix}",
            REDIS_IMAGE,
            command=(
                "sh",
                "-ec",
                "while [ ! -r /run/secrets/redis_durable_config ] || "
                "[ ! -r /data/dump.rdb ]; do sleep 0.2; done; "
                "exec redis-server /run/secrets/redis_durable_config",
            ),
        )
        redis_restore_config = root / "secrets" / "redis_restore.conf"
        redis_restore_config.write_bytes(
            f"requirepass {redis_password}\nappendonly no\n".encode("utf-8")
        )
        _run_checked([DOCKER or "docker", "start", redis_restore])
        _copy_file_to_container(
            redis_restore_config,
            redis_restore,
            "/run/secrets/redis_durable_config",
        )
        _copy_file_to_container(
            backup_dir / "redis-durable.rdb",
            redis_restore,
            "/data/dump.rdb",
        )
        _run_checked(
            [
                DOCKER or "docker",
                "exec",
                "--user",
                "0",
                redis_restore,
                "sh",
                "-ec",
                "chown redis:redis /data/dump.rdb && chmod 640 /data/dump.rdb",
            ]
        )
        _wait_for_container(
            _redis_command(redis_restore, "PING"),
            "restore target durable Redis",
        )
        restored_value = _run_checked(
            _redis_command(redis_restore, "GET", "task036:probe")
        )
        assert restored_value.strip() == "redis-restored"
    finally:
        for container_id in reversed(containers):
            cleanup = _command(
                [
                    DOCKER or "docker",
                    "rm",
                    "--force",
                    "--volumes",
                    container_id,
                ],
                timeout=30,
            )
            if cleanup.returncode != 0:
                pytest.fail(
                    f"Could not remove disposable container {container_id}.\n"
                    f"stdout:\n{cleanup.stdout}\nstderr:\n{cleanup.stderr}"
                )
