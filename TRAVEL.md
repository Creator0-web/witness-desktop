# Witness Travel — foundation

The Qt desktop app gets one extra navigation item, **Travel**, with World, Explore, My Trips and Agent. The existing Arena, XP, visual eras, Character, History, protection, and sync engines are untouched. Travel reads the current canonical rolling character level, not a parallel points system.

## Features in this iteration

- World uses a native Qt orthographic globe with Natural Earth public-domain low-resolution country contours, completed-country highlighting, confirmed/completed destination markers, drag and zoom. Tiny states may not have polygons, but have markers.
- Each destination can have multiple completed experiences at any tier. Past trips can be recorded manually; these are explicitly historical entries, not retroactive earned XP. Completed experiences survive demotion and reset.
- Select a travel tier in Explore. Higher tiers are visible but cannot be planned until the canonical level permits it. Budget ranges are illustrative and not live prices. Suggestions have no fabricated event dates.
- Plan with user-entered departure/return and task/funding deadlines; checklist requirements and dates are explicit. Pass/skip turns reminders off. Unbooked and unpaid plans can expire automatically; any recorded actual booking or payment prevents silent auto-archive.
- Manual travel cash is the **remaining unspent balance**. Already-paid amounts reduce trip cost, not the manually entered remaining cash. Confirmed unpaid costs are reserved before confirming other trips. Both booking checklist and remaining cash gates must pass; confirmation also rejects overlapping confirmed dates.
- Agent tab is a local deadline monitor with weekly savings contribution calculations and an upcoming-deadline count in the Travel nav. It does not send messages, track external balances, research, or purchase anything.
- Export a confirmed trip as an all-day ICS event, which can be imported in a calendar manually. No tentative travel is written to History or external calendars.
- Record past trips, complete after the planned return, attach private local media, and compare visits side-by-side. Media is copied into profile storage, photos preview in the app and videos open through the OS player.

## Data and boundaries

Data is stored under the active per-user profile in `travel.json` (atomic replace) and `travel_media/` (copied files). Automatic rotating backups include travel metadata; use **media-inclusive Profile Export** for the actual photos/videos. Profile restore recognizes both. Factory reset does not remove travel memories. No travel data is synced or uploaded by this version. On the public source repository, runtime artifacts are ignored and blocked from release packaging.

No new Python runtime libraries are required beyond the existing Qt dependency. Globe boundaries are sourced from Natural Earth (public domain, GeoPandas 0.14.4 naturalearth_lowres dataset). They are for visualization, not navigation or authoritative borders.

## Next stages

- Verify full frozen Windows release and installation on a clean account; then version and release.
- User-authorized account data connection or manual import; distinguish cash available for travel from total account balance and other obligations.
- Live event research with official source links, ticket-release monitoring and confirmed dates.
- Email/push notification delivery and response handling; opt-in frequency and pauses.
- Optional calendar integration with confirmation gate and idempotent update/cancel handling.
- More detailed itineraries and budget buckets, durable media import workers and richer replay.

## Tests

`python -m unittest discover -s tests -p test_travel.py -v`

Qt rendering was tested offscreen on Linux with a temporary profile and a stub of the existing level API. This is not a full Windows build/installer test.
