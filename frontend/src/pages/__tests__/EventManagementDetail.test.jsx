import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import EventManagementDetail from '../EventManagementDetail';
import { consoleEventService } from '../../services/consoleEvents';
import { consoleActivityService } from '../../services/consoleActivity';

vi.mock('../../services/consoleEvents', () => ({ consoleEventService: { getEvent: vi.fn() } }));
vi.mock('../../services/consoleActivity', () => ({ consoleActivityService: { forEvent: vi.fn() } }));
vi.mock('../../components/RichTextEditor', () => ({ default: () => null }));

const event = {
  id: 5, title: 'Sentosa walk', start_date: '2027-02-01T00:00:00+08:00', price_incl_tax: '0.00',
  stats: { confirmed: 0, pending: 0, total_unique: 0 }, bookings: [],
  created_at: '2026-12-28T10:00:00.2+08:00', created_by: null, last_edited_by: null, last_edited_at: null,
};

const show = async (fields) => {
  consoleEventService.getEvent.mockResolvedValue({ ...event, ...fields });
  const { unmount } = render(
    <MemoryRouter initialEntries={['/console/events/5']}>
      <Routes><Route path="/console/events/:id" element={<EventManagementDetail />} /></Routes>
    </MemoryRouter>,
  );
  await screen.findByText('Sentosa walk');
  return unmount;
};

describe('EventManagementDetail', () => {
  beforeEach(() => consoleActivityService.forEvent.mockResolvedValue([]));

  it('says who created and last edited the event, when it knows', async () => {
    (await show({}))();
    expect(screen.queryByText(/[Cc]reated by|edited by/)).toBeNull();

    const jeff = { created_by: 'Jeff', last_edited_by: 'Jeff', last_edited_at: '2026-12-28T10:00:00.1+08:00' };
    const unmount = await show(jeff);
    expect(screen.getByText('Created by Jeff on 28 December 2026')).toBeTruthy();
    unmount();

    await show({ ...jeff, last_edited_by: 'Mei', last_edited_at: '2027-01-01T09:00:00+08:00' });
    expect(screen.getByText(
      'Created by Jeff on 28 December 2026, last edited by Mei on 1 January 2027')).toBeTruthy();
  });

  it('lists recent activity, ten at first', async () => {
    consoleActivityService.forEvent.mockResolvedValue(Array.from({ length: 12 }, (_, i) => ({
      id: i, at: '2026-12-28T02:00:00Z', who: 'Jeff', summary: '', lines: [`changed thing ${i}`],
    })));
    await show({});
    expect(await screen.findByText(/Jeff changed thing 9/)).toBeTruthy();
    expect(screen.queryByText(/changed thing 10/)).toBeNull();
    expect(screen.getByText('Show 2 more')).toBeTruthy();
  });
});
