# Working on nspanel-linux

Read [README.md](README.md) for supported revisions and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the boot path and code map.

- The reproducible build in this tree targets the 86P. The maintainer's 120P runs Linux. Its working build files and install procedure still need to be imported. Never assume that the common USB ID or GPT layout makes the images interchangeable.
- Host tools are under `tools/` and talk to `rkdeveloptool`. Running a flash/restore command can write to a connected device. Use `--help` and the stock restore tool's `--dry-run` for local checks. Verify any writes on a device you are authorized to modify.
- Follow the same path as a reader: [build](docs/BUILD.md), [backup and install](docs/INSTALL.md), [set up](docs/SETUP.md), then [troubleshoot](docs/RECOVERY.md). Keep board-specific commands in the corresponding model guide.
- Keep generated images, stock dumps, vendor identity material, SSH credentials and actual Home Assistant or MQTT settings outside Git. Use reserved example hostnames in documentation. See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for local validation and release checks.
- Mark Linux boot, peripheral support and recovery as verified only for hardware and images that were actually tested. A build or simulated host-tool test does not establish that a panel boots.
