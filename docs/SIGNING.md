# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

**State:** prepared, not active. The project still has to be accepted by SignPath Foundation. Until then the installer is not signed, Windows warns when you open it, and no file here claims a signature.

## What is signed

`JarvisSetup-<version>.exe`, and nothing else. GitHub builds it from the source of a tagged release ([installer.yml](../.github/workflows/installer.yml)), installs it, uses it, updates it, and removes it on a clean Windows. Only then it goes to SignPath, which checks that it really came from that build. Python, Ollama, and the other parts the installer fetches are signed or published by their own projects, not by this one.

The Android app is signed with the project's own key, which every Android app needs. Android only accepts an update signed with the same key.

## Who does what

| Role | Who |
|---|---|
| Committers and reviewers | [PreeyasTumulu](https://github.com/PreeyasTumulu) |
| Approvers, who say yes to each release by hand | [PreeyasTumulu](https://github.com/PreeyasTumulu) |

Changes from anybody else come as pull requests and are reviewed before they are merged. Everyone with one of these roles signs in to GitHub and SignPath with a second factor.

## Privacy

This program does not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. The one exception can be switched off: an installed Jarvis asks GitHub once a day which version is the newest. [PRIVACY.md](PRIVACY.md) lists every service Jarvis can talk to, when, and what it gets.

## Check a file yourself

Right-click the file, Properties, Digital Signatures: the name is "SignPath Foundation". Or in PowerShell:

```powershell
Get-AuthenticodeSignature .\JarvisSetup-2.2.0.exe | Format-List Status, SignerCertificate
```

If a signed file does something it should not, tell SignPath (support at signpath.io) and this project ([SECURITY.md](../SECURITY.md)).

## Setting it up (once, by the owner)

1. A release with the installer attached has to exist first. SignPath Foundation signs what is already published in that form.
2. Turn on two-factor sign-in on GitHub, then apply at [signpath.org](https://signpath.org/).
3. After they say yes: a project `jarvis` with this repository, the trusted build system "GitHub.com", an artifact configuration with the contents of [signpath.xml](../packaging/signpath.xml), and a signing policy `release-signing` that asks you each time.
4. In this repository's settings, under "Secrets and variables", "Actions": the variable `SIGNPATH_ORGANIZATION_ID`, and the secret `SIGNPATH_API_TOKEN` of a SignPath user who may only submit.
5. The next release waits for your yes at SignPath, for up to five hours, and attaches the signed file.

For the Android app: `uv run python scripts/android_key.py` makes the key and says where to put it. Keep a copy of that file somewhere safe. If it is lost, everybody has to uninstall the app to get the next version.
