/**
 * The part of a captured picture that a dragged box covers, in the picture's own pixels. `box` is in the page's CSS
 * pixels, with the view it was dragged in (`viewWidth`, `viewHeight`): the scale is the picture's size over the view's,
 * so a screen's device pixel ratio and the page's zoom need no reading. Whole pixels, outwards, never past the edges.
 */
export function cropBox(box, image) {
  const scaleX = image.width / box.viewWidth;
  const scaleY = image.height / box.viewHeight;
  const clamp = (value, max) => Math.min(Math.max(value, 0), max);
  const left = clamp(Math.floor(box.x * scaleX), image.width - 1);
  const top = clamp(Math.floor(box.y * scaleY), image.height - 1);
  const right = clamp(Math.ceil((box.x + box.width) * scaleX), image.width);
  const bottom = clamp(Math.ceil((box.y + box.height) * scaleY), image.height);
  return { x: left, y: top, width: Math.max(1, right - left), height: Math.max(1, bottom - top) };
}
