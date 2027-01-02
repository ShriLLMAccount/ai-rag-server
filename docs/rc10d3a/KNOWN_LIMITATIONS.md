# What RC10D.3A does not do

## Limits of what was built

1. **Copying the data directory is not a restore.** Who copies the directory of an older snapshot of the disk over the present one, or starts a virtual machine from an old image, brings its passwords back without a wait. Nothing in the data says that it is old. Use `airagctl restore`.
2. **Versions before this one do not know the wait.** They let nobody in who waits. But if such a version makes a restore *itself*, it does it by its own rules: passwords of the backup are valid at once, they stay valid when it undoes that restore, and this version then finds nothing that would tell it. Tried with the real RC10D.2C. It needs access to the machine, and that version prints its warning about passwords. So: restore with the newest version that you have.
3. **Data that an older version has moved aside or restored** before the upgrade lacks the note by which passwords are recognised. Undoing such a restore lets those wait that differ on both sides. Nobody is let in by mistake, but somebody may have to confirm once more than necessary.
4. **A clock that jumps.** If a computer without a battery for its clock starts in the past and is corrected later, sessions from in between are kept. The other way round (set back by more than five minutes) everybody has to sign in again, and workers have to register anew.
5. **The limits for failed sign-ins are in the memory of the server.** A restart forgets them. Somebody behind the same address who knows a name can lock that name for five minutes at a time.
6. **An answer that is being written goes on** when its session ends. It is saved for the account, not shown to anybody else. Work ends with the *account*, not with the session.
7. **A request that has begun** with the rights of an administrator ends with them. Pushes and workers are looked at again at the decisive moment; the other routes are a matter of milliseconds.
8. **Drafts on a shared device.** After a session has expired, drafts stay in the tab until the same person comes back or another one signs in. Meanwhile somebody with developer tools can read them. *Sign out* removes them at once: it is the button for shared devices.
9. **Text in an open dialog** is lost when the session ends. Drafts of messages and files that are open in the editor are not.
10. **One credential for pushing.** Whoever may push, pushes in the name of the owner, to everything that the credential can write to, except `main`, `master` and `release/*`. Give it the narrowest rights that your host offers.
11. **Removing an account cannot be undone,** and the one who gets its things can read them. Backups made before still have the account.
12. **No page for accounts**, no second factor, no sign-in by another service, no roles besides the two. None of it was asked for.
13. **Who has the machine has everything.** That is the way back in, and it means that the protection of the host is the protection of the accounts.

## What was not tested

* The laptop of the owner, ARM64 outside of GitHub's machines, a loss of power, a real second person at a real shared device, browsers other than Chromium.
* A push to a real host: every test uses a repository made on the spot and catches what would be sent. The application was never given a real credential.
* Real providers and real workers on other computers.

## For RC10D.3B (what leaves the computer)

* CLAUDE-017: a push does not look at the class of the project. `GitService.push` now has a place where permission is asked twice (`permitted()`); the class belongs there.
* CLAUDE-006, CLAUDE-082: providers that were removed from the file stay approved, and an older form gives a permission back. The pattern of `ChangedMeanwhile` (compare inside the transaction what the decision was based on) fits.
* CLAUDE-085, CLAUDE-015, CLAUDE-021.
* `X-AIRAG-User` and the answer 409 `other_user` are there for other pages that show an old state.

## For RC10D.3C and later

* CLAUDE-032, CLAUDE-069; other writes that hold up the server.
* The page `Who would be asked` can show the answer to a choice made before the last one, if two answers overtake each other (`frontend/static/js/routing.js`, `draw`). Seen once in a test under load; the test waits for the right answer now, the page was not changed.
* Applied patches keep their originals for ever, as the owner decided. Nothing expires.
