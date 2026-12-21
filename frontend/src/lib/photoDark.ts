/* A dark room for the photo after dusk, as the prototype dims it (26 %): every
 * photo frame of the app takes the same. Its own module, so a frame in the
 * first-visit bundle (RowPhoto) does not pull a phone component in with it. */
export const PHOTO_DARK = '[:root[data-theme=dark]_&]:brightness-[0.74]';
