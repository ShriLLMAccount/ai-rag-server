# Who can sign in after a recovery

A backup has the passwords of its time. One of them may have been changed since because somebody else knew it. On the same healthy machine the application can compare. Anywhere else nobody can know, and then **no password of the backup lets anybody in until you have said so at the machine**. It is called a *wait* here.

You cannot be locked out: whoever has the machine needs no password of the application.

## For the operator: after a restore on another machine

The restore ends with `SIGN-IN WAITS: n account(s) …` and names them.

- [ ] 1. Before you open a tunnel, a firewall or a proxy: start the application. If the backup is from an older version, this brings the data up to date.

```bash
./airagctl start
```

- [ ] 2. Who waits, and what each account may do:

```bash
./airagctl user confirm
```

- [ ] 3. For each one, ask yourself: *was this password changed since the backup, or should this person not come in any more?*

Surely not, the password is still the right one:

```bash
./airagctl user confirm NAME
```

You are not sure, or nobody knows the password any more:

```bash
./airagctl user set-password NAME
```

The person should not come in any more:

```bash
./airagctl user disable NAME
```

- [ ] 4. Only if all of them are right, for all at once. It shows the list and asks. Disabled accounts are left out:

```bash
./airagctl user confirm --all
```

- [ ] 5. Sign in. Nothing goes outside yet: that is a **different** question, about costs and providers, and it has its own command:

```bash
./airagctl reconcile
```

- [ ] 6. Let workers in again, and enter provider keys: both are not in a backup.

**No administrator is left, or no password is known.** This always works, and needs nothing but the machine:

```bash
./airagctl create-admin NAME
```

Steps 3 to 5 can be done in any order. Confirming a sign-in releases no request to the outside, and reconciling lets nobody in.

Without Docker: `airag user confirm`, `airag user set-password NAME`, `airag user create --admin NAME`, `airag reconcile`.

## For users

After the server was moved or recovered, the page may say: *Your password is right, but this account came back with a backup, and sign-in waits until the person who runs this server has confirmed it.* You have done nothing wrong, and trying again does not help. Tell the person who runs the server. Strangers, and anybody with a wrong password, do not see this text.

## Which credentials are valid in which case

| Case | Passwords | Disabled accounts, rights | Sessions | Workers |
|---|---|---|---|---|
| restart, crash, power switched off and on | as before | as before | stay | stay |
| upgrade, also one that failed and was repeated | as before | as before | stay | stay |
| `rollback` to the version before | those of the backup that was made right before the upgrade, or the present ones if the data was not changed. **What waited, waits** | as at the upgrade, and stricter if it was made stricter since | end if data was restored | the same |
| **restore over the same healthy installation** | **the present ones** | what was locked or taken away since stays so | all end | all end |
| … an account whose present password cannot be read | that of the backup, **waits** | the same | all end | all end |
| … an account that was deleted since | that of the backup, **waits** | comes back disabled | all end | all end |
| … whose name another account has now | the same; the newer account is in the data that was moved aside | disabled | all end | all end |
| **restore on another machine**, into an empty directory, over data of another installation | those of the backup, **all wait** | those of the backup | all end | all end |
| restore over a damaged or missing table of accounts | those of the backup, **all wait** | what can be read holds | all end | all end |
| a restore that was repeated | what was confirmed stays confirmed; the others wait | as above | all end | all end |
| a restore that was interrupted | at the next start all of before or all of after, never a password of the backup without its wait | as above | | |
| **`undo-restore`** | those of before the restore; where one was changed since, that one | the stricter | all end | all end |
| … after a restore that an older version made | equal ones stay, those that differ **wait**: the older version did not note what it had put in place | the stricter | all end | all end |
| a backup of an installation that waits | waits there too | | | |
| copying the data directory of a stopped installation to another machine | as before: this is the same data, not an earlier one | as before | stay | stay |

Provider keys, `.env` and the credential for git are in no backup.

## How it is built

The wait is part of the stored password: `held$` stands before the hash. So

* it is there with the restored data or not at all, in the same transaction as everything else that a restore carries over;
* it survives restarts, migrations and backups without anything that has to be remembered;
* **versions before this one refuse such an account**, because they cannot read the password. A downgrade or a rollback opens nothing. They cannot confirm either, only set a new password;
* confirming changes nothing but this, so it cannot release anything else.

For `undo-restore` the restored data remembers by what its passwords are recognised (the beginning of a hash of each hash, which cannot be used to sign in). What still matches was put there by the restore; anything else was changed since and counts. Clocks are not asked.

The design that was proposed in RC10D.2B ([../rc10d2b/SIGN_IN_AFTER_RECOVERY.md](../rc10d2b/SIGN_IN_AFTER_RECOVERY.md)) had one switch for the whole installation in `settings`, and refused a rollback while it is set. This one waits per account, so each can be decided on alone, and an older version cannot overlook it.
