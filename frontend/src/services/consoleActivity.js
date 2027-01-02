import api from './api';

export const consoleActivityService = {
  forEvent: (id) =>
    api.get(`/console/events/${id}/activity`).then(r => r.data),

  // Everything, newest first. `before` is the `next` of the page above.
  list: ({ before, system } = {}) =>
    api.get('/console/activity', { params: { before, system: system ? 1 : undefined } }).then(r => r.data),
};
