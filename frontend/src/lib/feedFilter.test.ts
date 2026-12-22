import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { createElement, type ReactNode } from 'react';

import { feedQuery } from './api';
import { useFeedFilter, type FeedFilter } from './feedFilter';
import { feedHref } from './feedHref';

const EVERY_ALERT: FeedFilter = { source: [], watchdog: [], collection: [], type: [], unread: false };
const W = '00000000-0000-4000-8000-0000000000a1';
const read = (url: string) =>
  renderHook(() => useFeedFilter()[0], {
    wrapper: ({ children }: { children: ReactNode }) =>
      createElement(MemoryRouter, { initialEntries: [url] }, children),
  }).result.current;

describe('feedFilter', () => {
  it('reads a link to a watchdog\'s or a collection\'s own alerts as that one From pick', () => {
    expect(read(feedHref('watchdog', W))).toEqual({ ...EVERY_ALERT, watchdog: [W] });
    expect(read(feedHref('collection', 7))).toEqual({ ...EVERY_ALERT, collection: [7] });
    expect(read('/notifications')).toEqual(EVERY_ALERT);
  });

  it('spells the filter as the keys both feed routes read, a list as a repeated key', () => {
    expect(feedQuery(EVERY_ALERT)).toEqual({
      source_kind: [], subscription_id: [], collection_id: [], change_kind: [], seen: undefined,
    });
    expect(
      feedQuery({ source: ['share'], watchdog: ['w-1', 'w-2'], collection: [7], type: ['inactive'], unread: true }),
    ).toEqual({
      source_kind: ['share'], subscription_id: ['w-1', 'w-2'], collection_id: [7], change_kind: ['inactive'],
      seen: 'unseen',
    });
  });
});
