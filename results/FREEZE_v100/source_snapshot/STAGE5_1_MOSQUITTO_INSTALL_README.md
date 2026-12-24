# OriginRepair-MQTT Stage 5.1 — Mosquitto installer hotfix

This hotfix replaces only `INSTALL_MOSQUITTO_WINDOWS.ps1`.

Why: the earlier Stage-5 installer required `winget`. Some otherwise normal
Windows installations do not expose `winget`, so the research dependency should
not depend on it.

The revised installer:

- keeps the experiment pinned to Eclipse Mosquitto 2.1.2 x64;
- uses winget if available, but does not require it;
- otherwise downloads the official installer directly from mosquitto.org;
- checks the exact published file size (27,068,694 bytes);
- records SHA-256 and the Windows Authenticode status;
- uses Mosquitto's documented NSIS `/S` silent-install switch;
- may trigger one Windows UAC approval prompt;
- stops the optional default Mosquitto service after installation so C4A can
  run isolated broker processes using its generated configurations.

After extracting this ZIP over the project directory, run:

```powershell
.\INSTALL_MOSQUITTO_WINDOWS.ps1
.\RUN_ORIGINREPAIR_C4A.ps1
```

Do not rerun setup and do not delete previous `results` directories.
