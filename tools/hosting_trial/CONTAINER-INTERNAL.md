# Internal Linux GOG provider image

Build this image from a source-only authority server archive generated from
the revision under test. The context contains the archive's project runtime
and the Containerfile. The game installation, world saves, user state and
TLS material belong outside the build context.

Run from the checkout containing the Containerfile. Use a ref that includes
the matching container runtime adapter and sealed native module reader.

```sh
revision=HEAD
work="$(mktemp -d)"
context="$work/context"
mkdir "$context"
python3 tools/make_authority_server_package.py --ref "$revision" --out "$work/runtime.tar.gz"
tar -xzf "$work/runtime.tar.gz" -C "$context"
cp tools/hosting_trial/Containerfile "$context/Containerfile"
podman build --platform linux/amd64 -t localhost/x4-authority-provider:internal "$context"
```

Docker can use the same context and definition with
`docker build --platform linux/amd64 -f "$context/Containerfile" -t x4-authority-provider:internal "$context"`.
Both stages use the official Ubuntu 24.04 image. The build stage seals the
Linux UDP module from the kit's C source. The runtime stage verifies the
module seal and loads it through the runtime linker during the build. It
runs as UID 1000 and contains Xvfb and Mesa lavapipe.

The image's default command starts the persistent OCI operator. An actual
provider run needs the mounts and environment below.

## Run the provider

Prepare an owner-only writable state directory with an empty `runs`
subdirectory. Use a licensed GOG directory containing `X4` and a separately
restored format-3 portable checkpoint source. Keep all three outside the image.

```sh
install -d -m 700 "$state" "$state/runs"
podman run --name x4-authority-provider --rm --init \
  --userns=keep-id --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --tmpfs /tmp:rw,nodev,nosuid,mode=1777 \
  -p "$public_port:$container_port/tcp" \
  -v "$game:/game:ro" \
  -v "$source:/opt/x4-authority-test-server/.local/source:ro" \
  -v "$state:/opt/x4-authority-test-server/.local/state:rw" \
  -v "$state/runs:/opt/x4-authority-test-server/.local/history:ro" \
  --env-file "$private_environment_file" localhost/x4-authority-provider:internal
```

Set `X4_PORT` to the container TCP port and `X4_PUBLIC_HOST` to the LAN address
or DNS hostname that players enter. Set `X4_PUBLIC_PORT` if forwarding uses a
different public port. In the owner-only environment file set either
`X4_PASSWORD` to a nonempty password of up to 128 UTF-8 bytes or set
`X4_ALLOW_OPEN=1` for explicitly open access. Keep the environment file outside
the image and under the operator's control. Container administrators can
inspect container environment settings.

Players enter the public host, public port and password in the multiplayer
menu and confirm the server's first certificate fingerprint. The container
prints that SHA-256 fingerprint and keeps its certificate and private key
under `state/identity`. Keep that directory with the world when restarting.
Changing the password changes the tunnel key immediately for the next run.
The certificate fingerprint stays the same. In open mode, anyone who can
reach the server can attempt to join.

Set `X4_AUTHORITY_GOG_FSR1_PERFORMANCE=1` to request stock FSR 1 Performance
for the disposable GOG software-rendered profile. Omit it for the default.
See [provider rendering settings](../../docs/AUTHORITY-SERVER-PACKAGE.md#gog-on-a-headless-container-host).

Set `X4_WRITE_INVITATION=1` only if a V2 invitation file is needed for a
compatible external pilot. The owner-only `invitation-v2.json` in the run
directory contains an active credential. Normal menu joins need no file.

Stop the container normally and allow enough time for the provider to finish
its final checkpoint. For example, use `podman stop -t 180 x4-authority-provider`.
Reuse the same mounts for a cold restart. The operator verifies the history
through the read-only alias, selects the last confirmed checkpoint and
runs preflight before reserving a new run under its exclusive lock. An
unclean run blocks startup until the world history is recovered.
