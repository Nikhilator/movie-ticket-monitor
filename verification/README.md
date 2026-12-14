# Verification mode

From the repository root:

```bash
python verification/simulate_availability.py
```

The script starts a local fake ntfy HTTP endpoint and verifies:

1. A new showtime with rows B–F creates exactly one alert.
2. The same availability snapshot is deduplicated.
3. Row A opening creates a second alert containing row A and seats 7–8.
4. Repeating row A does not alert again.
5. A sold-out transition followed by availability creates one reopen alert.
6. ntfy delivery is recorded as delivered.
7. BookMyShow and District companion intent URI routes are constructed.

No provider or public ntfy request is made by this test.
