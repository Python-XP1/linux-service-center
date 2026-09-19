#!/bin/sh
set -eu

APP_DIR=/usr/lib/linux-service-center

cd "$APP_DIR"
exec /usr/bin/python3 -E -s -B -m cli.app "$@"
