/* Files on operator notes (migrations 592, 660: a property's files, a note's by reference): the drop
 * zones, the file picker, the composer's staged files and a saved note's attachments. The API stores
 * and serves the bytes; an image's thumbnail is a blob URL of its 1080 px display copy, and a tap
 * opens the original in the viewer "Moje fotky" uses (the same records). The drop zone and the
 * picker also serve "Nová nemovitost", where a dropped PDF becomes an ad (spec #2491). */

import { useEffect, useRef, useState } from 'react';
import type { DragEvent as ReactDragEvent, ReactNode } from 'react';
import { actOpts, useActAs } from '@/lib/acting';
import { ApiError, deleteAttachment, fetchAttachmentBlob } from '@/lib/api';
import type { Attachment } from '@/lib/types';
import { ATTACHMENT_ACCEPT, fmtBytes, isPreviewableImage } from '@/lib/attachments';
import { saveBlob } from '@/lib/shareFiles';
import { useBlobUrl } from '@/lib/useBlobUrl';
import { FileIcon, PaperclipIcon } from '@/components/icons';
import AttachmentViewer, { type PhotoLang } from './AttachmentViewer';

const carriesFiles = (e: { dataTransfer: DataTransfer | null }): boolean =>
  Array.from(e.dataTransfer?.types ?? []).includes('Files');

/* One drop zone. Zones nest (a note inside the Notes section): each stops the drag events it
 * handles, so only the innermost zone under the cursor lights up and receives the drop. Text
 * drags pass through untouched. */
export function useFileDrop(onFiles: (files: File[]) => void) {
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  const handlers = {
    onDragEnter: (e: ReactDragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      depth.current += 1;
      setOver(true);
    },
    onDragOver: (e: ReactDragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = 'copy';
    },
    onDragLeave: (e: ReactDragEvent) => {
      if (!carriesFiles(e)) return;
      e.stopPropagation();
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setOver(false);
    },
    onDrop: (e: ReactDragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      depth.current = 0;
      setOver(false);
      const files = Array.from(e.dataTransfer.files);
      if (files.length > 0) onFiles(files);
    },
  };
  return { over, handlers };
}

/* A file dropped just outside a zone would make the browser open it in place of the app,
 * losing a half-written note. While mounted, a stray file drop does nothing. */
export function useStrayFileDropGuard() {
  useEffect(() => {
    const guard = (e: DragEvent) => {
      if (e.defaultPrevented || !carriesFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
    };
    window.addEventListener('dragover', guard);
    window.addEventListener('drop', guard);
    return () => {
      window.removeEventListener('dragover', guard);
      window.removeEventListener('drop', guard);
    };
  }, []);
}

export function DropHint({ label }: { label: string }) {
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center gap-2 rounded-[var(--radius-sm)] border-2 border-dashed border-[var(--color-copper)] bg-[var(--color-paper)]/85 text-[0.78rem] font-medium text-[var(--color-copper)]"
    >
      <PaperclipIcon className="h-4 w-4" />
      {label}
    </div>
  );
}

export function AttachButton({
  onFiles,
  label,
  text = 'Attach',
  showText = false,
  disabled = false,
}: {
  onFiles: (files: File[]) => void;
  label: string;
  /* The visible word beside the clip when `showText`. */
  text?: string;
  showText?: boolean;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement | null>(null);
  return (
    <>
      <button
        type="button"
        onClick={() => input.current?.click()}
        disabled={disabled}
        aria-label={label}
        title={label}
        className={
          showText
            ? 'inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[0.8rem] rounded-[var(--radius-sm)] text-[var(--color-ink-3)] hover:text-[var(--color-copper)] hover:bg-[var(--color-paper-2)] disabled:opacity-40 transition-colors'
            : 'inline-flex items-center justify-center w-5 h-5 rounded-[var(--radius-xs)] text-[var(--color-ink-4)] hover:text-[var(--color-ink-2)] hover:bg-[var(--color-paper-2)] disabled:opacity-40 transition-colors'
        }
      >
        <PaperclipIcon className={showText ? 'h-3.5 w-3.5' : 'h-[11px] w-[11px]'} />
        {showText && <span aria-hidden>{text}</span>}
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={ATTACHMENT_ACCEPT}
        tabIndex={-1}
        aria-label={label}
        data-testid="attach-input"
        className="hidden"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = '';
          if (files.length > 0) onFiles(files);
        }}
      />
    </>
  );
}

/* A button with its own words that opens the system file picker for one file of `accept`. */
export function PickFile({
  accept,
  onFiles,
  label,
  disabled = false,
  className,
  children,
}: {
  accept: string;
  onFiles: (files: File[]) => void;
  /* The input's name for assistive tech (the button reads its own words). */
  label: string;
  disabled?: boolean;
  className: string;
  children: ReactNode;
}) {
  const input = useRef<HTMLInputElement | null>(null);
  return (
    <>
      <button type="button" onClick={() => input.current?.click()} disabled={disabled} className={className}>
        {children}
      </button>
      <input
        ref={input}
        type="file"
        accept={accept}
        tabIndex={-1}
        aria-label={label}
        className="hidden"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = '';
          if (files.length > 0) onFiles(files);
        }}
      />
    </>
  );
}

/* What went wrong with a drop or an upload, one line per file, until dismissed. */
export function FileProblems({
  problems,
  onDismiss,
  dismissLabel = 'Dismiss',
}: {
  problems: string[];
  onDismiss: () => void;
  dismissLabel?: string;
}) {
  if (problems.length === 0) return null;
  return (
    <div role="alert" className="mt-1.5 flex items-start gap-2 text-[0.7rem] text-[var(--color-brick)]">
      <ul className="min-w-0 flex-1 space-y-0.5">
        {problems.map((p, i) => (
          <li key={i} className="break-words">{p}</li>
        ))}
      </ul>
      <button
        type="button"
        onClick={onDismiss}
        className="shrink-0 text-[var(--color-ink-3)] hover:text-[var(--color-ink-2)]"
      >
        {dismissLabel}
      </button>
    </div>
  );
}

/* --- the composer's files, not uploaded yet ------------------------------- */

export function StagedFiles({
  files,
  onRemove,
  disabled,
}: {
  files: File[];
  onRemove: (file: File) => void;
  disabled: boolean;
}) {
  if (files.length === 0) return null;
  return (
    <ul aria-label="Files to attach" className="mt-2 flex flex-wrap gap-2">
      {files.map((file) => (
        <li key={`${file.name}|${file.size}|${file.lastModified}`}>
          <StagedFile file={file} onRemove={() => onRemove(file)} disabled={disabled} />
        </li>
      ))}
    </ul>
  );
}

function StagedFile({
  file,
  onRemove,
  disabled,
}: {
  file: File;
  onRemove: () => void;
  disabled: boolean;
}) {
  const preview = useBlobUrl(
    isPreviewableImage(file.type) ? () => Promise.resolve(file) : null,
    `${file.name}|${file.size}|${file.lastModified}`,
  );
  return (
    <FileTile
      name={file.name}
      size={file.size}
      thumbnail={preview.url}
      remove={{ label: `Remove ${file.name}`, onClick: onRemove, disabled }}
    />
  );
}

/* --- a saved note's attachments ------------------------------------------- */

export function NoteAttachmentList({
  propertyId,
  attachments,
  uploading,
  onRemoved,
  lang,
}: {
  propertyId: number;
  attachments: Attachment[];
  uploading: File[];
  /* Absent = read-only (another author's note): the tiles open, but carry no ×. */
  onRemoved?: () => Promise<unknown>;
  lang: PhotoLang;
}) {
  const [confirming, setConfirming] = useState<Attachment | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const actAs = useActAs();
  if (attachments.length === 0 && uploading.length === 0) return null;
  const images = attachments.filter((a) => isPreviewableImage(a.mime_type));

  const remove = (a: Attachment) => {
    setBusy(true);
    setError(null);
    deleteAttachment(propertyId, a.id, ...actOpts(actAs))
      .then(() => onRemoved?.())
      .then(() => setConfirming(null))
      .catch((err: ApiError | Error) => setError(err.message || 'Failed to remove the file'))
      .finally(() => setBusy(false));
  };

  return (
    <div className="mt-2">
      <ul aria-label="Attachments" className="flex flex-wrap gap-2">
        {attachments.map((a) => (
          <li key={a.id}>
            <SavedAttachment
              propertyId={propertyId}
              attachment={a}
              onView={() => setViewing(images.indexOf(a))}
              onRemove={onRemoved ? () => setConfirming(a) : undefined}
            />
          </li>
        ))}
        {uploading.map((file) => (
          <li key={`up|${file.name}|${file.size}|${file.lastModified}`}>
            <FileTile name={file.name} size={file.size} thumbnail={null} uploading />
          </li>
        ))}
      </ul>
      {confirming && (
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <span className="text-[0.7rem] text-[var(--color-brick)] break-all">
            Remove {confirming.filename}?
          </span>
          <button
            type="button"
            onClick={() => remove(confirming)}
            disabled={busy}
            className="px-2 py-0.5 text-[0.7rem] tracking-wide rounded-[var(--radius-sm)] bg-[var(--color-brick-soft)] text-[var(--color-brick)] hover:bg-[var(--color-brick)]/15 disabled:opacity-50 transition-colors"
          >
            {busy ? 'Removing…' : 'Remove'}
          </button>
          <button
            type="button"
            onClick={() => setConfirming(null)}
            disabled={busy}
            className="text-[0.7rem] tracking-wide text-[var(--color-ink-3)] hover:text-[var(--color-ink-2)] disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      )}
      {error && <p className="mt-1.5 text-[0.7rem] text-[var(--color-brick)]">{error}</p>}
      {viewing != null && (
        <AttachmentViewer
          propertyId={propertyId}
          photos={images}
          startIndex={viewing}
          onClose={() => setViewing(null)}
          onRemoved={onRemoved}
          lang={lang}
        />
      )}
    </div>
  );
}

function SavedAttachment({
  propertyId,
  attachment,
  onView,
  onRemove,
}: {
  propertyId: number;
  attachment: Attachment;
  onView: () => void;
  onRemove?: () => void;
}) {
  const image = isPreviewableImage(attachment.mime_type);
  const actAs = useActAs();
  const thumb = useBlobUrl(
    image ? () => fetchAttachmentBlob(propertyId, attachment.id, { w: 1080, actAs }) : null,
    `${propertyId}:${attachment.id}:${actAs ?? ''}`,
  );
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const remove = onRemove && { label: `Remove ${attachment.filename}`, onClick: onRemove };

  if (image && thumb.url) {
    return (
      <FileTile
        name={attachment.filename}
        size={attachment.byte_size}
        thumbnail={thumb.url}
        onOpen={onView}
        remove={remove}
      />
    );
  }
  const download = () => {
    setSaving(true);
    setFailed(false);
    fetchAttachmentBlob(propertyId, attachment.id, ...actOpts(actAs))
      .then((blob) => saveBlob(blob, attachment.filename))
      .catch(() => setFailed(true))
      .finally(() => setSaving(false));
  };
  return (
    <FileTile
      name={attachment.filename}
      size={attachment.byte_size}
      thumbnail={null}
      loading={image && !thumb.failed}
      onOpen={download}
      status={saving ? 'Downloading…' : failed ? 'Download failed' : undefined}
      remove={remove}
    />
  );
}

/* --- one tile: a thumbnail square, or a file chip ------------------------- */

function FileTile({
  name,
  size,
  thumbnail,
  onOpen,
  loading = false,
  uploading = false,
  status,
  remove,
}: {
  name: string;
  size: number;
  thumbnail: string | null;
  onOpen?: () => void;
  loading?: boolean;
  uploading?: boolean;
  status?: string;
  remove?: { label: string; onClick: () => void; disabled?: boolean };
}) {
  const title = `${name} · ${fmtBytes(size)}`;
  const removeButton = remove && (
    <button
      type="button"
      onClick={remove.onClick}
      disabled={remove.disabled}
      aria-label={remove.label}
      title={remove.label}
      className="absolute -top-1.5 -right-1.5 inline-flex items-center justify-center w-4 h-4 rounded-full border border-[var(--color-rule)] bg-[var(--color-paper)] text-[0.65rem] leading-none text-[var(--color-ink-3)] hover:text-[var(--color-brick)] hover:border-[var(--color-brick)] disabled:opacity-40"
    >
      ×
    </button>
  );

  if (thumbnail) {
    const img = (
      <img src={thumbnail} alt={name} className="h-full w-full object-cover" draggable={false} />
    );
    return (
      <div className="relative h-14 w-14" title={title}>
        <div className="h-full w-full overflow-hidden rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-inset)]">
          {onOpen ? (
            <button type="button" onClick={onOpen} aria-label={`Open ${name}`} className="block h-full w-full">
              {img}
            </button>
          ) : (
            img
          )}
        </div>
        {removeButton}
      </div>
    );
  }

  const body = (
    <>
      <FileIcon className="h-3.5 w-3.5 shrink-0 text-[var(--color-ink-3)]" />
      <span className="truncate max-w-[13rem] text-[var(--color-ink-2)]">{name}</span>
      <span className="shrink-0 font-mono tabular-nums text-[var(--color-ink-4)]">
        {uploading ? 'uploading…' : loading ? '…' : (status ?? fmtBytes(size))}
      </span>
    </>
  );
  const chip =
    'inline-flex items-center gap-1.5 h-8 pl-2 pr-2.5 text-[0.72rem] rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)]';
  return (
    <div className="relative" title={title}>
      {onOpen ? (
        <button
          type="button"
          onClick={onOpen}
          aria-label={`Download ${name}`}
          className={`${chip} hover:border-[var(--color-copper)] transition-colors`}
        >
          {body}
        </button>
      ) : (
        <span className={`${chip} ${uploading ? 'opacity-60 animate-pulse' : ''}`}>{body}</span>
      )}
      {removeButton}
    </div>
  );
}
