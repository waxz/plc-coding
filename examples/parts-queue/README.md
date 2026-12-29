# Tracking parts: a first-in, first-out queue

Shows a ring buffer: an array of a data type, indices that go round with `MOD`, and structs assigned as a whole. An index error is the typical mistake here; Verify runs the tests with the sanitizer, which reports one with its line.

| File | Does |
|---|---|
| `src/PartsQueue.scl` | the queue, 8 places. A part too many is counted, not written over another |
| `src/Main.scl` | the reject gate follows the part that comes next |
| `tests/order.txt` | the data stays with its part |
| `tests/full_and_empty.txt` | past the end of the array, full, empty, and in and out in the same cycle |

Try it: leave out the second `MOD #SIZE`.
