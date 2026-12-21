/* The photo of a list row: one frame wherever a property is a ROW rather than a
 * card. It is the Browse card's carousel at row presets (4:3, chevrons and the
 * counter on the row's hover, ← → from the row through `pagePhotosOnArrows`), so
 * a row pages through every photo of its ad in place. The row's `.group` and its
 * stretched link are the caller's; the chevrons sit above that link.
 *
 * Three steps, each exactly double the last (the doubling every photo-size
 * switch in the app means, ImageSizeToggle): small scans a long list, large is
 * a photo you can judge the property by. Each list remembers its own step. */

import { forwardRef, useMemo, type ComponentProps, type ImgHTMLAttributes } from 'react';

import ImageCarousel, { type ImageCarouselHandle } from '@/components/ImageCarousel';
import { PHOTO_DARK } from '@/components/phone/CardPhotoStrip';
import { useCardHydration } from '@/lib/hydration';
import { type TaggedImageUrl } from '@/lib/imageTags';
import { imageSrc } from '@/lib/imageUrl';
import { usePersistedChoice, type PersistedChoice } from '@/lib/persistedFlag';
import SizeToggle, { LargeImageGlyph, MediumImageGlyph, SmallImageGlyph } from '@/components/SizeToggle';

const ROW_PHOTO_SIZES = ['sm', 'md', 'lg'] as const;
export type RowPhotoSize = (typeof ROW_PHOTO_SIZES)[number];

export const ROW_PHOTO_WIDTH: Record<RowPhotoSize, string> = {
  sm: 'w-[4.5rem]',
  md: 'w-36',
  lg: 'w-72',
};

/* One list's remembered step; `key` is that list's own storage key. */
export const useRowPhotoSize = (key: string): PersistedChoice<RowPhotoSize> =>
  usePersistedChoice(key, ROW_PHOTO_SIZES, 'sm');

const STEPS = [
  { value: 'sm', label: 'Small', title: 'Small photos, most rows on screen', glyph: <SmallImageGlyph /> },
  { value: 'md', label: 'Medium', title: 'Photos at double the size', glyph: <MediumImageGlyph /> },
  { value: 'lg', label: 'Large', title: 'Photos large enough to judge by, fewest rows', glyph: <LargeImageGlyph /> },
] as const;

export function RowPhotoSizeToggle({ size }: { size: PersistedChoice<RowPhotoSize> }) {
  return <SizeToggle label="Photo size" steps={STEPS} value={size.value} onChange={size.set} />;
}

const FRAME = 'rounded-[var(--radius-sm)] border border-[var(--color-rule)]';
const INACTIVE = 'saturate-[0.4] brightness-[0.97]';
/* A photo that will not load keeps its box, dashed; an ad with none keeps it empty. */
const UNLOADABLE = (
  <span className="block h-full w-full rounded-[inherit] border border-dashed border-[var(--color-rule-strong)]" />
);

interface Props {
  images: TaggedImageUrl[];
  /* The frame's width (and anything else the row's layout asks of it). */
  className: string;
  /* The frame's shape. '' for a caller whose className fixes both sides (the
   * deal board's own card geometry). Default 4:3. */
  aspect?: string;
  /* A delisted ad's photo is muted, as Browse and the board mute it. */
  inactive?: boolean;
  /* 'no-referrer' for a photo hot-linked from another site (ImageCarousel). */
  referrerPolicy?: ImgHTMLAttributes<HTMLImageElement>['referrerPolicy'];
}

const RowPhoto = forwardRef<ImageCarouselHandle, Props>(function RowPhoto(
  { images, className, aspect = 'aspect-[4/3]', inactive = false, referrerPolicy },
  ref,
) {
  return (
    <ImageCarousel
      ref={ref}
      images={images}
      aspect={aspect}
      className={`${FRAME} ${className}`}
      imgClassName={`${PHOTO_DARK} ${inactive ? INACTIVE : ''}`}
      fadeChevrons
      fadeCounter
      roomTag={false}
      tabbableChevrons={false}
      referrerPolicy={referrerPolicy}
      fallback={images.length > 0 ? UNLOADABLE : <></>}
    />
  );
});

export default RowPhoto;

/* A row photo that OPENS something (a dialog, the full-screen viewer): one
 * button lies over the photo, the chevrons above it, so paging is never
 * opening and no control sits inside another. Its own `.group`, and a click in
 * it stays in it (the table row around it may open the same thing). */
export function RowPhotoButton({
  label,
  onOpen,
  className,
  ...photo
}: ComponentProps<typeof RowPhoto> & { label: string; onOpen: () => void }) {
  return (
    <span className={`group relative block ${className}`} onClick={(e) => e.stopPropagation()}>
      <RowPhoto className="w-full" {...photo} />
      <button
        type="button"
        aria-label={label}
        onClick={onOpen}
        className="absolute inset-0 z-[1] rounded-[var(--radius-sm)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--color-copper)]"
      />
    </span>
  );
}

/* The row photo of one of OUR ads, from the photos the list hydrated above it
 * (lib/hydration `photos`): portal order, so it opens on the ad's first photo,
 * in the phone-size copies. */
export const ListingRowPhoto = forwardRef<
  ImageCarouselHandle,
  Omit<Props, 'images' | 'referrerPolicy'> & { listingId: number | null }
>(function ListingRowPhoto({ listingId, ...rest }, ref) {
  const photos = useCardHydration().photosFor(listingId);
  const images = useMemo(
    () => photos.map((p) => ({ url: imageSrc(p, { w: 1080 }), tag: null, confidence: null })),
    [photos],
  );
  return <RowPhoto ref={ref} images={images} {...rest} />;
});
