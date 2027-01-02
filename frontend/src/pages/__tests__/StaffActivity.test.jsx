import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import StaffActivity from '../StaffActivity';
import { consoleActivityService } from '../../services/consoleActivity';

vi.mock('../../services/consoleActivity', () => ({
  consoleActivityService: { list: vi.fn() },
}));

const entry = (id, rest) => ({ id, at: '2026-12-28T02:00:00Z', who: 'Jeff', summary: '', lines: [], ...rest });

describe('StaffActivity', () => {
  beforeEach(() => vi.clearAllMocks());

  it('says who did what and when, and loads older entries', async () => {
    consoleActivityService.list
      .mockResolvedValueOnce({
        results: [
          entry(9, { lines: ['changed event Sentosa walk: title'] }),
          entry(8, { summary: 'ran the lottery draw', lines: ['changed 3 sign-ups: confirmed'] }),
        ],
        next: 8,
      })
      .mockResolvedValueOnce({ results: [entry(7, { lines: ['deleted FAQ item When?'] })], next: null });
    render(<StaffActivity />);
    expect(await screen.findByText(/Jeff changed event Sentosa walk: title/)).toBeTruthy();
    expect(screen.getByText(/Jeff ran the lottery draw/)).toBeTruthy();
    expect(screen.getByText('Changed 3 sign-ups: confirmed')).toBeTruthy();
    expect(screen.getAllByText(/28 Dec 2026, 10:00/).length).toBe(2);

    fireEvent.click(screen.getByText('Show older'));
    expect(await screen.findByText(/deleted FAQ item When/)).toBeTruthy();
    expect(consoleActivityService.list).toHaveBeenLastCalledWith({ before: 8, system: false });
    await waitFor(() => expect(screen.queryByText('Show older')).toBeNull());
  });
});
