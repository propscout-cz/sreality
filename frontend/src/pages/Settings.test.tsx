/* Settings › Appearance: Light | Dark | System is a pick-one, so it is the ONE
 * joined bar (operator ruling 2026-10-27, system.md § Option groups), its glyphs
 * kept; the colour-scheme swatches stay tiles (a text bar loses the preview).
 * A skill's loop limits type on the one number box. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  updateSkill: vi.fn(),
}));

import { updateSkill, type Skill } from '@/lib/api';
import { SkillEditor, ThemeToggle } from './Settings';

describe('<Settings> appearance', () => {
  afterEach(() => {
    document.documentElement.removeAttribute('data-theme');
    localStorage.clear();
  });

  it('draws light or dark as one joined bar with its glyphs, the chosen segment filled copper', () => {
    render(<ThemeToggle />);
    const bar = screen.getByRole('group', { name: 'Light or dark' });
    expect(bar.firstElementChild).toHaveClass('inline-flex', 'border', 'bg-[var(--color-paper-2)]');
    const segments = within(bar).getAllByRole('button');
    expect(segments.map((b) => b.textContent)).toEqual(['Light', 'Dark', 'System']);
    for (const b of segments) {
      expect(b.querySelector('svg')).not.toBeNull();
      expect(b).not.toHaveClass('border');
    }
    expect(within(bar).getByRole('button', { name: 'Light' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(bar).getByRole('button', { name: 'Light' })).toHaveClass('bg-[var(--color-copper)]', 'text-[var(--color-on-copper)]');

    fireEvent.click(within(bar).getByRole('button', { name: 'Dark' }));
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(within(bar).getByRole('button', { name: 'Dark' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('keeps the colour schemes as swatch tiles', () => {
    render(<ThemeToggle />);
    const med = screen.getByRole('button', { name: 'Měď' });
    expect(med).toHaveClass('border');
    expect(med.closest('[role="group"]')).toBeNull();
  });
});

describe('<SkillEditor> loop limits', () => {
  it('saves limits typed key by key, a decimal comma read as a point', async () => {
    vi.mocked(updateSkill).mockReturnValue(new Promise(() => {}));
    const skill = {
      name: 'scout', description: '', system_prompt: 'p', allowed_tools: [], preferred_model: {},
      limits: { max_iterations: 8, max_cost_usd: 1, wall_clock_timeout_s: 60 }, updated_at: null, archived_at: null,
    } as unknown as Skill;
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SkillEditor skill={skill} tools={[]} />
      </QueryClientProvider>,
    );
    const iterations = screen.getByRole('textbox', { name: 'max_iterations' });
    for (const value of ['1', '12', '12,5']) fireEvent.change(iterations, { target: { value } });
    const cost = screen.getByRole('textbox', { name: 'max_cost_usd' });
    for (const value of ['2', '2,', '2,5']) fireEvent.change(cost, { target: { value } });
    fireEvent.change(screen.getByRole('textbox', { name: 'wall_clock_timeout_s' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(updateSkill).toHaveBeenCalled());
    expect(vi.mocked(updateSkill).mock.calls[0][1].limits).toEqual({
      max_iterations: 12, max_cost_usd: 2.5, wall_clock_timeout_s: 0,
    });
  });
});
