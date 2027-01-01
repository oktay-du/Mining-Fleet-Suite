# Security and release checklist

Publish the tracked source tree only. Keep ~/.mining-suite private. It contains local SSH settings, generated profiles, logs, payout identifiers, installed binaries and measurements. Review the staged diff before publishing.

Downloads use GitHub stable releases from [XMRig](https://github.com/xmrig/xmrig), [SRBMiner](https://github.com/doktor83/SRBMiner-Multi), [OneZeroMiner](https://github.com/OneZeroMiner/onezerominer) and [lolMiner](https://github.com/Lolliedieb/lolMiner-releases). The downloader requires GitHub's SHA-256 digest, extracts the selected executable and records its local hash. This checks integrity against the release host. It cannot prove publisher trustworthiness. Releases requiring companion files need separate review. Each miner has its own license.

Verify host fingerprints and use individual SSH accounts. Keep remote management on trusted networks. Never enter private keys, passwords, API secrets or seeds into pool fields. Treat all remote configuration as sensitive.

The suite disables XMRig MSR writes and SRBMiner MSR tweaks. It does not install WinRing0. See [Microsoft's driver advisory](https://support.microsoft.com/en-us/windows/security/threat-malware-protection/microsoft-defender-antivirus-alert-vulnerabledriver-winnt-winring0).

Choose a project license and supply a private security contact before release.

Use a dedicated etcd cluster. Client certificates identify trusted participants. The editor role coordinates application writes and does not restrict a compromised client with direct write access. Restrict access to the LAN and revoke lost keys. Never publish the contents of the local configuration directory.

A kernel module has full system privileges. Review its pinned source and test compatible hardware with a recovery route. The driver installer leaves the system binding unchanged. Windows project links are informational only. No firmware or boot protections are changed.

## Private R3 follow-up

The Windows executables in the review archive are unchanged historical inputs. Rebuild both on isolated Windows x64 with reviewed CPython 3.14.11 and updated native dependencies. Review all new native files, layout changes, certificates, origin and redistributable terms before use. Never relax the layout check to make a build pass.

Keep the application, node executable, system tools, SSH settings, known hosts and ~/.mining-suite writable only by trusted principals. An attacker controlling both binaries and local digests can replace both. Review external publisher signatures independently before running optional downloads. GitHub digests alone do not authenticate a publisher. No bundled miner or automatic miner execution during installation.

The optional ssh.conf accepts Host, HostName, User, Port, IdentityFile, IdentitiesOnly, HostKeyAlias, AddressFamily, UserKnownHostsFile and ServerAliveInterval/ServerAliveCountMax separated from values by whitespace. Protect the system and account OpenSSH configuration too. Command proxies, connection sharing and forwarding are disabled by command-line options. Revalidate any existing aliases before rollout. Never grant unrestricted sudo for Python, file utilities or service management. Privileged features require separate local review. Use only synthetic tests.

## Execution policy for the third private review

Use the explicit update action or verify retained originals offline with migrate.py as described in README.md. Never use the local manifest as a source of trust for the supplied digest. A new local receipt is created only after archive verification. An existing node can be confirmed offline using an independent executable digest. Otherwise register it locally. A modified versions.json or node.json cannot authorize a replacement on its own. These files and the separate receipts still rely on the local account and filesystem permissions. A compromised account can rewrite both. There is no independent publisher signature check. Do not run an optional third-party program without separately confirming its origin.

Use explicit host names or reviewed aliases in ~/.mining-suite/ssh.conf. Without this file the suite uses OpenSSH -F none to avoid implicit command hooks. Copy only the required supported settings from existing aliases. Command-bearing configuration, shell expansion, proxies and shared control sockets are not supported. Recheck the known-host file and effective destinations locally. The restricted environment preserves SSH_AUTH_SOCK for local authentication and disables forwarding.

The Linux driver session now rechecks installed artifacts, group membership and recovery parameters. Existing root-owned helpers need review and replacement before use. Never permit arbitrary Python or install commands via sudoers. The application checks its own arguments. Those checks cannot constrain a user who already holds broad sudo privileges. Native Windows ACLs, COM registrations, Windows DLL resolution, remote accounts, service definitions and the running kernel require independent verification.
