import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import UserManagement from '../UserManagement';
import { consoleUsersService } from '../../services/consoleUsers';

vi.mock('../../services/consoleUsers', () => ({
  consoleUsersService: { listUsers: vi.fn(), updateUserGroups: vi.fn(), linkBot: vi.fn() },
}));

const jeff = {
  id: 7, email: 'jeff@example.com', first_name: 'Jeff', last_name: '', is_staff: true,
  is_superuser: false, groups: ['Events'], bot_link: null,
};

describe('UserManagement', () => {
  beforeEach(() => vi.clearAllMocks());

  it('links an account to the Telegram bot and unlinks it', async () => {
    consoleUsersService.listUsers.mockResolvedValue([jeff]);
    consoleUsersService.linkBot
      .mockResolvedValueOnce({ ...jeff, bot_link: 'auth0|7' })
      .mockResolvedValueOnce(jeff);
    render(<UserManagement />);
    fireEvent.click(await screen.findByText('Link'));
    fireEvent.change(screen.getByLabelText('Auth0 id'), { target: { value: ' auth0|7 ' } });
    fireEvent.click(screen.getAllByText('Save').at(-1));
    expect(await screen.findByText(/can act for this account, for auth0\|7/)).toBeTruthy();
    expect(consoleUsersService.linkBot).toHaveBeenCalledWith(7, 'auth0|7');

    fireEvent.click(screen.getByText('Change'));
    fireEvent.click(screen.getByText('Remove'));
    await waitFor(() => expect(consoleUsersService.linkBot).toHaveBeenLastCalledWith(7, null));
    expect(await screen.findByText(/cannot act for this account/)).toBeTruthy();
  });
});
