#!/bin/sh
# Start PRG32-Construction-Kit inside the Docker image.
#
# Before the web server starts, check that this container can build PRG32
# cartridges (the RISC-V compiler and the PRG32 build tools). The result is
# printed in `docker compose logs`.
#
# PRG32_REQUIRE_TOOLCHAIN=1 (the default in the full image) stops the
# container when the tools are broken, so students never meet a server that
# says "the PRG32 compiler toolchain is not installed". Set it to 0 to start
# anyway and only make C and source bundles.
set -e

# Since 2026-12-09 the image runs as a user id of its own (61032, Dockerfile KIT_UID). A data
# folder made by an older image belongs to the old id (1000), and this user cannot change that.
data="${PRG32_KIT_DATA:-/data}"
if [ -d "$data" ] && [ -n "$(find "$data" -xdev ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
  echo "The data folder $data has files that belong to another user id, so the kit cannot use it."
  echo "It was made by an older image, which ran as user id 1000; this one runs as $(id -u)."
  echo "Hand it over once, then start again:"
  echo "  docker compose run --rm --user root --entrypoint chown prg32-construction-kit -R $(id -u):$(id -g) $data"
  echo "(see docs/install_cartridge_build.md, \"Updating\")."
  exit 1
fi

if python tools/check_build.py --quick; then
  :
elif [ "${PRG32_REQUIRE_TOOLCHAIN:-0}" = "1" ]; then
  echo "PRG32 cartridge builds do not work in this container, so it will not start."
  echo "If the line marked FAIL is the build sandbox, start the container with the kit's"
  echo "seccomp profile (security_opt: seccomp=./docker/seccomp-kit.json, see docs/build_sandbox.md)."
  echo "Otherwise rebuild the image: docker compose build --no-cache  (see docs/install_cartridge_build.md)"
  exit 1
else
  echo "Starting without cartridge builds: students get C and source bundles only."
fi

exec "$@"
