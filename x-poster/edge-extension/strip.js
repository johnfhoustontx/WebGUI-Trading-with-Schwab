// The post carries no link, because Meta limits how many posts with links a Page may
// publish in a month. The site's address goes under the picture instead, as part of it.
const ADDRESS = 'neuralstrike.co';
const LABELS = [[/^\/r\//, 'Read the full report at'], [/^\/(t|ideas)\//, 'See the full trade at'], [/^\/blog\//, 'Read the full article at']];

export function stripLabel(imageUrl) {
  const { pathname } = new URL(imageUrl);
  return LABELS.find(([path]) => path.test(pathname))?.[1] ?? 'Read more at';
}

/** JPEG bytes in, JPEG bytes out: the same picture with the address in a strip below it. */
export async function addStrip(bytes, label) {
  const card = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
  const unit = card.width / 2400; // older cards are 1200 wide
  const strip = Math.round(290 * unit);
  const canvas = new OffscreenCanvas(card.width, card.height + strip);
  const c = canvas.getContext('2d');
  c.fillStyle = '#0b1120';
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.drawImage(card, 0, 0);
  c.fillStyle = '#22d3ee';
  c.fillRect(0, card.height, canvas.width, Math.round(8 * unit));
  c.textAlign = 'center';
  // Centred, so Instagram's grid, which shows only the middle, keeps it.
  const line = (text, size, weight, colour, y) => {
    c.font = `${weight} ${size * unit}px "Segoe UI", system-ui, sans-serif`;
    c.fillStyle = colour;
    c.fillText(text, canvas.width / 2, card.height + y * unit);
  };
  line(label, 64, 600, '#cbd5e1', 98);
  line(ADDRESS, 128, 700, '#ffffff', 226);
  const out = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.92 });
  return new Uint8Array(await out.arrayBuffer());
}
