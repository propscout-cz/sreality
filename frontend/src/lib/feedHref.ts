/* A watchdog's or a collection's own alerts: the Notifications feed under that one From pick.
 * Apart from lib/feedFilter so a page in the first-visit bundle (the watchdog list) links
 * to the feed without carrying its filter; the key is that filter's own. */
import { ROUTES } from './routes';

export const feedHref = (key: 'watchdog' | 'collection', id: string | number): string =>
  `${ROUTES.notifications.build()}?${key}=${id}`;
