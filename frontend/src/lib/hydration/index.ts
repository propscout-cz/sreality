/* Shared card-hydration layer.
 *
 * The rule this module exists to enforce: a card surface issues ONE cohort read
 * for the structure it renders, and every decoration on top of that — cover
 * photo, broker line, anything later — arrives through here, keyed by id,
 * non-blocking, in its own cache namespace. No surface is ever gated on a
 * decoration again.
 *
 * First consumer was the deal-pipeline board; Browse cards and the estimation
 * comparables joined in W7a. Anything new that renders property cards should
 * start here rather than hand-rolling another loader.
 *
 * The image lane — two fetchers, and the shape of each is load-bearing (the
 * third, a one-cover-per-listing read, left when every row began paging its
 * photos in place: components/RowPhoto, phone/RowPhotoStrip):
 *   - `useListingPhotos` (images_public, keyed on the surrogate listing_id) is
 *     THE multi-image read. Browse cards, the comparables modal and its map
 *     preview, and the listing-detail gallery all reach images through it.
 *     The phone card's strip (`useCardPhotos`, cardPhotos.ts) is a projection
 *     of this read — cover first, at most eight — never a read of its own.
 *   - `fetchImagesByListingIds` (keyed on sreality_id) survives in lib/queries
 *     for the callers whose upstream read model carries no surrogate id — the
 *     frozen pre-#879 estimation runs.
 *     Flipping it in place would be a silent half-swap: the id spaces overlap,
 *     so a sreality_id fed into an `IN listing_id` matches a DIFFERENT listing.
 *     Moving those needs a backend change to their payloads, not a rename. */

export { CardHydrationProvider, useCardHydration, makeHydration } from './CardHydration';
export type { CardHydration } from './CardHydration';
export {
  useListingBrokers,
  useListingPhotos,
  taggedImageUrls,
  NO_PHOTOS,
} from './useCardHydration';
export { PHOTOS_PER_CARD, cardPhotos, useCardPhotos } from './cardPhotos';
export type { CardPhotos } from './cardPhotos';
export type {
  BrokerByListingId,
  FloorsByListingId,
  PhotosByListingId,
} from './useCardHydration';
export { hydrationKeys, idsKey, HYDRATION_NAMESPACE } from './keys';
