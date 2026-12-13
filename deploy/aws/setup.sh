#!/usr/bin/env bash
# Sets up, or updates, the PhotoNest backend on an Ubuntu EC2 server.
# Safe to run again: re-running it is how you update.
#
# First time:
#   curl -fsSL https://raw.githubusercontent.com/sidxhdev/photonest/main/deploy/aws/setup.sh -o setup.sh
#   sudo bash setup.sh
# Update (after pushing to GitHub), or add the website address(es) once you have them:
#   sudo bash /opt/photonest/deploy/aws/setup.sh [https://your-site.vercel.app[,https://www.example.com]]
#
# Options, placed between sudo and bash:
#   DOMAIN=api.example.com   use your own domain instead of <ip-with-dashes>.sslip.io
#   REPO=https://...git      clone or pull from another repository
#
# The website addresses are remembered in .env, so a plain re-run keeps them.
set -euo pipefail

REPO_GIVEN="${REPO:+yes}"
REPO="${REPO:-https://github.com/sidxhdev/photonest.git}"
APP_DIR="${APP_DIR:-/opt/photonest}"
DEPLOY_DIR="$APP_DIR/deploy/aws"
ENV_FILE="$DEPLOY_DIR/.env"
MANAGED_KEYS="DOMAIN|ALLOWED_ORIGINS|PHOTONEST_SECRET|PHOTONEST_ADMIN_TOKEN"
NEW_SECRETS=""

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\nError: %s\n' "$*" >&2; exit 1; }

# The value of KEY in an env file (empty if missing).
env_get() { # file key
  [ -f "$1" ] || return 0
  grep -E "^$2=" "$1" | tail -n 1 | cut -d= -f2- || true
}

# "https://a.com/ , https://b.com" -> "https://a.com,https://b.com". Stops on anything else.
clean_origins() {
  local out="" origin parts
  IFS=',' read -ra parts <<< "$1"
  for origin in "${parts[@]}"; do
    origin="$(printf '%s' "$origin" | tr -d '[:space:]')"
    origin="${origin%/}"
    [ -n "$origin" ] || continue
    [[ "$origin" =~ ^https?://[A-Za-z0-9.-]+(:[0-9]+)?$ ]] ||
      die "\"$origin\" is not a website address like https://photonest.vercel.app"
    out="${out:+$out,}$origin"
  done
  printf '%s' "$out"
}

public_ip() {
  local token ip
  token="$(curl -fsS -m 2 -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null || true)"
  ip="$(curl -fsS -m 2 -H "X-aws-ec2-metadata-token: $token" \
    http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)"
  [ -n "$ip" ] || ip="$(curl -fsS -m 5 https://checkip.amazonaws.com 2>/dev/null | tr -d '[:space:]' || true)"
  [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "couldn't find this server's public IP. Pass DOMAIN=... instead."
  printf '%s' "$ip"
}

# DOMAIN passed in > a custom domain already in .env > <public-ip-with-dashes>.sslip.io.
# An sslip.io domain is worked out again each run, so it follows the Elastic IP.
choose_domain() { # passed current
  if [ -n "$1" ]; then printf '%s' "$1"; return; fi
  if [ -n "$2" ] && [[ "$2" != *.sslip.io ]]; then printf '%s' "$2"; return; fi
  local ip
  ip="$(public_ip)"
  printf '%s.sslip.io' "${ip//./-}"
}

# Rewrites .env: the managed keys first, then every other line already there.
# Secrets already in .env are kept; missing ones are created and noted in NEW_SECRETS.
write_env() { # file domain origins
  local file="$1" secret admin tmp
  secret="$(env_get "$file" PHOTONEST_SECRET)"
  admin="$(env_get "$file" PHOTONEST_ADMIN_TOKEN)"
  if [ -z "$secret" ]; then
    secret="$(openssl rand -hex 32)"
    NEW_SECRETS+="  PHOTONEST_SECRET=$secret   (signs file links; you never need to type it)"$'\n'
  fi
  if [ -z "$admin" ]; then
    admin="$(openssl rand -hex 16)"
    NEW_SECRETS+="  PHOTONEST_ADMIN_TOKEN=$admin   (the key for the /user page)"$'\n'
  fi
  tmp="$(mktemp "$file.XXXXXX")"
  {
    echo "# Written by setup.sh. You can change these values; lines you add below are kept."
    echo "DOMAIN=$2"
    echo "ALLOWED_ORIGINS=$3"
    echo "PHOTONEST_SECRET=$secret"
    echo "PHOTONEST_ADMIN_TOKEN=$admin"
    if [ -f "$file" ]; then
      grep -vE "^($MANAGED_KEYS)=|^# Written by setup.sh" "$file" || true
    fi
  } > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$file"
}

main() {
  [ "$(id -u)" -eq 0 ] || die "run it with sudo: sudo bash $0 $*"
  local origins_arg="${1:-}" origins="" domain ok=""
  if [ -n "$origins_arg" ]; then
    origins="$(clean_origins "$origins_arg")"
  fi

  if [ -z "$(swapon --show --noheadings)" ]; then
    say "Adding 2 GB of swap"
    [ -f /swapfile ] || fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile > /dev/null
    swapon /swapfile
    grep -qE '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi

  local missing=()
  command -v docker > /dev/null || missing+=(docker.io)
  docker compose version > /dev/null 2>&1 || missing+=(docker-compose-v2)
  command -v git > /dev/null || missing+=(git)
  command -v curl > /dev/null || missing+=(curl)
  command -v openssl > /dev/null || missing+=(openssl)
  if [ ${#missing[@]} -gt 0 ]; then
    say "Installing ${missing[*]}"
    apt-get update -q < /dev/null
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${missing[@]}" < /dev/null
  fi
  systemctl enable --now docker > /dev/null 2>&1 || true

  if [ -d "$APP_DIR/.git" ]; then
    say "Updating the code in $APP_DIR"
    [ -z "$REPO_GIVEN" ] || git -C "$APP_DIR" remote set-url origin "$REPO"
    git -C "$APP_DIR" pull --ff-only ||
      die "git pull failed. If you edited files in $APP_DIR, undo that with: sudo git -C $APP_DIR checkout ."
  elif [ -e "$APP_DIR" ]; then
    die "$APP_DIR exists but isn't a git checkout. Move it away and run again."
  else
    say "Downloading the code from $REPO"
    git clone --depth 50 "$REPO" "$APP_DIR"
  fi
  [ -f "$DEPLOY_DIR/docker-compose.yml" ] || die "$DEPLOY_DIR/docker-compose.yml is missing. Is the repo up to date?"

  [ -n "$origins" ] || origins="$(env_get "$ENV_FILE" ALLOWED_ORIGINS)"
  domain="$(choose_domain "${DOMAIN:-}" "$(env_get "$ENV_FILE" DOMAIN)")"
  write_env "$ENV_FILE" "$domain" "$origins"

  say "Building and starting (the first build takes a few minutes)"
  cd "$DEPLOY_DIR"
  docker compose up -d --build
  docker image prune -f > /dev/null

  say "Waiting for https://$domain (the first certificate can take a minute)"
  for _ in $(seq 1 40); do
    if curl -fsS -m 5 "https://$domain/api/health" > /dev/null 2>&1; then ok=yes; break; fi
    sleep 3
  done

  echo
  if [ -n "$NEW_SECRETS" ]; then
    echo "New secrets were created and saved in $ENV_FILE. They are shown only this once:"
    printf '%s' "$NEW_SECRETS"
    echo
  fi
  echo "Backend URL:   https://$domain"
  echo "Health check:  https://$domain/api/health"
  echo "Allowed sites: ${origins:-none yet}"
  if [ -z "$ok" ]; then
    echo
    echo "HTTPS isn't answering yet. Check that ports 80 and 443 are open, then look at:"
    echo "  cd $DEPLOY_DIR && sudo docker compose logs caddy api"
  fi
  if [ -z "$origins" ]; then
    echo
    echo "Next: in Vercel set VITE_API_URL=https://$domain and deploy, then run:"
    echo "  sudo bash $DEPLOY_DIR/setup.sh https://your-site.vercel.app"
  fi
}

# Runs main when executed (including "curl ... | sudo bash"), not when sourced by a test.
if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then
  main "$@"
fi
