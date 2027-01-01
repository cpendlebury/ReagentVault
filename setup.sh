#!/usr/bin/env bash
# ReagentVault first-run setup wizard.
#
# Role: walks an operator through the host-side steps for a Docker Compose
# deployment: creating .env with a generated session secret and a hostname,
# starting the application and Caddy stack, and creating the first ADMIN
# account.
#
# Direction of control: the operator answers prompts on the terminal; the
# script writes .env, invokes Docker Compose, and delegates account creation to
# the application's create-user CLI inside the app container. The generated
# secret is never printed.
#
# Known gaps: requires an interactive terminal, bash, and a working Docker
# Engine with the Compose v2 plugin. It does not configure DNS or firewall
# rules and leaves optional settings at their defaults. A PowerShell version is
# not provided.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"
ENV_EXAMPLE="$SCRIPT_DIR/deploy/env.example"

usage() {
    cat <<'EOF'
Usage: ./setup.sh [--image [IMAGE]]

Interactively prepare .env, start the ReagentVault Docker Compose stack, and
create the first administrator account. Run it as your normal user from any
directory; the script works in its own repository.

By default the application image is built from the local checkout. With
--image, the published container image is pulled instead; pass IMAGE to
override the default ghcr.io/cpendlebury/reagentvault:0.1.0 reference.
EOF
}

die() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

# Prompt for one line into REPLY, aborting cleanly when input ends.
ask() {
    if ! IFS= read -r -p "$1" REPLY; then
        printf '\n' >&2
        die "Input ended before setup finished."
    fi
}

# Print a new session secret from the first available generator.
generate_secret() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
    elif command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 48
    elif [[ -r /dev/urandom ]] && command -v od >/dev/null 2>&1; then
        od -An -N48 -tx1 /dev/urandom | tr -d ' \n'
    else
        return 1
    fi
}

# Read one KEY=value assignment from .env without executing the file.
read_env_value() {
    local key="$1"
    [[ -f "$ENV_FILE" ]] || return 0
    sed -n "s/^[[:space:]]*${key}=//p" "$ENV_FILE" | tail -n 1 | tr -d '\r'
}

# Remove matching single or double quotes around a value.
strip_quotes() {
    local value="$1"
    value="${value%\"}"
    value="${value#\"}"
    value="${value%\'}"
    value="${value#\'}"
    printf '%s' "$value"
}

# Accept a bare hostname for Caddy, without scheme, port, path, or spaces.
valid_hostname() {
    local value="$1"
    [[ -n "$value" && ${#value} -le 253 ]] || return 1
    [[ "$value" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]
}

use_image=0
image_arg=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --image)
            use_image=1
            if [[ $# -ge 2 && "${2:-}" != -* ]]; then
                image_arg="$2"
                shift
            fi
            ;;
        *)
            usage >&2
            exit 2
            ;;
    esac
    shift
done

if [[ ! -t 0 ]]; then
    die "Run this wizard from an interactive terminal."
fi
if [[ "$(id -u)" -eq 0 && -n "${SUDO_USER:-}" ]]; then
    die "Run this script as your normal user (with docker access), not with sudo."
fi

cd "$SCRIPT_DIR"
[[ -f "$ENV_EXAMPLE" ]] || die "deploy/env.example is missing; run this script from the ReagentVault repository."

command -v docker >/dev/null 2>&1 || die "Docker is not installed. Install Docker Engine first."
docker compose version >/dev/null 2>&1 || die "The Docker Compose v2 plugin ('docker compose') is required."
if ! docker info >/dev/null 2>&1; then
    die "Cannot connect to the Docker daemon. Start Docker and make sure your user can run 'docker' without sudo (log out and back in after joining the docker group)."
fi

existing_secret="$(strip_quotes "$(read_env_value REAGENTVAULT_SECRET_KEY)")"
existing_host="$(strip_quotes "$(read_env_value REAGENTVAULT_HOSTNAME)")"

# Treat blank or old template placeholders as missing, so a copied example
# cannot survive as a real deployment value.
case "$existing_secret" in
    ""|change-me|dev-only-insecure-key-change-me) existing_secret="" ;;
esac
if [[ "$existing_host" == "reagentvault.example.org" ]]; then
    existing_host=""
fi
if [[ -n "$existing_host" ]] && ! valid_hostname "$existing_host"; then
    printf 'Existing REAGENTVAULT_HOSTNAME is not a bare hostname; asking again.\n' >&2
    existing_host=""
fi

needs_write=0

if [[ -n "$existing_host" ]]; then
    host="$existing_host"
    printf 'Using existing hostname from .env: %s\n' "$host"
else
    while true; do
        ask "Hostname Caddy should serve (press Enter for localhost): "
        host="$(printf '%s' "${REPLY:-localhost}" | tr '[:upper:]' '[:lower:]')"
        if valid_hostname "$host"; then
            break
        fi
        printf 'Enter a bare hostname without a scheme, port, or slash (for example localhost or reagentvault.example.org).\n' >&2
    done
    needs_write=1
fi

if [[ -n "$existing_secret" ]]; then
    secret="$existing_secret"
else
    secret="$(generate_secret)" || die "Could not generate a session secret; install python3 or openssl."
    [[ -n "$secret" ]] || die "The session secret generator returned an empty value."
    printf 'Generated a new REAGENTVAULT_SECRET_KEY.\n'
    needs_write=1
fi

if [[ "$needs_write" -eq 1 ]]; then
    (
        umask 077
        {
            printf '# Generated by setup.sh. Keep this file private and out of version control.\n'
            printf 'REAGENTVAULT_SECRET_KEY=%s\n' "$secret"
            printf 'REAGENTVAULT_HOSTNAME=%s\n' "$host"
        } > "$ENV_FILE"
    )
    printf 'Wrote .env.\n'
else
    printf 'Using existing .env.\n'
fi
if ! chmod 600 "$ENV_FILE" 2>/dev/null; then
    printf 'Warning: could not restrict .env permissions to the owner.\n' >&2
fi

if [[ -n "$image_arg" ]]; then
    export REAGENTVAULT_IMAGE="$image_arg"
fi

if [[ "$use_image" -eq 1 ]]; then
    printf '\nPulling the published image and starting the stack...\n'
    if ! docker compose pull app || ! docker compose up -d --no-build; then
        printf '\nDocker Compose failed to start from the published image.\n' >&2
        printf 'If the image is private, authenticate first with: docker login ghcr.io\n' >&2
        printf 'Inspect the logs with: docker compose logs\n' >&2
        exit 1
    fi
else
    printf '\nBuilding the image and starting the stack (the first build can take a few minutes)...\n'
    if ! docker compose up -d --build; then
        printf '\nDocker Compose failed to start the stack. Inspect the logs with:\n  docker compose logs\n' >&2
        exit 1
    fi
fi

admin_created=0
admin_email=""
printf '\nCreate an administrator account for the web interface.\n'
printf 'The password must be at least 8 characters long and is entered twice without echo.\n'
while true; do
    ask "Create an admin account now? [Y/n] "
    case "${REPLY:-y}" in
        [Yy]*) create_admin=1; break ;;
        [Nn]*) create_admin=0; break ;;
        *) printf 'Please answer y or n.\n' ;;
    esac
done

if [[ "$create_admin" -eq 1 ]]; then
    while true; do
        while true; do
            ask "Admin email address: "
            admin_email="$(printf '%s' "$REPLY" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
            if [[ "$admin_email" =~ ^[^[:space:]@]+@[^[:space:]@]+$ ]]; then
                break
            fi
            printf 'Enter a valid email address (for example you@example.com).\n'
        done
        if docker compose exec app flask --app app create-user "$admin_email" --admin; then
            admin_created=1
            break
        fi
        printf 'The account was not created (see the message above).\n'
        ask "Try again? [Y/n] "
        case "${REPLY:-y}" in
            [Nn]*) break ;;
        esac
    done
fi

printf '\nReagentVault is up.\n'
printf '  Web interface: https://%s/\n' "$host"
if [[ "$host" == "localhost" || "$host" == "127.0.0.1" ]]; then
    printf '  Note: Caddy uses a local self-signed certificate here; accept the browser warning or trust its local CA.\n'
else
    printf '  Note: Caddy obtains the TLS certificate once DNS for %s points at this server.\n' "$host"
fi
if [[ "$admin_created" -eq 1 ]]; then
    printf '  Administrator: %s\n' "$admin_email"
fi
printf '\nUseful commands:\n'
printf '  docker compose logs -f   follow the logs\n'
printf '  docker compose ps        show service status\n'
printf '  docker compose down      stop the stack (data stays in its volume)\n'
if [[ "$admin_created" -eq 0 ]]; then
    printf '\nCreate an administrator later with:\n'
    printf '  docker compose exec app flask --app app create-user <email> --admin\n'
fi
