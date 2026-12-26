import os
import secrets
import shutil
import subprocess
import sys
import time
import uuid

POSTGRES_IMAGE = "timescale/timescaledb:2.32.3-pg17"
REDIS_IMAGE = "redis:8.12.2-alpine"
DATABASE_NAME = "task037_load"
DATABASE_USER = "postgres"


def _docker(
    docker: str,
    arguments: list[str],
    *,
    description: str,
    timeout: int = 60,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [docker, *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"{description} failed.\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def _port(docker: str, container: str, service_port: int) -> int:
    output = _docker(
        docker,
        ["port", container, f"{service_port}/tcp"],
        description=f"Reading the published port for {container}",
    ).stdout.strip()
    try:
        return int(output.rsplit(":", maxsplit=1)[1])
    except (IndexError, ValueError) as error:
        raise RuntimeError(
            f"Docker returned an invalid host port for {container}."
        ) from error


def _wait_for_service(
    docker: str,
    container: str,
    command: list[str],
    *,
    description: str,
) -> None:
    deadline = time.monotonic() + 90
    last_result: subprocess.CompletedProcess[str] | None = None
    while time.monotonic() < deadline:
        last_result = _docker(
            docker,
            ["exec", container, *command],
            description=f"Checking {description}",
            timeout=10,
            check=False,
        )
        if last_result.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError(
        f"Timed out waiting for {description}.\n"
        f"stdout:\n{last_result.stdout if last_result else ''}\n"
        f"stderr:\n{last_result.stderr if last_result else ''}"
    )


def _cleanup(docker: str, containers: list[str], network: str) -> bool:
    succeeded = True
    for container in reversed(containers):
        result = _docker(
            docker,
            ["rm", "--force", "--volumes", container],
            description=f"Removing disposable container {container}",
            timeout=60,
            check=False,
        )
        if result.returncode != 0 and "No such container" not in result.stderr:
            print(result.stderr, file=sys.stderr)
            succeeded = False

    result = _docker(
        docker,
        ["network", "rm", network],
        description=f"Removing disposable network {network}",
        check=False,
    )
    if result.returncode != 0 and "not found" not in result.stderr:
        print(result.stderr, file=sys.stderr)
        succeeded = False
    return succeeded


def main() -> int:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError(
            "Docker CLI is required for the isolated TASK-037 load test."
        )

    _docker(docker, ["info"], description="Checking Docker Desktop", timeout=45)
    for image in (POSTGRES_IMAGE, REDIS_IMAGE):
        _docker(
            docker,
            ["image", "inspect", image],
            description=f"Checking local image {image}",
        )

    suffix = uuid.uuid4().hex[:12]
    network = f"task037-load-{suffix}"
    containers: list[str] = []
    cleanup_succeeded = True
    try:
        _docker(
            docker,
            ["network", "create", network],
            description="Creating a disposable Docker network",
        )
        database_password = secrets.token_urlsafe(32)
        redis_password = secrets.token_urlsafe(32)
        postgres = f"task037-postgres-{suffix}"
        redis = f"task037-redis-{suffix}"

        _docker(
            docker,
            [
                "run",
                "--detach",
                "--name",
                postgres,
                "--network",
                network,
                "--publish",
                "127.0.0.1::5432",
                "--env",
                f"POSTGRES_DB={DATABASE_NAME}",
                "--env",
                f"POSTGRES_USER={DATABASE_USER}",
                "--env",
                f"POSTGRES_PASSWORD={database_password}",
                POSTGRES_IMAGE,
            ],
            description="Starting disposable TimescaleDB",
            timeout=120,
        )
        containers.append(postgres)
        _docker(
            docker,
            [
                "run",
                "--detach",
                "--name",
                redis,
                "--network",
                network,
                "--publish",
                "127.0.0.1::6379",
                REDIS_IMAGE,
                "redis-server",
                "--requirepass",
                redis_password,
                "--appendonly",
                "no",
                "--save",
                "",
            ],
            description="Starting disposable Redis",
            timeout=120,
        )
        containers.append(redis)

        _wait_for_service(
            docker,
            postgres,
            ["pg_isready", "-U", DATABASE_USER, "-d", DATABASE_NAME],
            description="disposable TimescaleDB",
        )
        _wait_for_service(
            docker,
            redis,
            [
                "redis-cli",
                "--no-auth-warning",
                "-a",
                redis_password,
                "ping",
            ],
            description="disposable Redis",
        )

        environment = os.environ.copy()
        for secret_file_variable in (
            "DJANGO_SECRET_KEY_FILE",
            "DB_PASSWORD_FILE",
            "REDIS_DURABLE_PASSWORD_FILE",
            "TOTP_ENCRYPTION_KEY_FILE",
            "DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE",
            "REDIS_CACHE_PASSWORD_FILE",
            "EMAIL_HOST_PASSWORD_FILE",
            "TELEGRAM_BOT_TOKEN_FILE",
        ):
            environment.pop(secret_file_variable, None)
        environment.update(
            {
                "DJANGO_SECRET_KEY": "task037-isolated-load-test-only",
                "DB_HOST": "127.0.0.1",
                "DB_PORT": str(_port(docker, postgres, 5432)),
                "DB_NAME": DATABASE_NAME,
                "DB_USER": DATABASE_USER,
                "DB_PASSWORD": database_password,
                "REDIS_DURABLE_HOST": "127.0.0.1",
                "REDIS_DURABLE_PORT": str(_port(docker, redis, 6379)),
                "REDIS_DURABLE_PASSWORD": redis_password,
                "MIBPULSE_LOAD_TEST_REAL_REDIS": "1",
            }
        )
        test = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/integration/test_polling_alerts_load.py",
                "-q",
                "-s",
                *sys.argv[1:],
            ],
            check=False,
            env=environment,
        )
        return_code = test.returncode
    finally:
        cleanup_succeeded = _cleanup(docker, containers, network)

    return return_code if cleanup_succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
