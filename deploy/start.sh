#!/bin/bash
set -eu
alembic current --check-heads
exec "$@"
