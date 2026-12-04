# Managed purchase, text-mail and moderation settlement

`--gameplay-settlement HTTPS_ORIGIN` runs one dedicated real-backend case. It is
CLI-only and does not expand the default backend gate. The fixture requires its
disposable `ANIMALTOWN_TEST_CONNECTION`, ordinary HTTPS/WSS certificate trust,
and the existing gameplay settings. Its overall cancellation limit is 180
seconds; existing HTTP, gameplay-command and navigation bounds remain in force.

The original home has four distinct private profiles and selected profile 1;
its destination has different seed and town identities. An actual received shop
snapshot supplies the paid offer before the purchase command. The real matching
receipts for that purchase and resident text-only mail, including identical-ID
lost-reply retries, feed the independent private `GuestGameplayReturnOracle`.
Returned inventory never supplies its own expectations.

A separate moderation segment selects a real received sender/cursor, confirms
mute, observes hidden delivery with advancing reliable progress, then confirms
unmute and delivery of a new message without restoring the hidden one. It
reports only the earlier received message, retries the same operation, rejects
wrong-sender/zero evidence, and checks that moderation did not change inventory.
The owned database must retain exactly one queued mail and one report containing
only that selected text.

With the existing restart-owner environment configured, the fixture requests
one real backend restart against the same database. It observes only this
disposable host's actual database-clock lease expiry or strictly newer epoch,
then still requires real WSS seats and a newer writer epoch. The original
purchase, mail and report IDs must return their original successful receipts.
Restart is optional for standalone use: a run with `restart=False` provides no
restart coverage and must never be reported as such.

The actual settlement is retried, downloaded in bounded pages, fingerprinted,
verified with the production streaming decoder, and independently decoded as a
committed split save. The private oracle checks all protected profiles and
identities. The actual private save publication/reload must reproduce the staged
bytes before publication acknowledgement and its identical retry advance the
card head exactly once. No job or reward action is executed.

The changed dedicated case passed 52 checks in 30.6756344 seconds against frozen
source `a44cda3532074a46e53c1bbe27aad5cec16097e8`, with one actual acknowledged
backend restart and ordinary trusted HTTPS/WSS. The existing private oracle's
48 checks and ordinary 5,259 host checks also passed; final compilation had zero
warnings and errors. These are managed software observations, not console,
physical hardware, public card-witness or release-qualification results. Private
cards and credentials stay outside the bounded outcome summary.

Both earlier failed attempts remain recorded. Attempt 1 stopped at registration
in 3.736351 seconds: the fixture generated a 17-character account name for the
existing 16-character limit; the suffix now fits that limit. Attempt 2 completed
the initial commands and acknowledged a restart, then failed before the new
WSS Pong in 23.2385078 seconds. The underlying remote-close cause is unknown.
The added read-only lease-readiness boundary does not prove or relabel that
historical cause and changes no production lease or admission rule.
