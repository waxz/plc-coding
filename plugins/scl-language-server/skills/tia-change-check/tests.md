# Test scripts

A test script is a `.txt` file with one step on each line. It runs in **simulated time** on PLC Proof, the simulator on this machine. The program starts afresh for each script.

```
# start and hold: a comment begins with # and a space
set "Cmd".start = true
wait 0.1
set "Cmd".start = false
expect "Motor_DB".running == true
expect "Motor_DB".speed ~ 600 +- 5 within 10
expect "Status".alarm == false within 0
```

| Step | Meaning |
|---|---|
| `set NAME = VALUE` | writes a variable: `true`, `false`, `12`, `16#FF` as `0xFF`, `1.5` |
| `wait S` | lets S seconds pass; a plain number, not `500ms` |
| `expect NAME OP VALUE` | OP is `==`, `!=`, `>`, `>=`, `<` or `<=` (one `=` is an error) |
| `expect NAME ~ V +- T` | V, give or take T: for Real values |
| `… within S` | passes as soon as it is true, at the latest after S seconds |

- **An `expect` without `within` waits up to 1 second.** To check the value as it is now, write `within 0`.
- **To prove that something stays,** wait first and then check with `within 0`. One `expect` proves only that it was true once.
- **Names are those of `list_variables`:** `"DB".member`, `"DB".struct.member`, `"Tag"`. Array elements count from 0, whatever bounds the array declares.

## Where a script goes

- **One PLC in the project:** in `tests/`.
- **Several PLCs:** in `tests/<PLC's name>/`, or in that PLC's own folder. A script elsewhere belongs to no PLC and is refused.

## What makes a good one

- Test what the block has to do, also at its limits, and what must not happen.
- Set inputs, then check outputs. An input that the program itself writes each cycle (a tag that another block fills) does not keep what `set` gave it.
- Give ramps and timers some room with `within`. The cycle here is 10 ms; a real CPU's varies.
- Never change a test only so that it passes. If the expectation was wrong, say so to the person.
