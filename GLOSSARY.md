# Property intelligence platform

One market-wide view of Czech real estate built from the ads nine portals publish and the ads of any
other site someone pastes a link to. Code and tables still carry some older names; the terms below
are the ones to use in prose, UI text, documents and anything newly named.

## Language

### The two primary terms

**Property**:
One real-world unit for sale or rent as the platform knows it: the group of every ad that advertises
that same unit. Every ad belongs to exactly one property.
_Avoid_: card, group, cluster, record, listing group

**Ad**:
One advertisement as one portal publishes it, under that portal's own id. The thing the scrapers
collect and keep history for.
_Avoid_: listing, advert, offer, inzerát (in English prose)

### Around a property

**Singleton**:
A property with exactly one ad.
_Avoid_: standalone, unmerged property

**Canonical ad**:
The one ad whose facts a property shows: price, area, description, photos and link; its location is
the location ad's. Chosen by a fixed order, never by hand.
_Avoid_: representative ad, repr, speaking ad, main ad, headline ad

**Location ad**:
The ad whose resolved location places a property: its map pin and precision, its address label, its
town, quarter, street and KÚ codes, and what is computed from them (MF reference rent, city proximity,
whether it is served). Every property surface reads it: Browse and its map, the property page, the
watchdog, notifications, an estimate's subject and comparables, and the extension's panel. Chosen
by a fixed order, never by hand: an ad with a map point first (then one determined foreign), then
the most precise location whatever the ad's status, ties by the canonical order (active ads first).
Often the canonical ad, not always. A surface about one ad keeps that ad's own location.
_Avoid_: place, pin ad, anchor ad, located ad, representative location

**RÚIAN door**:
One address point in the state RÚIAN register: one building entrance, known by its kód ADM and its
house number. It is a building's door, not a unit inside it, so the flats of one building share it,
a house normally has its own, and a plot of land has none of its own. An ad has a RÚIAN door only
when that door is certain; everything else stands at a coarser level and says so.
_Avoid_: address point (in prose), house number, door (alone, where a physical door could be meant)

**Place** (UI: "Lokalita"):
One named area of the Czech register that a search, a watchdog or the map can be limited to: a kraj,
an okres, a town (obec), a quarter (část obce), a settlement unit (not built yet) or a street. A
property is in a place only when its location ad is known to lie inside it. It is never assumed to be
in a smaller place inside the one it is known at.
_Avoid_: location (for the area), area, region, locality

**Place shortcut** (UI: "zkratka lokality"):
One pick that stands for several places at once, such as Praha 6 for every quarter inside it, or (not
built yet) every settlement unit of one town whose name matches what was typed. Choosing it adds each
of those places; nothing is ever limited by the shortcut itself.
_Avoid_: alias, place group, district (for Praha 6)

**Settlement unit** (UI: "Sídelní jednotka"):
One of the named areas the state register divides every town into (officially "základní sídelní
jednotka"), such as Barrandov or Spořilov in Praha. The register ties each to one cadastral area (KÚ)
of one town, not to a quarter, and a small town is often a single one. A property is in a settlement
unit only when the most precise location its location ad has (its RÚIAN door, or else its street,
quarter or town) lies wholly inside that one settlement unit, and a portal's map pin alone never
places it. A property known only at a place that spans several settlement units is in none of them.
Not built yet (ADR 0009, ruled 2026-11-06): no search, watchdog or map can be limited to one today.
_Avoid_: quarter or čtvrť (a quarter is a část obce), neighbourhood, district, unit (alone), ZSJ (in UI)

**Duplicate**:
Two ads that advertise the same unit and therefore belong in one property.
_Avoid_: dupe, match, twin

**Re-list**:
A new ad for a unit whose earlier ad ended, on the same portal or another. A re-list is a duplicate.
_Avoid_: repost, relisting, re-listing

**Revival**:
The same ad, same portal id, showing again after it had disappeared.
_Avoid_: re-list (that is a new ad), reactivation

**Active ad / inactive ad**:
An ad is active while its portal still shows it and inactive once it has disappeared. Inactive ads
are kept forever.
_Avoid_: live, dead, delisted, deleted, removed, expired

**Portal**:
One of the advertising websites the platform collects from. Nine are walked page by page; the tenth,
Web, is every other site: its ads arrive only when someone pastes a link, and a Web ad is known by
its link's canonical address (shown by its site's name), not by an id of the site's own. The
eleventh, File (UI: "Soubor"), is no website: each of its ads is a document an operator uploaded
(a PDF exposé), known by the file's fingerprint (its sha256), and it ends when the operator ends
the document ("Inzerát skončil").
_Avoid_: site, source (in prose)

**Portal id**:
The id a portal gives an ad: the number in the ad's web address on most portals, iDNES's long code, a
Web ad's canonical address, a File ad's sha256. Unique within its portal; the key the scrapers track an ad by, and the
platform's own row number for the ad is a different thing (an ad's `id`).
_Avoid_: native id (in prose), hash id, listing id

**Ad reference**:
The number the advertiser prints on the ad for callers, kept exactly as printed: "ID zakázky" on
Sreality, "Číslo zakázky" on iDNES, RE/MAX and Realitymix, "ID nemovitosti" on České reality. On a
broker portal it is the broker's own order number; on an agency's own site (Maxima, M&M) it is the
portal id. An ad may print none (a private seller). Shown beside the broker's contact, and written
into a saved contact's note, so it can be quoted on a call; never replaced by another number when it
is missing.
_Avoid_: reference number, order number, advert code, zakázka (in English prose)

**Snapshot**:
One kept version of an ad's content. A new snapshot exists only when the content changed.
_Avoid_: version, revision, scrape

**Sweep**:
A day on which the platform first saw a portal category's existing stock all at once, rather than ads appearing one by one: the first walk of that category, or a catch-up after a gap. Not the property sweep, the daily job that recomputes every property's figures.
_Avoid_: backfill day, horizon, go-live day

**Newly listed ad**:
An ad first seen on an ordinary day, not in a sweep, so its time on market counts from the day it appeared. An ad first seen in a sweep was already on the market, and its time on market is a lower bound.
_Avoid_: uncensored ad, fresh ad, left-censored (for the opposite)

**Broker spell**:
The time one broker's ads ran on one property, on every portal the broker is on: from the first of them being first
seen until the last of them was last seen, and open while one still runs. The broker book holds one per property and
canonical broker, kept by property maintenance; an ad whose portal account is not yet resolved to a broker has none.
_Avoid_: listing period, mandate, tenure

**Left the market within N days** (UI: "Opustilo trh do N dní"):
A broker spell that ended within N days of its start while its property left the market and stayed off: sold or
withdrawn, not necessarily a sale. Judged only for followed spells: newly listed, begun on or after 2026-09-08, with
N + 7 days behind them.
_Avoid_: sold, sale speed, time to sell

**Settled**:
A property the pipeline is done with: its first photo is stored (or it has none), and the engine has
read every one of its ads, holds no pending question about them and keeps none of them in a group
that also holds an ad on another property, or on none yet. Settled is one of the two ways a property
becomes published; it has no stamp of its own.
_Avoid_: evaluated, checked, dedup-checked

**Published**:
A property Browse, the map, Stats and the watchdog serve: from the moment the maintenance pass
stamps it. The pass never stamps it before the engine has read every ad on it that lies in the
engine's scope; after that it stamps it once settled, or 6 hours after it was first seen and after
the engine first read its ads (the cap, which also is the whole wait outside the scope). Stamped
once; a merge or a split passes the stamp on, so publication never regresses. Its page opens by its
link either way.
_Avoid_: gated-in, live (for this)

**Valuo valuation**:
A price for one property bought from Valuo, an outside valuation service: what was sent, where each
value came from, which Valuo environment answered, and Valuo's answer in its own words. Shown beside
our own estimates, never counted as one of them.
_Avoid_: Valuo estimate, Valuo run, external estimate

**Recalculation** (UI: "Náš přepočet"):
Our figure over the comparables of a Valuo valuation that the user leaves ticked, worked out in the browser from
Valuo's own per-m² prices the way Valuo works out its average. Never stored, never counted as one of our estimates
(a run of ours) and never presented as Valuo's answer.
_Avoid_: our estimate, Valuo recalculation, náš odhad

### Changing what belongs together

**Merge**:
Joining two or more properties into one, so that all their ads form one property.
_Avoid_: dedup (for the act), link, join, group (verb), unify, absorb

**Split**:
Taking one or more ads out of a property, into another property or into a new one.
_Avoid_: unmerge, detach, undo, separate

**Letter**:
The mark the user gives each item of a statement; items with the same letter are one property
afterwards. In a split, every ad of one property gets a letter and one letter keeps the property's
number and page. In Browse's merge mode, each card (a property) the user marks gets a letter and one
click merges every letter into its oldest property; a letter says nothing about the cards it does not
hold, and the letters are forgotten when the mode closes.
_Avoid_: unit, part, side, group, selection, tick

**Survivor**:
The property that keeps its identity: after a merge, the one that remains; after a split, the one
that keeps its number and its page.
_Avoid_: keeper, winner, target

**Ruling**:
A user's recorded verdict that two ads are the same unit or different units. Rulings bind the engine.
_Avoid_: label, verdict, decision (for this), judgement

**Engine**:
The automatic duplicate detector that proposes merges and performs them inside its allowed area.
_Avoid_: dedup, matcher, autodedup (in prose), new dedup

**Removed engine**:
The earlier automatic detector. Its merges remain in the data; its logic was deleted and is never
consulted.
_Avoid_: old engine, legacy engine, legacy dedup

**Apply scope**:
The area, a set of towns and Prague quarters with the deals it covers, inside which the engine may
merge. The operator sets it; outside it the engine may still decide, but merges nothing.
_Avoid_: allowlist, rollout area, trial blocks, shadow (for what lies outside it)

**Generation**:
One complete store of the engine's decisions over an area. The live generation, begun by a seed, is
the one the engine keeps current as ads arrive and change and its realtime lane merges from; a
fresh seed empties it and starts again.
_Avoid_: version, run, batch, snapshot, shadow

**Build**:
The engine deciding, for the first time, every ad of an area it has just been seeded on. While it
builds it merges nothing (your merges go on), so a build pauses its merges; it ends once every
town and quarter of the area has been read and what is left undecided fits in one pass.
_Avoid_: bootstrap (in prose), rebuild, backfill, seeding (that is how a build starts)

**Lease**:
The one lock that lets a single engine pass, seed or batch run work at a time. Each takes it for a
fixed time (40 minutes for a pass, 5 hours for a seed or a batch run) and releases it when done;
one its holder never released blocks the engine until that time runs out.
_Avoid_: lock (alone), mutex, claim, latch

### Inside the engine

**Pair** (UI: "pár"):
Two ads the engine compares; every engine decision is about exactly one pair.
_Avoid_: candidate, edge, match (for the pair itself)

**Score** (UI: "skóre"):
The engine's number from 0 to 1 for how much a pair looks like one unit.
_Avoid_: probability, confidence, similarity

**Grey band** (UI: "šedé pásmo"):
The score range in which the engine does not decide on its own: a pair there waits for a ruling unless a
certificate proves the unit.
_Avoid_: band, zone, grey zone, undecided, residual (for the range)

**Certificate** (UI: "důkaz"):
One of the few facts that prove two ads are one unit, so the engine may merge a pair out of the grey band:
an identical photo, one text contained in the other, a shared order code.
_Avoid_: proof, evidence (alone), demonstrate, warrant

**Blocker** (UI: "blokace"):
A fact that says "two units" and holds a pair in the grey band even when it has a certificate: a different
street, two printed areas, floors two apart.
_Avoid_: gate, distinguishing fact, d43 fact, wall

**Promotion** (UI: "povýšení"):
The engine's move of a pair from the grey band into a merge, allowed only with a certificate and no blocker.
_Avoid_: warrant, upgrade, auto-merge

**Disqualifier** (UI: "diskvalifikátor"):
A check run before scoring that discards a pair outright, so it never gets a score: areas more than 8 % apart,
floors two apart, a category clash.
_Avoid_: veto, guard, pre-filter

**Nominator** (UI: "nominátor"):
A shared trait by which the engine picks which ads to compare at all: the same photo, the same text, the same
place. Two ads with no shared nominator never form a pair.
_Avoid_: key, blocking key, block key, probe

**Attribute** (UI: "atribut"):
A structured fact of an ad: disposition, area, floor, price, category.
_Avoid_: column, field, feature

**Parameter** (UI: "parametr"):
Any measurable trait of a pair that research tests as a possible certificate, such as a shared order code.
_Avoid_: signal, feature, indicator, flag

**Order code** (UI: "kód zakázky"):
The advertiser's own number for an offer, printed in the ad and the same on every portal.
_Avoid_: reference, ad reference, ID zakázky, code (alone)

**Truth** (UI: "pravda"):
The set of the operator's rulings, same and different, against which every engine rule is measured.
_Avoid_: labels, ground truth, gold set, calibration set

**Engine area** (UI: "oblast enginu"):
The towns and districts whose ads the engine reads and decides on; the apply scope is the part of it where it
may also merge.
_Avoid_: scope, rt scope, coverage

### What users add

**Curation**:
Everything a user adds to a property by hand: notes, a pipeline card, collection membership, tags,
a dismissal. Curation belongs to the user's account and follows the property.
_Avoid_: operator state, user-defined information, user-created state, carried state

**Curated set**:
Tags, collections or pipeline stages read as one kind of filter: each tag, collection or stage is an
element of its set, and the filter asks "in it", "not in it" or "in none of it"; the database judges
membership under the caller's own row-level security, so shared collections count and nothing else does.
_Avoid_: scope (alone), group, unit, bucket

**Pipeline card**:
A property's place in one account's deal pipeline. At most one per property per account. As a
filter: in the pipeline (or in chosen stages), not in chosen stages, or in none of it ("Mimo
pipeline": no pipeline card at any stage, closed ones included).
_Avoid_: deal, card (alone)

**Tip**:
A note an account keeps about a property that is coming to market but has no ad yet, usually
because a broker mentioned it. Only the property type is required. Saving a tip creates a property
with no ads and puts its pipeline card on the board, labelled "Tip". A tip is private curation,
never market data: Browse, the map, statistics and watchdogs never show it, and other accounts
see it only through a pipeline share. When the property's ad arrives and the two properties are
merged, the tip and its card move onto the ad's property.
_Avoid_: lead, placeholder, draft property, off-market listing

**Stage**:
One step of one account's pipeline, drawn as a board column; every account gets its own copy of the default board at signup.
_Avoid_: fáze (in code), column

**Viewing stage** (UI: "Fáze prohlídky"):
The one stage an account marks as where a property waits for its viewing, whatever the stage is
called; never a closed stage. Adding a viewing to a property that is off the board, at an earlier
stage or closed offers to put its card there.
_Avoid_: visit stage, the stage's key or label as its meaning

**Collection**:
A named set of properties an account keeps, optionally watched: its owner is told the property
events it chose about the properties in it. It may be shared
read-only with other accounts. As a filter: in any chosen collection, in none of the excluded
ones, or in no collection at all ("V žádné kolekci"); own and shared-with-me count alike.
_Avoid_: list, folder, favourites, saved list

**Share**:
A read-only grant of one collection or one dashboard to one account. The owner revokes it, the
recipient may leave it; the recipient can never change what was shared.
_Avoid_: invite, membership, access (alone), collaborator

**Pipeline share**:
A grant of one account's whole pipeline, and with it that account's curation, to another account:
to view the board only, or to edit the board and the curation. The owner revokes it or changes its mode, the recipient may leave it. Only
the owner shares their own pipeline.
_Avoid_: board share, team board, membership, delegation (alone)

**Saved set**:
A named row an account owns, lists, loads, updates and reorders. Its two kinds are the filter preset
and the dashboard; only a dashboard may be shared, read-only.
_Avoid_: saved item, saved view, favourite

**Dashboard**:
A named set of Stats charts an account saved, optionally with the Browse filter it was built on. Loading
one copies it into the working board; it changes only when its owner saves changes. It may be shared
read-only; a recipient loads a copy and may save it as their own.
_Avoid_: report, view (alone), saved board

**Working board**:
The charts the Stats tab shows right now: one per account, never shared, never listed among dashboards.
_Avoid_: default dashboard, scratch, draft

**Acting as**:
Working on another account's curation as that account, through a pipeline share: while acting, the
pipeline, notes, collections, tags, files, artifact links and dismissals you see and write are the
owner's and none of your own; everything else (estimations, watchdogs, presets, billing,
notifications, shares) stays yours. A view-only share acts for reading the board only.
_Avoid_: impersonate, switch account, log in as, view as; "acting account" for the caller's own
account (merge and split code say so; write "the caller's account")

**Delegated edit**:
One change someone made while acting as another account, recorded with who made it and when; only
the owner sees the record, shown as "edited by" on the note, card or stage until the owner changes it.
_Avoid_: audit log, activity, change history

**Shared note**:
A note its author marked for the people they share its property with: readable by the other party
of any share the author is party to whose collection holds that property, including shares made
after the note was marked. Unmarked notes stay private.
_Avoid_: public note, team note

**Viewing** (UI: "Prohlídka"):
A note with a date: when its author sees, or saw, the property in person. Its text, which may be
empty, is what to check there and later what they found. It is shared, carried and split like any
note. The phone's Prohlídky tab lists the account's own viewings one day at a time.
_Avoid_: appointment, visit, meeting, event

**Tag**:
A coloured label an account puts on a property; a property carries any number. A tag filter
has two sides: must carry every chosen tag, must carry none of the excluded ones; or carry no
tag at all ("Bez štítků").
_Avoid_: štítek (in code), label, category, flag

**Dismissal**:
An account's decision to hide a property from its own Browse.
_Avoid_: hide, mute, ignore, archive

**Lens**:
A filter over the account's own curation: the three curated-set scopes, the broker scope and the
dismissed reveal. A preset stores it like every filter (since 2026-10-22); a Stats dashboard, which can be
shared, never does.
_Avoid_: view, mode, preset filter, overlay

**Fold**:
An item of one account's curation that gives way in a merge: the losing one of two of a kind (two
pipeline cards, collection entries, tags or dismissals), or a dismissal that a live deal lifts. It
is kept in the carry record, never lost.
_Avoid_: absorb, collapse, drop, dedupe

**Carry record**:
What a merge writes down about each item of curation it moved or folded, so a split can send it
back where it came from.
_Avoid_: carry log, curation ledger, snapshot

**Curation sync**:
The catching-up of every open window of a signed-in user with a change to that user's curation, or to
the shares that decide who sees it, made anywhere else (another window, the phone, the extension, a
delegate, a merge). It is a re-read prompted by the curation clock, never a render from its signal.
_Avoid_: live sync, live update, Realtime, push (alone), operator state sync

**Curation clock**:
One counter per account and family (the board, dismissals, collections, tags, notes, links, shares, and
since 2026-11-01 notifications), advanced only by the database, once per committed change. It is a change
signal compared only for inequality: it holds no content and is not history.
_Avoid_: version, tick, revision, change log

**Clock read**:
One window's read of the curation clock, on a cadence while the window is visible and at once when it is
shown again (the cadence: `docs/design/curation-sync.md` § 3.5).
_Avoid_: probe, tick, poll (alone), heartbeat

**Curation sync owner**:
The one part of a signed-in window that does its clock reads and, when a counter moved, has that window
re-read what the change touched. A window signed out has none.
_Avoid_: poller, sync engine, listener, watcher

**Nudge**:
A content-free note one browser tab sends its sibling tabs after a write committed, so they take a clock
read now instead of at their next one. It says only "read the clock", never what changed.
_Avoid_: ping, push, broadcast (alone), doorbell

**Hand (on a list)**:
The pointer resting over a list, or a finger down on it; while it lasts the rows the user sees stay where
they are, and the counts, map and stats beside them follow at once. Keyboard focus is no hand.
_Avoid_: hover (alone), focus, interaction lock, freeze

**Park (of a read)**:
A read a list owes that waits while a hand is on the list and is taken the moment the hand leaves;
the list's own reads never park.
_Avoid_: hold (a write's hold, which paints and expires), pause, suspend, throttle

**Watchdog**:
A saved filter that watches its slice of the market, the properties on the market that match it, and
tells its account the property events the account chose about any property in that slice. Editing it
starts it afresh.
_Avoid_: alert (for the saved filter), subscription, notification

**Velocity filter**:
A filter on how a property has moved on the market over time: its time on market, when it was first
or last seen, and how often or how much its price changed.
_Avoid_: speed filter, TOM filter (alone)

**Notification**:
One notice in an account's feed: one property event, however many of the account's watchdogs and
watched collections caught it, or one share. It names every watchdog and collection that caught it.
_Avoid_: alert (alone), message, dispatch (in prose)

**Property event**:
Something that happens to a property which a watchdog or a watched collection can be set to tell:
a new match, a price drop, a price rise, left the market, back on the market, or a new portal.
_Avoid_: change kind, alert kind, event (alone)

**New match** (UI: "Nová shoda"):
A property event: a property enters a watchdog's slice because something about it changed (newly
listed, its price, a new ad, an ad's facts, its place) or, for a watchdog with a velocity
filter, because time passed. It names why; a property that leaves and later re-enters is a new match
again, except on its return to the market, which is back on the market.
_Avoid_: new listing, new ad (for this)

**Left the market** (UI: "Opustilo trh"):
A property event: every ad of the property became inactive and stayed so for a day. Sold or
withdrawn; the platform cannot tell which, and an ad may still come back.
_Avoid_: delisted, withdrawn, sold, removed

**Back on the market** (UI: "Znovu na trhu"):
A property event: a property off the market for a day or more has an active ad again, by a revival
or a re-list, also one a merge joins to it later. A watchdog and a watched collection tell it alike,
each when set to; a collection only when it held the property that was off the market.
_Avoid_: relisted, reactivated

**New portal** (UI: "Nový portál"):
A property event: a portal that had no ad on the property now has one.
_Avoid_: new source

**Broker contact record**:
A broker's email and phone that one account captured from one ad's portal page after showing
interest in that ad. It belongs to that account and stays tied to the ad, not the property.
_Avoid_: lead, contact (alone), broker contact (alone), revealed contact

### AI work

**Assistant**:
A user's own AI chat account, such as Claude or ChatGPT, acting for that user.
_Avoid_: chatbot, bot, AI platform

**Workflow**:
A named piece of AI-assisted work a user starts to get a result, such as an area takeoff, a yield
valuation or a rent estimation.
_Avoid_: job, automation, task

**Skill**:
The instructions an AI follows to carry out a workflow, whether it runs in a user's assistant or
inside the platform.
_Avoid_: prompt, recipe

**Agent**:
A configured specialist that carries out workflows inside the platform: which model it uses, which
skills it follows, which tools it may call, its limits, and, once mid-run questions exist, when it must ask a person. An agent is
defined in a file, never in a settings screen.
_Avoid_: agent profile, bot, assistant (that word means the user's own AI account)

**Tool**:
One named platform operation with a typed input and a factual output, such as "find comparables"
or "add to a collection", that an agent, a screen or an assistant can call. A tool declares whether
it reads market data, reads or writes the user's own data, spends money, runs code, or (later) leaves the platform.
_Avoid_: function, endpoint, capability (in prose)

**Run**:
One execution of a workflow, with its inputs and its result. A run usually concerns one property.
_Avoid_: job, execution, session

**Agent worker**:
The always-on service, separate from the realtime worker and the job runner, where the platform itself
runs a workflow a user starts from the app or the extension. It holds the executor, which takes each
queued run, runs the agent's loop with the platform's skills and tools, and records every step. The
alternative is a workflow run in the user's own assistant.
_Avoid_: runner (alone, which means the job runner), agent (for the place), server run

**Monthly dollar budget**:
The most the platform pays for one account's AI use in a month, in dollars, set by the account's plan.
Each run reserves its cost ceiling against it when admitted, so every run the account starts draws on
it, scheduled runs and chat included. Not built yet: until runs open beyond the allowlist, a per-run
spending cap and a platform-wide daily ceiling bound spend instead.
_Avoid_: allowance, credits, quota (a monthly count of runs, as the agent-estimation quota is today)

**Area takeoff**:
The workflow that measures a property's rentable floor areas from its plans.
_Avoid_: offtake, area offtake

### Collecting ads

**Walk**:
One pass through a portal's lists of ads, page by page, to see which ads it shows right now. A walk
reaches the end of a unit when it stops on the portal's own last page rather than on a limit of ours.
_Avoid_: crawl, scan, index run

**Unit (of a walk)**:
One property type and deal that a portal lists, such as flats for sale, as a walk covers it; a walk
may reach the end of one unit and not of another.
_Avoid_: category pair, category (alone); a slice or scope is one part of a unit, never a unit

**Walk cycle**:
One pass over every unit of a portal, which a deploy or a time limit may split into several walks: the
walk after a cut picks up the units not yet finished, least recently walked first, for as long as one walk
may run. The cycle starts with its first walk (its anchor) and ends with the first walk that gets through
all it set out to do; only a cycle in which every unit reached the end may nominate the ads no unit covers.
_Avoid_: round, full walk, fragment (alone)

**Declared total**:
The number of ads a portal itself says a unit holds, read from its own pages during a walk. Where a
portal shows no such number, the count of ads the walk saw stands in for it and is never read as one.
_Avoid_: result size, portal count, expected count

**Effective dwell**:
How long an ad must stay gone from its portal, in practice, before the platform makes it inactive:
24 hours today for an ad a walk nominates, because a walk re-checks no ad within 24 h of its last
check, although the rule asks for 12.
_Avoid_: dwell (alone), grace period, delisting delay

### Running the platform

**Scheduled job**:
One piece of production work that repeats on its own timer, such as a portal walk or the daily
property sweep, with one definition and one record of when it is due and who is running it.
_Avoid_: workflow (alone), cron, task, automation

**Lane**:
One always-on loop inside a worker that does a small piece of work again and again, such as draining
the detail queue or downloading images.
_Avoid_: thread, loop, daemon

**Realtime worker**:
The always-on service that runs the lanes that keep the platform fresh within minutes: probes, the
detail drain, images, property maintenance, notifications and the health lane.
_Avoid_: the worker (where the job runner could be meant), hot lane, batch-worker

**Job runner**:
The always-on service, run as two identical copies, that takes each scheduled job when it is due, runs it
as its own program, stops it when it overruns its budget, and records how it ended.
_Avoid_: batch-worker, cron worker, scheduler service, jobs runner

**Job run**:
One execution of a scheduled job, with who ran it, when it started and ended, how it ended and what it used.
_Avoid_: execution, pass (a pass belongs to a lane), run (alone, which is the AI term above)

**Attended tool**:
A piece of work a person starts with a click and watches, such as applying a migration, taking a
backup or re-parsing stored pages. It never runs on a timer.
_Avoid_: manual workflow, dispatch job, ops job

**Backstop**:
A scheduled job that repeats a lane's work so the work still happens while that lane is down.
_Avoid_: fallback job, safety cron, shadow run

**Actions workflow**:
One file GitHub runs for us, always named with the qualifier: the tests on a pull request, the canary,
an attended tool. Never "workflow" alone, which is the AI term above.
_Avoid_: workflow (alone), pipeline, GitHub job

### Health

**Check**:
One fact about the platform's own health, measured on a fixed schedule and judged OK, Watch,
Problem or Not measured. Every check is either an alarm or a gauge.
_Avoid_: test, probe, monitor, health metric

**Cell**:
One verdict inside a check, about one part of what the check watches, such as one portal or one
scheduled job.
_Avoid_: row, item, sub-check

**Alarm**:
A check for something that should not happen, such as a portal that stops finding new ads. Its
Problem is told at once and reminded 6 hours, a day and three days after it began, then weekly,
until it recovers or is acknowledged.
_Avoid_: alert (that is the notice), trigger

**Gauge**:
A check of a standing condition the platform lives with while it is being fixed, such as ads that
still lack a town, shown with its trend and whether it is worse than a week ago. Its Problem is told
once, then reminded once a day until it recovers or is acknowledged.
_Avoid_: metric, indicator, KPI

**Trend**:
A gauge cell's last 30 days, one point per Prague day with that day's value and status, carried
forward from one measurement to the next, so the Health page can show whether a standing condition
is shrinking and whether today's status is worse than a week ago. Alarms have none.
_Avoid_: sparkline (that is the drawing), history, time series

**Incident**:
One unbroken spell of trouble in one cell, from its first Problem until a measured OK has held long
enough to count as recovery.
_Avoid_: outage, issue, ticket, problem (for the record)

**System alert**:
A notice about the platform's own health: an incident has started, is still open, or has recovered.
Since 2026-10-21 it reaches no notification feed (its old feed rows were deleted after a backup): the
Health page shows the incident, and the canary's failure email tells an unacknowledged alarm; a
watchdog's notice about properties is not one.
_Avoid_: alarm (that is the check), alert (alone), health notification

**Acknowledge**:
An admin's deliberate act, on the Health page, of marking a check's open incidents as known, which
stops their reminders and the canary's failure email about them; each still closes only on a measured
recovery.
_Avoid_: dismiss, mute, snooze, resolve, mark read

**Not measured**:
The verdict of a check that has no current measurement: it ran out of time, raised an error, found
nothing to judge, or is overdue. It never counts as OK, and it neither opens an incident nor counts
as its recovery.
_Avoid_: unknown (in prose), skipped, pending, OK

**Watcher**:
A check that judges whether the rest of the health system is alive: the realtime worker's
heartbeat, every check measured on time, the API's background loops, every measured Problem given an
incident. It runs on the database's own scheduler, outside the worker and the API it judges; the one
watcher is the liveness check, shown as "Watchers".
_Avoid_: monitor, meta-check, dead-man switch, heartbeat check

**Canary**:
The one monitoring workflow on GitHub, an hourly cron that GitHub delivers about five times a day:
it records the production runs of the other workflows (those run on schedule or by a push to the main branch, each failure
with its reason line), measures the checks hosted on GitHub, then asserts that the database answers, that the watcher is running and its Problems have incidents, and
that no alarm's incident has stood open and unacknowledged for 15 minutes to 12 hours since its onset or
latest reminder. A failing check never fails its run; the assertions do (so does a crash of the
poller or the harness, or the harness step overrunning its 6 minutes), so GitHub's failure email is the one path to
the operator that needs neither the database's scheduler nor Railway.
_Avoid_: monitoring lane, acute lane, health workflow, smoke test

**Health lane**:
The realtime worker's lane that measures the checks hosted on the worker: every minute it runs
those that are due, within an eight-minute (500 s) pass (a gauge that no longer fits waits for the
next minute), and once a day it deletes check results older than 35 days. The watcher judges whether it
is running.
_Avoid_: health worker, check lane, monitor lane

**Job cell**:
One cell of the jobs check, about one scheduled machine: a GitHub workflow, the GitHub poller, a
database cron job, a realtime-worker lane (or one portal inside its probe or drain lane), or a
derived artifact. A failing workflow's cell shows its run's reason line.
_Avoid_: job check, workflow status, task

**Reason line**:
The one log line that explains why a GitHub run failed: its last failing CHECK line, else its last
error that is not the runner's own setup output, else GitHub's last error annotation. It is stored
with the failure and shown in that job's cell.
_Avoid_: signature, error summary, failure reason

### Where users meet the platform

**Sign-up**:
Creating an account on the platform. Joining the waitlist is not a sign-up.
_Avoid_: registration; sign-up for a waitlist entry

**Waitlist entry**:
One person's place on the waitlist: their email address and the consent they gave. It holds no
account and grants no access.
_Avoid_: sign-up, lead, subscriber

**Waitlist invitation**:
The permission for the person behind a waitlist entry to create an account under that entry's email
address, and the message that tells them. It decides nothing about plans. Always the full term, so it
is never taken for a share.
_Avoid_: invite (alone)

**Introductory price**:
The price reserved for people with a waitlist entry; "zaváděcí cena" on every Czech surface.
_Avoid_: founder's price, zakladatelská cena

**Extension**:
The platform's Chrome extension, which shows a property's data and actions on portal pages.
_Avoid_: plugin, add-on

**Plugin**:
The package a user installs into their assistant to connect it to the platform: the skills plus the
connection to the platform's tools.
_Avoid_: connector, extension, integration

**Phone app**:
The platform's web app installed on a phone's home screen: the same app in a phone-sized shell.
_Avoid_: PWA (in prose), mobile app, native app, companion app

**Bell**:
The way into a user's notifications, with the count of their unread ones: the Notifications entry
in the desktop top bar, the bell in the phone app's header.
_Avoid_: inbox, notification centre

**App badge**:
The number on the phone app's home-screen icon: the same unread count the bell shows.
_Avoid_: icon badge, push badge

**Push device**:
One phone app that can receive a user's notifications as pushes: its push subscription, bound to
the user signed in on it, ended when that user signs out or another signs in.
_Avoid_: device token, subscriber, push subscription (in prose)

**Switch**:
"Oznámení na tomto iPhonu" in the phone app's account sheet: stops this phone being a push device
for the signed-in user, or makes it one again. Push is on by default: the phone becomes a push
device as soon as notifications are allowed (the feed asks for that one tap) and stays one for
whoever signs in, until they switch it off. There is no other push setting.
_Avoid_: push preference, channel picker, opt-in

**Reference overlay**:
A map layer drawn from an outside public dataset — metro routes, flood zones, kraj borders, the MF
rent map, university sites — that a user switches on or off; it changes what the map shows around properties, never
which properties.
_Avoid_: data layer, overlay data, map data, GIS layer

**Sreality Datasets**:
The monthly price statistics sreality publishes per town, which the platform fetches and stores
under RÚIAN town codes. They are sreality's numbers, not computed from ads, and they feed the
Datasets page. Fetching a town needs sreality's own number for it, translated to its RÚIAN code.
_Avoid_: town statistics, price stats, statistics (alone)

**Count mark**:
The number a map shows for one world tile when more properties are in view than the pin limit (a
number the user sets above the map, 200 by default): exactly that many, in a pill at the tile's
centre. At or under the limit every property is its own pin, at any zoom. One tile holds one mark;
the marks on a map add up to the mapped total.
_Avoid_: cluster, bubble, cell, bin, group

**Chart (Stats)**:
One saved view on the Browse Stats tab: up to six nested row dimensions, at most one column
dimension and one measure, drawn as a table, lines, bars or boxes over the properties the filter
picks. A user's charts together are their working board; the title is derived, never typed.
_Avoid_: card, widget, report, graph (for the saved thing)

**Sample ledger**:
The line every Stats chart shows first: how many properties the filter holds, how many the chart
stands on, and how many it left out because a chosen dimension or the measure has no value.
_Avoid_: coverage, n, data quality bar

### A property's working files

**Workbook**:
The Google Sheets file that holds a user's working figures for one property.
_Avoid_: spreadsheet, sheet, model

**Tab**:
One sheet inside a workbook, holding one kind of information.
_Avoid_: sheet, worksheet
