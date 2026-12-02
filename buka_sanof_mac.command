#!/bin/bash
# Membuka antarmuka grafis SANOF di browser. Klik dua kali atau: bash buka_sanof_mac.command
cd "$(dirname "$0")"
source .venv/bin/activate && streamlit run app.py
