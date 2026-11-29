#!/bin/sh
# Builds the two tiny Swift sensor readers on first run, then starts the server on port 8777.
cd "$(dirname "$0")" || exit 1
[ -x stream ] || swiftc -O stream.swift -o stream || exit 1
[ -x ble ] || swiftc -O ble.swift -o ble || exit 1
exec python3 server.py
