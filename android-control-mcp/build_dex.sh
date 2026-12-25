#!/data/data/com.termux/files/usr/bin/bash
# Low-RAM (<5s, Android LMK / Shizuku safe) UiDaemon DEX builder for Termux
set -euo pipefail
cd "$(dirname "$0")"
rm -rf build && mkdir -p build
ecj -d build UiDaemon.java
dalvikvm -Xcompiler-option --compiler-filter=quicken -Xmx128m \
  -cp /data/data/com.termux/files/usr/share/dex/dx.jar \
  dx.dx.command.Main --dex --output=ui_daemon.dex build/
ls -lh ui_daemon.dex
echo "Built ui_daemon.dex successfully."
