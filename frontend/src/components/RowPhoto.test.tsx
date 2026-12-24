/* The row photo's two contracts the lists lean on: paging is never opening, and
 * the frame keeps its box whatever the photos do. */

import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import RowPhoto, { ROW_PHOTO_WIDTH } from './RowPhoto';
import RowPhotoButton from './RowPhotoButton';
import { expectNoNestedInteractive } from '@/test/a11y';

const images = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ url: `https://cdn.example/${i + 1}.jpg`, tag: null, confidence: null }));

describe('<RowPhoto>', () => {
  it('doubles its width at each step', () => {
    expect(ROW_PHOTO_WIDTH).toEqual({ sm: 'w-[4.5rem]', md: 'w-36', lg: 'w-72' });
  });

  it('keeps an empty box for no photos and a dashed one for a photo that will not load', () => {
    const { container, rerender } = render(<RowPhoto images={[]} className="w-36" />);
    expect(container.firstElementChild).toHaveClass('aspect-[4/3]', 'w-36');
    expect(container.querySelector('[class*="border-dashed"]')).toBeNull();
    expect(container).not.toHaveTextContent('no image');

    rerender(<RowPhoto images={images(1)} className="w-36" />);
    fireEvent.error(container.querySelector('img')!);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('[class*="border-dashed"]')).not.toBeNull();
  });
});

describe('<RowPhotoButton>', () => {
  it('opens from its button, pages from its chevrons, and lets neither click reach the row', () => {
    const onOpen = vi.fn();
    const onRow = vi.fn();
    const { container } = render(
      <div onClick={onRow}>
        <RowPhotoButton images={images(3)} className="w-36" label="Open the sale" onOpen={onOpen} />
      </div>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Next photo' }));
    expect(container.querySelector('img')).toHaveAttribute('src', 'https://cdn.example/2.jpg');
    expect(onOpen).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Open the sale' }));
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onRow).not.toHaveBeenCalled();
    expectNoNestedInteractive(container);
  });
});
