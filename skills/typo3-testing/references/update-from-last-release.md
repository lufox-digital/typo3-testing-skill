<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: Lufox Digital GmbH -->

# Update From the Last Release

An installation test starts with an empty cache and with classes that fit
together. An update does not: without Composer, TYPO3 runs the classes of the new
release with the compiled service container of the old one. Run this test before a
release when the arguments of a service changed since the last tag: a
constructor, a factory method, `Configuration/Services.yaml` or `Services.php`.

```bash
git diff "$(git describe --tags --abbrev=0)" -- Classes Configuration/Services.yaml Configuration/Services.php
```

Leave the test out when the extension supports only installations with Composer,
because Composer changes the cache identifier with every update. One of these two
has to show it:

- The manual or the README of the extension, or of an extension that it requires,
  rules out installations without Composer.
- The manual or the README of the extension lists Composer, or a TYPO3 installed
  with Composer, as a requirement. In addition, neither the manual nor the README
  of the extension describes another way to install it: from the TYPO3 Extension
  Repository, by an upload in the Extension Manager, or by a copy in
  `typo3conf/ext`.

A text that only recommends Composer does not count, and neither does a library
that Composer installs. Name the place of the statement in the release pull
request.

## Contents

- [Why the Old Container Stays](#why-the-old-container-stays)
- [The Test](#the-test)
- [Prove That the Old Container Was in Use](#prove-that-the-old-container-was-in-use)
- [Show That the Pages Stay the Same](#show-that-the-pages-stay-the-same)
- [When a Step Fails](#when-a-step-fails)

## Why the Old Container Stays

Read in the source of TYPO3 13.4.42 and 14.3.14. Without Composer,
`PackageStatesPackageCache::getIdentifier()` builds the cache identifier from the
TYPO3 version and from the path, modification time and size of
`PackageStates.php`. `ContainerBuilder` names the container file after it, plus
the project path and the PHP version. Exchanging the files of an active extension
changes none of these. The old container then passes the old arguments to the new
constructors.

An update through the Extension Manager adds a second case. Its PHP process has
already loaded classes of the old release, so a container built in that process
calls the old classes with the arguments of the new one.

Measured with an extension that had changed the constructor of a service, on both
versions: after the files were exchanged, the website answered 500 until
`cache:flush`. After an update in the Extension Manager, together with a second
extension that needs the new version, website and backend answered 500 and
`cache:flush` failed as well; only `dumpautoload` repaired it. The same update
with Composer worked, because Composer changes the identifier. All unit,
functional and mutation runs were green.

## The Test

Use a TYPO3 without Composer (the source archive from get.typo3.org), once in the
lowest and once in the highest version the extension supports. Install the
**published** archive of the last release, not a build of the old branch.

"Check" means these three requests: open a website page, open the backend login
(`/typo3/login`), and run one command of TYPO3 such as `site:list`. If the
extension has a command of its own, run it too. The website page has to exist: a
404 page does not count. In every step at least one of the requests has to create
each service whose arguments changed. A page from the page cache creates none of
them, so use an uncached page or a command that needs the service.

1. **Old release:** check. This fills the caches.
2. **Files exchanged:** replace the directory `typo3conf/ext/<key>` with the new
   release. Do not flush. Check.
3. **Flushed:** run `cache:flush`. Check.
4. **Way back:** put the old release back, run `cache:flush`. Check.
5. **Extension Manager:** start again from step 1 in a fresh copy, but update in
   the Extension Manager. The new version is not in the TYPO3 Extension Repository
   yet, so upload its ZIP file there and allow it to overwrite the extension.
   Check before and after a flush.
6. **Extension Manager, as a dependency:** in another fresh copy, install a second
   extension that requires the new version, so that the Extension Manager updates
   the first one along with it. It takes the new version from an extension remote,
   so this needs a remote that offers it. Without one, name the case in the
   release pull request as not tested; that alone does not hold the release back.

Every page has to answer 200 and every command has to end with exit code 0, in
every step. A new command does not exist before the flush in step 2; do not
count that as a failure.

lufox-digital/t3x-lf-http-guard has steps 1 to 4 as a script: the option
`--update` of `Build/Fixtures/run-matrix.py`, started with
`Build/Scripts/runTests.sh -s update`. It builds the archive of the old release from
the tag, so it stands for the published one only when both hold the same files.

## Prove That the Old Container Was in Use

If TYPO3 built a new container in step 2, the step passes and shows nothing. A
new `PackageStates.php`, also one with the same content, is enough for that.
Record the container after step 1 and compare it after the check in step 2, before
the flush. Run both commands in the root directory of the TYPO3 instance:

```bash
# after step 1
sha256sum typo3temp/var/cache/code/di/DependencyInjectionContainer_*.php > "${TMPDIR:-/tmp}/di.before"
```

```bash
# after step 2, before the flush
test -s "${TMPDIR:-/tmp}/di.before" \
  && sha256sum typo3temp/var/cache/code/di/DependencyInjectionContainer_*.php | diff "${TMPDIR:-/tmp}/di.before" - \
  && echo "the old container was in use"
```

A difference, or no container file at all, makes step 2 invalid: find what changed
`PackageStates.php` or emptied the cache, and start again from step 1.

## Show That the Pages Stay the Same

A release that adds a setting changes nothing for a site that does not use it. Show it in
the same test run, and the release notes can say it. After step 1, save the page, the files
that the extension writes, and their modification times (`stat -c '%n %Y'`). Run
`cache:flush` after each change of the setting, before you save the page again: a page from
the page cache shows the old setting. Then compare:

- after step 3 with the new setting **absent**: every page has to be the same, byte by
  byte (`cmp`), and no generated file may have a new content or a new modification time;
- with the setting **off**: the same result as absent;
- with the setting **on**: only the difference that the release notes name;
- after step 4, the way back: the page of the old release again, and no error from a
  file or a setting that the new release left behind.

Values that change with each request or each deployment, such as a nonce or the timestamp
of a CSS file, break the comparison by bytes. Then use the script `compare-pages.py` of this
skill (`snap` before and after, then `diff`), which removes them. Its exit code 0 covers
status, text and links only. So its result also has to say `0 with other markup only`, or you
compare the stored files of each page that it lists. It lists 20 pages by default: set
`--show` to the number of pages.

## When a Step Fails

- **Step 2 fails:** let the new constructor accept the arguments that the last
  release passes: keep their order and types, and add new arguments at the end
  with a default value. Then run the test again.
- **Step 5 or 6 fails:** let the new container call only methods that the classes of
  the last release have. Create a new collaborator directly instead of through a
  new method on an old factory.
- **In every case:** write into the changelog and the manual that all caches have
  to be flushed right after an update without Composer. That sentence does not
  replace the fix, because the site is down until somebody reads it.
