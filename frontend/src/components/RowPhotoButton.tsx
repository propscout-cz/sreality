/* A row photo that OPENS something (a dialog, the full-screen viewer): one
 * button lies over the photo, the chevrons above it, so paging is never
 * opening and no control sits inside another. Its own `.group`, and a click in
 * it stays in it (the table row around it may open the same thing). Its own
 * module: only lazily loaded tables use it, so it stays out of the first visit. */

import type { ComponentProps } from 'react';

import RowPhoto from '@/components/RowPhoto';

export default function RowPhotoButton({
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
