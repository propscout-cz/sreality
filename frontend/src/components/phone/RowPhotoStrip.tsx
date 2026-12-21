/* A phone list row's photo: the feed card's swipe strip (CardPhotoStrip) in a
 * row-sized box, over the photos the list hydrated above it. The row's
 * stretched link must not lie over a scroller (it would take the touch), so the
 * box sits above it (`card-action`) and each slide is its own link to `to`. */

import { useCardPhotos } from '@/lib/hydration/cardPhotos';

import CardPhotoStrip, { type CardPhotoStripProps } from './CardPhotoStrip';

interface Props {
  listingId: number | null | undefined;
  to: string;
  /* The box's width and anything the row's layout asks of it. */
  className: string;
  wash?: CardPhotoStripProps['wash'];
  /* A tap that opens `to` (never a swipe: the strip's tap guard swallows those). */
  onOpen?: () => void;
}

export default function RowPhotoStrip({ listingId, to, className, wash = null, onOpen }: Props) {
  const strip = useCardPhotos(listingId, 'default');
  return (
    <div
      onClick={onOpen}
      className={`card-action isolate shrink-0 overflow-hidden rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-inset)] ${className}`}
    >
      <CardPhotoStrip to={to} photos={strip.photos} pending={strip.pending} wash={wash} insetRight={0} row />
    </div>
  );
}
