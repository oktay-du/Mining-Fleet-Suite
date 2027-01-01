# Mining Fleet Suite on Debian

Install the downloaded package from its containing directory. APT resolves the listed runtime dependencies.

```sh
sudo apt install ./mining-fleet_0.1.5-5_all.deb
mining-fleet commands
```

For an MCP client, configure `/usr/bin/mining-fleet` as the command and `mcp` as the only argument. This launches the server over standard input and output. No daemon runs at boot.

Use `mining-fleet status` for local state, `mining-fleet --help` for worker actions and `mining-fleet commands` for the read-only suite adapter. A configured worker can be started and stopped from the CLI. MCP does not control miners. No miner, driver or background service is installed. Check your payout settings before enabling mining.

## Build from this checkout

Use a clean Git checkout on Linux with Python 3.11 or newer, Git and dpkg-dev. Run as an ordinary user. Use an empty destination and install the listed package dependencies before running the isolated CLI and MCP check.

```sh
python3 -IB packaging-deb/build.py dist
python3 -IB packaging-deb/check.py dist/mining-fleet_0.1.5-5_all.deb
```

Use `sudo apt remove mining-fleet` to remove the package. Your account's settings and data remain on disk.
