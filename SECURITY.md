# Security

DragonControl | by Leksa667 from Netari

## Reporting a vulnerability

Please **do not open a public issue** for a security vulnerability. Use
GitHub private reporting: the repository's **Security** tab →
**Report a vulnerability**.

Include the version (`dc --version`), the Windows version, steps to reproduce
and the impact.

## Scope

DragonControl is designed to link two PCs owned by the same person. Once two
PCs are paired, each one has full control over the other: that is intended
behaviour, not a vulnerability. In scope: bypassing pairing, connecting
without the shared key, decrypting or tampering with traffic, escaping the
received-files folder, or controlling a PC whose sharing has been switched
off.
