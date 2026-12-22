# Stress test: hotel.py (v1), hotel_v2.py (v2), hotel_v3.py (v3) on the fake hotel

Every day was played 3 times per version, with Gemini off (keyword rules only).
The fake hotel's timing and random failures vary between rounds, so the table shows
averages, with each round's result in brackets. Full logs: one file per day, version and round.

| Day | Version | Guests left without a room | Moves | Problems | Guests lost (times) |
|---|---|---|---|---|---|
| standard | v1 | 1.0 (1, 1, 1) | 5.0 (5, 5, 5) | 1.0 (1, 1, 1) | Ivy Lam ×3 |
| standard | v2 | 1.0 (1, 1, 1) | 4.7 (5, 5, 4) | 1.0 (1, 1, 1) | Max Ode ×2, Zoe King ×1 |
| standard | v3 | 0.0 (0, 0, 0) | 4.0 (4, 4, 4) | 0.0 (0, 0, 0) |  |
| crunch | v1 | 3.3 (3, 3, 4) | 4.3 (4, 4, 5) | 5.0 (5, 5, 5) | Ivy Lam ×3, Max Ode ×3, Rosa Singh ×3, Zoe King ×1 |
| crunch | v2 | 3.3 (3, 3, 4) | 4.3 (3, 4, 6) | 5.0 (5, 5, 5) | Ivy Lam ×3, Max Ode ×3, Sam Ito ×3, Zoe King ×1 |
| crunch | v3 | 3.3 (4, 3, 3) | 4.3 (5, 4, 4) | 5.0 (5, 5, 5) | Ivy Lam ×3, Max Ode ×3, Zoe King ×3, Eve Clark ×1 |
| closures | v1 | 2.0 (2, 2, 2) | 5.7 (6, 6, 5) | 3.0 (3, 3, 3) | Ivy Lam ×3, Max Ode ×3 |
| closures | v2 | 2.0 (2, 2, 2) | 4.7 (5, 5, 4) | 3.0 (3, 3, 3) | Ivy Lam ×3, Max Ode ×3 |
| closures | v3 | 2.0 (2, 2, 2) | 4.0 (4, 4, 4) | 3.0 (3, 3, 3) | Ivy Lam ×3, Max Ode ×3 |
| late_rush | v1 | 4.7 (5, 5, 4) | 4.7 (5, 5, 4) | 5.7 (6, 6, 5) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Omar Diaz ×2 |
| late_rush | v2 | 5.0 (5, 5, 5) | 4.0 (4, 4, 4) | 6.0 (6, 6, 6) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Omar Diaz ×3 |
| late_rush | v3 | 5.0 (5, 5, 5) | 3.0 (3, 3, 3) | 5.0 (5, 5, 5) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Pablo Ruiz ×3 |
| flaky | v1 | 1.0 (1, 1, 1) | 4.0 (4, 4, 4) | 1.0 (1, 1, 1) | Ivy Lam ×3 |
| flaky | v2 | 1.0 (1, 1, 1) | 5.0 (5, 5, 5) | 1.0 (1, 1, 1) | Max Ode ×3 |
| flaky | v3 | 0.0 (0, 0, 0) | 4.0 (4, 4, 4) | 0.0 (0, 0, 0) |  |
| repair_rush | v1 | 1.0 (1, 1, 1) | 5.0 (5, 5, 5) | 1.0 (1, 1, 1) | Ivy Lam ×3 |
| repair_rush | v2 | 1.0 (1, 1, 1) | 4.7 (5, 5, 4) | 1.0 (1, 1, 1) | Max Ode ×3 |
| repair_rush | v3 | 0.0 (0, 0, 0) | 4.0 (4, 4, 4) | 0.0 (0, 0, 0) |  |
| chaos | v1 | 6.7 (7, 7, 6) | 5.7 (6, 6, 5) | 7.7 (8, 8, 7) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Noor Haddad ×3, Pablo Ruiz ×3, Omar Diaz ×2 |
| chaos | v2 | 7.0 (7, 7, 7) | 5.0 (5, 5, 5) | 8.0 (8, 8, 8) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Noor Haddad ×3, Omar Diaz ×3, Pablo Ruiz ×3 |
| chaos | v3 | 6.0 (6, 6, 6) | 3.3 (4, 3, 3) | 7.0 (7, 7, 7) | Hana Sato ×3, Ivy Lam ×3, Lily Moss ×3, Max Ode ×3, Noor Haddad ×3, Pablo Ruiz ×3 |

## Problems the fake hotel reported, by run

**chaos, v1, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Omar Diaz left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v2, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Omar Diaz left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v3, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Pablo Ruiz left without a room (room None)

**closures, v1, round 1:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**closures, v2, round 1:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**closures, v3, round 1:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**crunch, v1, round 1:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Raj Patel still in closed room 203 at 10:00
- Rosa Singh left without a room (room None)

**crunch, v2, round 1:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 202 at 10:00
- Max Ode left without a room (room None)
- Sam Ito left without a room (room None)
- Stay Guest1 still in closed room 203 at 10:00

**crunch, v3, round 1:**
- Eve Clark left without a room (room 405)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Zoe King left without a room (room None)

**flaky, v1, round 1:**
- Ivy Lam left without a room (room None)

**flaky, v2, round 1:**
- Max Ode left without a room (room None)

**late_rush, v1, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Omar Diaz left without a room (room None)

**late_rush, v2, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Omar Diaz left without a room (room None)

**late_rush, v3, round 1:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Pablo Ruiz left without a room (room 104)

**repair_rush, v1, round 1:**
- Ivy Lam left without a room (room None)

**repair_rush, v2, round 1:**
- Max Ode left without a room (room None)

**standard, v1, round 1:**
- Ivy Lam left without a room (room None)

**standard, v2, round 1:**
- Max Ode left without a room (room None)

**chaos, v1, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Omar Diaz left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v2, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Omar Diaz left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v3, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Pablo Ruiz left without a room (room None)

**closures, v1, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**closures, v2, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**closures, v3, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**crunch, v1, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Raj Patel still in closed room 203 at 10:00
- Rosa Singh left without a room (room None)

**crunch, v2, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 202 at 10:00
- Max Ode left without a room (room None)
- Sam Ito left without a room (room None)
- Zoe King still in closed room 204 at 10:00

**crunch, v3, round 2:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Raj Patel still in closed room 203 at 10:00
- Zoe King left without a room (room None)

**flaky, v1, round 2:**
- Ivy Lam left without a room (room None)

**flaky, v2, round 2:**
- Max Ode left without a room (room None)

**late_rush, v1, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Omar Diaz left without a room (room None)

**late_rush, v2, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Omar Diaz left without a room (room None)

**late_rush, v3, round 2:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Pablo Ruiz left without a room (room 104)

**repair_rush, v1, round 2:**
- Ivy Lam left without a room (room None)

**repair_rush, v2, round 2:**
- Max Ode left without a room (room None)

**standard, v1, round 2:**
- Ivy Lam left without a room (room None)

**standard, v2, round 2:**
- Zoe King left without a room (room None)

**chaos, v1, round 3:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v2, round 3:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Omar Diaz left without a room (room None)
- Pablo Ruiz left without a room (room None)

**chaos, v3, round 3:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Noor Haddad left without a room (room None)
- Pablo Ruiz left without a room (room None)

**closures, v1, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**closures, v2, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 202 at 10:00
- Max Ode left without a room (room None)

**closures, v3, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)

**crunch, v1, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Rosa Singh left without a room (room None)
- Zoe King left without a room (room None)

**crunch, v2, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Sam Ito left without a room (room None)
- Zoe King left without a room (room None)

**crunch, v3, round 3:**
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Max Ode left without a room (room None)
- Raj Patel still in closed room 203 at 10:00
- Zoe King left without a room (room None)

**flaky, v1, round 3:**
- Ivy Lam left without a room (room None)

**flaky, v2, round 3:**
- Max Ode left without a room (room None)

**late_rush, v1, round 3:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)

**late_rush, v2, round 3:**
- Hana Sato left without a room (room None)
- Ivy Lam left without a room (room None)
- Kai Holm still in closed room 201 at 10:00
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Omar Diaz left without a room (room None)

**late_rush, v3, round 3:**
- Hana Sato left without a room (room 305)
- Ivy Lam left without a room (room None)
- Lily Moss left without a room (room None)
- Max Ode left without a room (room None)
- Pablo Ruiz left without a room (room 104)

**repair_rush, v1, round 3:**
- Ivy Lam left without a room (room None)

**repair_rush, v2, round 3:**
- Max Ode left without a room (room None)

**standard, v1, round 3:**
- Ivy Lam left without a room (room None)

**standard, v2, round 3:**
- Max Ode left without a room (room None)

