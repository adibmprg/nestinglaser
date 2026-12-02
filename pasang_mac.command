#!/bin/bash
# Pemasangan SANOF di macOS (cukup sekali). Klik dua kali atau: bash pasang_mac.command
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo "Python 3 belum terpasang. Unduh Python 3.12 dari https://www.python.org/downloads/macos/ lalu jalankan lagi berkas ini."
  read -p "Tekan Enter untuk menutup..."; exit 1
fi
python3 -m venv .venv && source .venv/bin/activate && pip install --upgrade pip && pip install -r requirements.txt \
  && python -m pytest -q -p no:cacheprovider tests && echo "" && echo "SANOF siap. Buka dengan klik dua kali buka_sanof_mac.command"
read -p "Tekan Enter untuk menutup..."
