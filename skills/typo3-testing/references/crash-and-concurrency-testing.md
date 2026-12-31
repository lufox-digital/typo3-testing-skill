<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: Lufox Digital GmbH -->

# Crash and Concurrency Testing

Use this guide when a TYPO3 extension claims atomic writes, crash recovery or
correctness across overlapping requests. Ordinary logic fixes still use the
normal [TDD loop](tdd-discipline.md); they do not require a formal model.

## Choose the Claim and Persistence Boundary

Name the invariant, participating tables, connection and commit owner. For an
audited mutation, include the value, MM relations, audit row and integrity anchor
where the contract requires them to commit together. Assert stored state through
a fresh reader, not only calls on a transaction mock.

Resolve the connections actually used by the services. TYPO3 table mappings can
route writes to different connections; a transaction on one does not protect the
others. Test rejection of unsupported split mappings or enclosing transactions
if the implementation requires sole ownership. Releasing a savepoint is not an
outer commit, and locks must cover the final commit that makes writes visible.
Also test the supported successful path; rejecting every request is not atomicity.

Use the database engine and isolation level relevant to the claim. SQLite is
useful for a local persistence probe, but its passing result does not establish
MySQL/PostgreSQL locking behavior. Document the actual backend and configuration.
Listener database writes participate only if they use the same transaction.
Check external cache invalidations, emitted events and remote audit sinks
separately; a database rollback does not reverse those effects.

## Distinguish an Exception from Process Loss

An injected exception exercises catch/finally and compensation. Keep that test
for handled failures, then use a separate worker for abrupt termination:

1. Give the worker its own connection to the shared test database. Do not use a
   private `:memory:` database or a parent test transaction invisible to it.
2. Let the real writer signal after the relevant statement and before the next
   persistence step. Publish a complete marker atomically or use an IPC barrier;
   a fixed sleep is not evidence that the worker reached the boundary.
3. Bound the wait, reject bootstrap failure and require the worker to be alive
   before injecting process loss. On POSIX, verify the `SIGKILL` termination
   status. On other platforms record the actual termination mechanism and limits.
4. Reopen the database after the worker exits and assert the invariant, including
   durable related rows. Do not accept any nonzero exit as proof of a crash test.
5. Terminate remaining workers and clean up temporary state even if assertions
   fail. Keep the original failing run or a deliberately broken control.

If the guarantee covers every committed mutation, retain and inspect history.
After interrupting request A, let request B succeed and verify that A has not
become an unaudited committed version hidden behind B's correctly audited value.
A final-state assertion on B alone misses that failure.

## Coordinate Overlapping Requests

Use two requests with separate connections and observable barriers around the
contested boundary. Hold A at that boundary, start B and establish that B reached
its attempted write or lock acquisition; then release A. Bound both waits and
database lock timeouts, and propagate worker failures to the test process.

Assert the allowed durable outcomes and audit association for both requests.
Include failure of A after B succeeds when compensation could restore stale
state over B's committed value. Check that locks remain owned until the actual
outer commit, not merely a helper return or savepoint release. Avoid assertions
based solely on call order or a lucky scheduler interleaving.

### Repeat the test on MariaDB 11.8 and on PostgreSQL

Code that reads a row and writes it later in the same transaction meets a
different answer in each database when another request commits a change of that
row in between:

| Database and isolation level | Answer to the write of the first request |
|---|---|
| MariaDB from 11.6.2 on, for example 11.8, `REPEATABLE READ` (the default) | Error 1020, and the server rolls back the whole transaction, because `innodb_snapshot_isolation` is `ON` by default. |
| MariaDB 10.11 and 11.4, MySQL, `REPEATABLE READ` (the default) | No error. A value computed from the earlier read replaces what the other request stored. |
| PostgreSQL, `READ COMMITTED` (the default) | No error. A value computed from the earlier read replaces what the other request stored. |
| PostgreSQL, `REPEATABLE READ` | SQLSTATE 40001. Roll back and repeat the whole transaction. A rollback to a savepoint keeps the old snapshot, so the write fails again. |
| SQLite | It locks the whole database instead of rows, so it cannot show any of these answers. |

At every isolation level, PostgreSQL rejects each further statement of the
transaction after an error, until a rollback to a savepoint or of the whole
transaction. `COMMIT` is the exception: it reports no error but rolls back. Code
that catches the error and commits therefore loses its changes without a message,
so assert the stored row.

A green run on MariaDB 11.4 therefore says nothing about this conflict on 11.8.
Run the test on each server database that the extension supports, and name the
version, for example:

```bash
Build/Scripts/runTests.sh -s functional -d mariadb -i 11.8
Build/Scripts/runTests.sh -s functional -d postgres -i 16
```

Skip the test on SQLite with `markTestSkipped()`. The group `not-sqlite` alone is
not enough: of the suites in the `runTests.sh` of this skill, only
`-s functional` leaves that group out.

1. Let the code under test open its transaction on connection A and read the row
   with a plain `SELECT`. Without this read there is no snapshot, and MariaDB
   reports no conflict.
2. Before that code writes, change the same row on connection B and commit, for
   example from a DBAL middleware or from the test double of a service that the
   code calls in between. Create B with `DriverManager::getConnection()`:
   `ConnectionPool` returns the same object for the same connection name, so the
   change would land inside the transaction of A. Two connections in one process
   are enough for this order. Use two processes for the order in which B has to
   wait for a lock of A, because a single process would wait for itself.
3. Let the code write the row on connection A. Assert the stored row through a
   fresh connection, and assert the result that the caller of the code gets.
4. On MariaDB from 11.6.2 on, assert that `SELECT @@innodb_snapshot_isolation`
   returns 1. With 0, the run does not test error 1020. On 10.11 and 11.4 the
   default is 0, and the test looks for the lost change there.

Doctrine DBAL 4.4 has no exception class for error 1020. It arrives as a
`DriverException` with the code 1020, and a `catch (RetryableException)`, which
handles a deadlock, misses it. DBAL also still counts the transaction as open
after the server has ended it. Code that catches the error and goes on writes the
rest outside the transaction, so let the error reach the place that repeats the
whole transaction.

That place has to own the outermost transaction. Inside a nested
`transactional()`, the server has removed the savepoint together with the
transaction, and the attempt of DBAL to roll back to it fails. The caller then gets
a `DriverException` with the code 1305, and 1020 is only in the chain of
`getPrevious()`. The connection keeps its nesting level, so each further
transaction on it fails with 1305 too. The place that repeats therefore searches
the whole chain for 1020, calls `close()` on the connection, and then repeats the
outermost transaction: DBAL connects again by itself. Measured with DBAL 4.4.5 and
MariaDB 11.8.10. Test this case as well when the code can run inside a transaction
of its caller.

To avoid the error, make `SELECT … FOR UPDATE` of the row the first read in every
transaction that changes the row. A second locking read then waits. A plain
`SELECT` does not wait, so a transaction that starts with one can still get the
error on its later write. SQLite has no `FOR UPDATE`, and `forUpdate()` of the DBAL
query builder throws an exception there, so leave the lock out on that platform.

With this lock, the test in one process blocks itself: B waits for A, and A cannot
go on. Change the test together with the fix. Run the same code as the second
request B in a second process, so that B also reads the row with `FOR UPDATE`. Set a
lock timeout on B that is longer than A needs to commit, for example 10 seconds, so
that a defect ends the test instead of blocking it (`innodb_lock_wait_timeout` on
MariaDB and MySQL, `lock_timeout` on PostgreSQL, which waits without a limit by
default). Check that B waits, then let A commit. Assert that B then finishes and that
the stored row contains both changes, for example a counter that both requests
increased by one.

On PostgreSQL with `REPEATABLE READ`, the first transaction of B fails: its snapshot
is older than the commit of A, so its `SELECT … FOR UPDATE` ends with SQLSTATE 40001
as soon as A commits. Assert there that the code of B repeats its whole transaction and
then finishes. After that, assert that the stored row contains both changes.

Case: an extension with a green suite failed with error 1020 when a write met
another access to the same row, and a renewed OAuth refresh token could be lost.

### Sweep the interleavings of a check followed by a write

For code that reads rows, asks a remote service and then writes, one chosen
interleaving misses most of the windows. Run the first action once per
position and put the complete second action in front of position N, on its own
connection to the same SQLite file:

1. Add a Doctrine DBAL middleware that counts the statements of the first
   action and also each `Beginning transaction` message
   (`Doctrine\DBAL\Logging\Middleware` with a small logger is enough; it logs
   before it executes). Let the test double of the remote service increase the
   same counter before it answers, so that the position in front of the remote
   call is swept too. With the ORM, the position in front of
   `Beginning transaction` is the window between the last read and the writes
   of `flush()`.
2. For N = 1 to the last position, seed the database, start the first action,
   and run the second one when the counter reaches N, if no transaction is open
   at the driver. Track this in the logger: open after `Beginning transaction`,
   closed after the commit or rollback. Do not use
   `Connection::isTransactionActive()`: it is already true when
   `Beginning transaction` is logged, so the most important window would be
   skipped. Record a position inside a transaction as skipped, not as passed.
3. Group the runs by final rows and result. Each group that breaks the
   invariant names the position in front of which it happens.
4. Run the same sweep on the code before the fix. It has to show the defect.

This is deterministic and finds the windows, but not lock behavior. Test the
skipped positions inside a transaction with two processes.

**A stubbed entity manager hides two defects of this class.** Doctrine returns
the loaded entity again from a later `findBy()` and does not update it, so
field values that another request changed stay invisible until `refresh()`. The
query itself still runs: new rows appear, and rows that were deleted or no
longer match are missing. And when `flush()` is a stub without an effect, a
test passes although the code never saves.

1. Let the stub keep a stored copy that `flush()` writes and `refresh()` reads.
2. Let `findBy()` select the rows by the stored copy, so that a row that is
   deleted or no longer matches is missing. For the same row it returns the
   same entity object each time, with its old field values.
3. Let the test change the stored copy between the first read and `refresh()`,
   as the other request does.
4. Remove the `flush()` call and the `refresh()` call from the code under test,
   one at a time, and watch a test fail each time.

## Report the Evidence at Its Actual Scope

Record the implementation revision, backend, tested boundary/interleaving,
commands and outcomes. Report unexecuted configurations as unverified. Run the
extension's functional suite through `Build/Scripts/runTests.sh -s functional`
with its required PHP/database settings; the repository's CI is authoritative.

A finite model can help explore orderings when that specific guarantee needs
it. Validate intended counterexamples and reachable successful operations, then
translate useful traces into implementation tests when that work is in scope.
Report model assumptions and bounds separately from runtime results; neither a
green model nor these tests provide a refinement proof of the PHP implementation.

## Sources

- [MariaDB `innodb_snapshot_isolation`: defaults per version, error 1020 and rollback](https://mariadb.com/docs/server/reference/sql-statements/transactions/set-transaction#innodb_snapshot_isolation)
- [TYPO3 ConnectionPool and table mappings](https://api.typo3.org/main/classes/TYPO3-CMS-Core-Database-ConnectionPool.html)
- [Doctrine DBAL transaction nesting](https://www.doctrine-project.org/projects/doctrine-dbal/en/4.3/reference/transactions.html#transaction-nesting)
- [Python process termination and return codes](https://docs.python.org/3/library/subprocess.html#subprocess.Popen.kill)
