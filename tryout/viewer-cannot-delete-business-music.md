---
id: viewer-cannot-delete-business-music
title: A view-only person in a business cannot delete the organisation's music
status: untested
priority: 1
area: security
gear: [laptop-only, staging-account, second-device]
session: business-venue
todos: []
added: 2026-12-22
last_tested: ""
---

## Setup

- A business organisation on staging with a few songs.
- A second account invited to it as a viewer.

## Steps to try

1. Sign in as the viewer and open the organisation's library.
2. Try to delete one song, and to remove several at once.
3. Sign in as the owner and delete one song.

## What good looks like

- The viewer sees the library and can play, and is refused on both deletes with words that say they are not allowed.
- The owner's delete works as before and the song leaves every crate.

## Edge cases to poke

- A staff or manager role: say here what they should be allowed, because uploads by view-only members are still open (see the pull request that added this card).
- The viewer uploading a song: note what happens today.
