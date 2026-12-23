-- 788: the view listing_cover_public is dropped (#2761; operator OK 2026-12-21, "go ahead with #2761").
--
-- It served ONE cover photo per listing to the pipeline board and the notifications list (migration 416,
-- latest body 686). Since #2754 (live 2026-12-21 16:34Z) every list row pages through all of an ad's photos
-- and reads them from images_public through lib/hydration; the SPA's cover read (fetchListingCovers) was
-- deleted there and nothing else ever read the view: no API route, toolkit tool, scraper, extension, SQL
-- function or dependent view (live catalog, 2026-12-21).
--
-- DESTRUCTIVE in form only: a view holds no data, so there is nothing to back up. To restore it, re-run the
-- `create view listing_cover_public` statement and its two grant lines from migration 686.
--
-- The 5 s lock_timeout makes the drop give up instead of queueing readers of images behind it.

set lock_timeout = '5s';

drop view if exists listing_cover_public;
