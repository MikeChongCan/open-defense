# Keychain marker proof

Run on a QA Mac in an unlocked, disposable local account. Record the Mac model,
macOS version, runner policy, and signing configuration. Use the same fixture
binary inside and outside the runner. Use only a trusted runner that passes
standard input, standard output, standard error, and the child's exit code.
The runner receives the fixture path and its arguments after its own arguments.

Build and run the outside controls from the repository root.

```sh
mkdir -p .build
clang -fobjc-arc -Wall -Wextra -Werror \
  -framework Foundation -framework LocalAuthentication -framework Security \
  tests/proof/keychain/main.m -o .build/keychain-proof
.build/keychain-proof
```

Run again with the test sandbox.

```sh
.build/keychain-proof -- "$PWD/tests/proof/run" keychain
```

The fixture creates one temporary marker at a time and deletes it before
moving to the next store. Every query uses the fixture service and a new
random marker ID. The read check compares its own synthetic bytes in memory. It does not log
item data. Both APIs run with authentication prompts disabled. The login check targets the
standard login Keychain path. A custom login Keychain path can make this
check unavailable. The data-protection check can require a code signature
and an entitlement for a dedicated test access group. A missing entitlement,
locked Keychain, failed outside check, or unexpected runner status is unknown.
If either outside check succeeds, record it even if the other store is
unavailable.

- Exit 0 means both markers were visible before and after the runner, and
  both child queries reported item not found or no access for item.
- Exit 1 means at least one child could see its marker while both outside
  controls for that store succeeded.
- Exit 2 means the evidence is incomplete, including when no runner is
  supplied. A cleanup error prints the exact marker ID for the QA operator.

Use the per-store result lines when one store succeeds and the other is
unknown. The result covers only these planted test items under the supplied policy.
Let the runner finish so the fixture can clean up. Forced termination or
power loss can leave a test marker in the disposable account.
