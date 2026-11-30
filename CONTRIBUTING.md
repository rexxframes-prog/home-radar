# Contributing

Thanks for helping. Home Radar stays small on purpose: Python standard library on the server, plain Swift for the readers, one HTML file for the map. Please keep it that way, with no new dependencies unless there is no other route.

## Start here

- **Questions and setup help:** [Discussions](https://github.com/rexxframes-prog/home-radar/discussions), not issues.
- **First contribution:** pick an issue labelled [`good first issue`](https://github.com/rexxframes-prog/home-radar/labels/good%20first%20issue) and comment that you're on it.
- **Bigger change:** open an issue first so we agree on the shape before you write it.

## Running it

```sh
DEMO=1 python3 server.py   # any OS, simulated sensors
./run.sh                   # macOS, real WiFi + Bluetooth
```

## Before you open a pull request

1. `DEMO=1 python3 server.py` starts and the map loads at http://localhost:8777.
2. Your diff has no real data: no `house.json`, MAC addresses, device names or IPs. Use `house.example.json` for examples.
3. One change per pull request, with a short note on how you tested it.

By contributing you agree your work is released under the [MIT License](LICENSE).
