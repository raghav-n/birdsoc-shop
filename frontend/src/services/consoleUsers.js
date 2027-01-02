import api from './api';

const BASE = '/console/users';

export const consoleUsersService = {
  // List console users; optional search by email/name.
  listUsers: (search = '') =>
    api.get(`${BASE}${search ? `?search=${encodeURIComponent(search)}` : ''}`).then(r => r.data),

  // Set a user's console group membership. `groups` is an array of group names.
  updateUserGroups: (id, groups) =>
    api.patch(`${BASE}/${id}`, { groups }).then(r => r.data),

  // Say who the Telegram bot may act as this account for, by their Auth0 id; null for nobody.
  linkBot: (id, sub) =>
    api.put(`${BASE}/${id}/bot-link`, { sub }).then(r => r.data),
};
