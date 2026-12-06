---
id: T-20261206-6351
title: A hundred guests on one Wi-Fi address can join only ten a minute
area: rooms
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane rooms, 2026-12-06
commit:
---

rooms/guessing.py counts every join from an address against JOIN_PER_IP (10 a minute, src/selecta/rooms/limits.py), right code or wrong. At a party where every phone shares the venue or house Wi-Fi, the eleventh guest to scan in the first minute is refused and has to wait. Taps already have wide per-address windows for exactly this (TAP_PER_IP 600). Good looks like: a right-code join from an address is limited per room rather than per address (or a much wider per-address window for joins that hit a live room), while misses keep the tight guessing rules; a test joins 100 guests from one address within a minute.
